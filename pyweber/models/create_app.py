from importlib import import_module, reload, util as importlib_util
from threading import Thread
from typing import Callable
from types import ModuleType
import os
import sys
from pathlib import Path

from pyweber.pyweber.pyweber import Pyweber
from pyweber.connection.http import HttpServer
from pyweber.connection.reload import ReloadServer
from pyweber.connection.websocket import WebsocketManager
from pyweber.utils.utils import PrintLine
from pyweber.config.config import config

DEFAULT_RELOAD_SKIP = (
    'alembic',
    'migrations',
    'sqlalchemy',
    'database',
    'db.engine',
    'db.session',
    'models.entities',
)

# Third-party code installed inside the project folder must never be reloaded.
_NON_PROJECT_DIRS = frozenset({
    '.venv', 'venv', 'site-packages', 'dist-packages',
    '__pycache__', '.git', 'node_modules', 'build', 'dist', '.eggs', '.tox',
})


class CreateApp:
    def __init__(self, target: Callable, **kwargs):
        self.target = target
        self.app: Pyweber = None
        self.started = False
        self.__reload_mode = kwargs.get('reload_mode', None) or os.environ.get('PYWEBER_RELOAD_MODE') or config.get('session', 'reload_mode')
        self.__cert_file = kwargs.get('cert_file', None) or os.environ.get('PYWEBER_CERT_FILE') or config.get('server', 'cert_file')
        self.__key_file = kwargs.get('key_file', None) or os.environ.get('PYWEBER_KEY_FILE') or config.get('server', 'key_file')
        self.__server_host = kwargs.get('host', None) or os.environ.get('PYWEBER_SERVER_HOST') or config.get('server', 'host')
        self.__server_port = kwargs.get('port', None) or os.environ.get('PYWEBER_SERVER_PORT') or config.get('server', 'port')
        self.__server_route = kwargs.get('route', None) or os.environ.get('PYWEBER_SERVER_ROUTE') or config.get('server', 'route')
        self.mobile_mode = kwargs.get('mobile', None) or os.environ.get('PYWEBER_MOBILE_MODE') or config.get('server', 'mobile')
        env_skip = os.environ.get('PYWEBER_RELOAD_SKIP')
        if kwargs.get('reload_skip_modules') is not None:
            skip_modules = kwargs['reload_skip_modules']
        elif env_skip:
            skip_modules = env_skip.split(',')
        else:
            skip_modules = DEFAULT_RELOAD_SKIP
        self.__reload_skip_modules = tuple(
            item.strip() for item in skip_modules if str(item).strip()
        )
        self.http_server = HttpServer()
        self.ws_server = WebsocketManager(app=self.app, protocol='pyweber')
        env_ignore_dirs = os.environ.get('PYWEBER_RELOAD_IGNORE_DIRS')
        if kwargs.get('reload_ignore_dirs') is not None:
            ignore_dirs = kwargs['reload_ignore_dirs']
        elif env_ignore_dirs:
            ignore_dirs = [part.strip() for part in env_ignore_dirs.split(',') if part.strip()]
        else:
            ignore_dirs = list(config.get('dev', 'reload_ignore_dirs') or [])
            if isinstance(ignore_dirs, str):
                ignore_dirs = [part.strip() for part in ignore_dirs.replace(';', ',').split(',') if part.strip()]
        ignore_reload_time = kwargs.get('ignore_reload_time', None)
        if ignore_reload_time is None:
            configured = config.get('dev', 'ignore_reload_time')
            try:
                ignore_reload_time = 2.0 if configured is None else float(configured)
            except (TypeError, ValueError):
                ignore_reload_time = 2.0
        self.reload_server = ReloadServer(
            ws_reload=self.ws_server.send_message,
            http_reload=self.update,
            ignore_reload_time=ignore_reload_time,
            extension_files=kwargs.get('reload_extensions', []) or ['.css', '.html', '.json', '.toml', '.js', '.py'],
            ignore_dirs=ignore_dirs,
        )
    
    @property
    def target(self): return self.__target
    
    @target.setter
    def target(self, target: Callable):
        if not target:
            self.__target = None
            return
        
        if not callable(target):
            raise TypeError('The target must be callable function')
            
        self.__target = target
    
    @property
    def project_path(self):
        from pyweber.packaging.paths import packaged_runtime, resource_root

        if packaged_runtime():
            return resource_root()
        return Path(os.path.abspath(sys.argv[0])).parent
    
    def environ_vars(self, variable: str, /, default = None):
        return os.environ.get(variable, default=default)
    
    def _reload_enabled(self) -> bool:
        from pyweber.packaging.paths import is_frozen

        if is_frozen() or os.environ.get('PYWEBER_DESKTOP') == '1':
            return False
        return self.__reload_mode in [True, 'True', 'true', 1, '1']

    def run(self):
        self.load_target()
        if self._reload_enabled():
            Thread(target=self.reload_server.start, daemon=True).start()
        
        self.http_server.run(
            route=self.__server_route,
            port=int(self.__server_port),
            host=self.__server_host,
            cert_file=self.__cert_file,
            key_file=self.__key_file,
            mobile=self.mobile_mode in [True, 'True', 'true', 1, '1']
        )
    
    @property
    def main_module(self):
        entry = os.environ.get('PYWEBER_ENTRY_MODULE')
        if entry:
            return entry
        return os.path.basename(os.path.abspath(sys.argv[0])).split('.')[0]

    def _entry_as_main(self):
        """Return ``__main__`` when it is the process entry script (``sys.argv[0]``).

        ``python main.py`` / the CLI load the file as ``__main__``. Reusing that
        module avoids a second execution via ``import_module("main")``.
        """
        mod = sys.modules.get('__main__')
        main_file = getattr(mod, '__file__', None)
        if not main_file:
            return None
        try:
            if Path(main_file).resolve() != Path(sys.argv[0]).resolve():
                return None
        except OSError:
            return None
        return mod

    def get_main_module(self):
        name = self.main_module
        entry = self._entry_as_main()
        if entry is not None:
            # Alias so hot-reload / lookups by basename ("main") see the same object
            sys.modules.setdefault(name, entry)
            return sys.modules[name]

        if name not in sys.modules:
            from pyweber.packaging.paths import packaged_runtime, resource_root

            if packaged_runtime():
                root = str(resource_root())
                if root not in sys.path:
                    sys.path.insert(0, root)
            return import_module(name)

        # Hot-reload already ran in reload_modules(); only reload here when
        # there was no __main__ alias (e.g. tests / non-script entry).
        if self.started and self._reload_enabled() and self.is_reloadable_module(name):
            return reload(sys.modules[name])

        return sys.modules[name]
    
    def _is_project_file(self, file_path: str) -> bool:
        try:
            rel = Path(file_path).resolve().relative_to(self.project_path.resolve())
        except (ValueError, OSError):
            return False
        return not any(part in _NON_PROJECT_DIRS for part in rel.parts[:-1])

    def project_modules(self):
        modules: dict[str, ModuleType] = {}

        for key, value in list(sys.modules.items()):
            file_path = getattr(value, '__file__', None)
            if file_path and self._is_project_file(file_path):
                modules[key] = value
        return modules

    def _is_entry_alias(self, module_name: str, module: ModuleType) -> bool:
        """``__main__`` and basename alias (``main``) are the same entry script."""
        if module_name == '__main__':
            return True
        entry = self._entry_as_main()
        return entry is not None and module is entry

    def _should_reload_module(self, module_name: str, module: ModuleType) -> bool:
        if not self.is_reloadable_module(module_name):
            return False

        # importlib.reload() cannot reload __main__ (no spec) or its alias.
        # Entry script is reloaded via _reload_entry_script().
        if self._is_entry_alias(module_name, module):
            return False

        if getattr(module, '__spec__', None) is None:
            return False

        return True

    def _reload_entry_script(self) -> ModuleType | None:
        """Re-exec the process entry file with a real spec (``__main__`` has none).

        Loading as the basename (``main``) skips ``if __name__ == '__main__'``
        so ``app.run()`` is not called again. Both ``sys.modules['main']`` and
        ``__main__`` then point at the new module.
        """
        entry = self._entry_as_main()
        path = getattr(entry, '__file__', None) if entry is not None else None
        if not path or not str(path).endswith('.py') or not os.path.isfile(path):
            return None

        name = self.main_module
        spec = importlib_util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            PrintLine(
                text=f'Cannot reload entry script {name!r}: no loader for {path}',
                level='WARNING',
            )
            return None

        module = importlib_util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            PrintLine(
                text=f'Error reloading entry script {name}: {exc}',
                level='WARNING',
            )
            if entry is not None:
                sys.modules[name] = entry
                sys.modules['__main__'] = entry
            return None

        sys.modules['__main__'] = module
        return module
    
    def path_to_module(self, filepath: str):
        rel_path = Path(filepath).resolve().relative_to(self.project_path)
        module_path = rel_path.with_suffix('')

        return '.'.join(module_path.parts)

    def is_reloadable_module(self, module_name: str) -> bool:
        lower = module_name.lower().replace('\\', '.').replace('/', '.')
        return not any(skip.strip() and skip.strip().lower() in lower for skip in self.__reload_skip_modules)

    def reset_reload_globals(self):
        from pyweber.connection.session import sessions

        for session_id in list(sessions.all_sessions):
            sessions.remove_session(session_id)

    def _purge_project_modules(self) -> dict[str, ModuleType]:
        """Drop reloadable project modules from ``sys.modules``.

        Reloading modules one by one leaves ``from x import y`` bindings stale
        whenever a dependent is reloaded before its dependency. Purging and
        re-executing the entry script re-imports everything in dependency order.
        """
        purged: dict[str, ModuleType] = {}
        for key, module in self.project_modules().items():
            if not self._should_reload_module(key, module):
                continue
            purged[key] = sys.modules.pop(key)
        return purged

    def _refresh_assets_only(self) -> None:
        """Clear cached templates without wiping routes (HTML/CSS/JS edits)."""
        if self.app is not None:
            self.app.clear_cache_templates()

    def reload_modules(self, changed_file: str):
        try:
            path = str(changed_file or '')
            if path.endswith(('.html', '.css', '.js')):
                self._refresh_assets_only()
                return

            if path.endswith('.py'):
                purged = self._purge_project_modules()
                had_entry = self._entry_as_main() is not None

                if had_entry and self._reload_entry_script() is None:
                    # Keep serving the previous code until the error is fixed.
                    for key, module in purged.items():
                        sys.modules[key] = module
                    return

                self.reset_reload_globals()

            # .py (after purge), .toml, or unknown watched types: rebuild app wiring.
            self.load_target()

        except Exception as e:
            PrintLine(text=f'Error to import module: {e}', level='ERROR')
            raise e

    def get_app_instances(self):
        self.module = self.get_main_module()

        for _, obj in vars(self.module).items():
            if isinstance(obj, Pyweber):
                obj._Pyweber__update_handler = self.update
                return obj

        return Pyweber(update_handler=self.update)
    
    def load_target(self):
        if self.started:
            self.app.clear_routes()
            self.app.clear_before_request_middleware()
            self.app.clear_after_request_middleware()
            self.app.clear_cache_templates()

        self.app = self.get_app_instances()
        self.ws_server.app = self.app
        self.app.ws_server = self.ws_server

        if self.target:
            getattr(self.module, self.target.__name__)(self.app)
        
        self.http_server.app = self.app
        self.http_server.task_manager = self.app.ws_server.task_manager
        self.app.ws_server.app = self.app

    def start_background(self, host: str = '127.0.0.1', port: int = 0, route: str | None = None) -> int:
        """Load the app and serve it on a background thread. Returns the bound port."""
        self.load_target()
        chosen_route = route if route is not None else self.__server_route
        thread = Thread(
            target=self.http_server.run,
            kwargs={
                'route': chosen_route,
                'port': int(port),
                'host': host,
                'cert_file': self.__cert_file,
                'key_file': self.__key_file,
                'mobile': False,
            },
            daemon=True,
        )
        thread.start()
        if not self.http_server.wait_until_ready(timeout=20):
            raise RuntimeError('O servidor local não arrancou.')
        return int(self.http_server.port)

    def update(self, module: str = None):
        self.started = True
        self.reload_modules(changed_file=module)

from pyweber.utils.deprecation import deprecated_alias

CreatApp = deprecated_alias('CreatApp', CreateApp, alternative='CreateApp')

