import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from pyweber.models.create_app import CreatApp, DEFAULT_RELOAD_SKIP
from pyweber.pyweber.pyweber import Pyweber
from pyweber.connection.session import sessions


@pytest.fixture
def creat_app(tmp_path):
    entry = tmp_path / 'main.py'
    entry.write_text('app = None\n', encoding='utf-8')

    def target(app):
        app.add_route(route='/', template='hi')

    with patch.object(sys, 'argv', [str(entry)]):
        ca = CreatApp(target=target, reload_skip_modules=['alembic', 'database'])
        yield ca


class TestCreatAppReload:
    def test_is_reloadable_module_skips_alembic(self, creat_app):
        assert creat_app.is_reloadable_module('myapp.database.models') is False
        assert creat_app.is_reloadable_module('myapp.routes.home') is True

    def test_default_skip_patterns(self):
        assert 'alembic' in DEFAULT_RELOAD_SKIP
        assert 'sqlalchemy' in DEFAULT_RELOAD_SKIP
        assert 'models.entities' in DEFAULT_RELOAD_SKIP

    def test_reset_reload_globals_clears_sessions(self, creat_app):
        from pyweber.connection.session import Session
        from pyweber.core.window import Window

        sessions.add_session(
            'x',
            Session(template=Mock(), window=Window(), session_id='x', current_route='/'),
        )
        creat_app.reset_reload_globals()
        assert sessions.length == 0

    def test_path_to_module(self, creat_app, tmp_path):
        file_path = tmp_path / 'pkg' / 'routes.py'
        file_path.parent.mkdir()
        file_path.write_text('x=1', encoding='utf-8')
        with patch.object(CreatApp, 'project_path', tmp_path):
            assert creat_app.path_to_module(str(file_path)) == 'pkg.routes'

    def test_reload_modules_purges_all_project_modules(self, creat_app, tmp_path):
        mod_path = tmp_path / 'changed.py'
        mod_path.write_text('VALUE = 1\n', encoding='utf-8')
        other_path = tmp_path / 'other.py'
        other_path.write_text('VALUE = 2\n', encoding='utf-8')

        module = types.ModuleType('changed')
        module.__file__ = str(mod_path)
        module.__spec__ = types.SimpleNamespace(name='changed')
        sys.modules['changed'] = module

        other = types.ModuleType('other')
        other.__file__ = str(other_path)
        other.__spec__ = types.SimpleNamespace(name='other')
        sys.modules['other'] = other

        with patch.object(CreatApp, 'project_path', tmp_path), \
             patch.object(creat_app, 'load_target') as load_mock, \
             patch.object(creat_app, 'reset_reload_globals') as reset_mock:
            creat_app.reload_modules(str(mod_path))

        assert 'changed' not in sys.modules
        assert 'other' not in sys.modules
        reset_mock.assert_called_once()
        load_mock.assert_called_once()

    def test_reload_modules_rebinds_from_imports_in_nested_dependents(self, tmp_path, monkeypatch):
        (tmp_path / 'components').mkdir()
        (tmp_path / 'components' / '__init__.py').write_text('', encoding='utf-8')
        card = tmp_path / 'components' / 'card.py'
        card.write_text("TITLE = 'v1'\n", encoding='utf-8')
        (tmp_path / 'pages' / 'admin').mkdir(parents=True)
        (tmp_path / 'pages' / '__init__.py').write_text('', encoding='utf-8')
        (tmp_path / 'pages' / 'admin' / '__init__.py').write_text('', encoding='utf-8')
        (tmp_path / 'pages' / 'admin' / 'home.py').write_text(
            'from components.card import TITLE\n', encoding='utf-8'
        )
        entry = tmp_path / 'main.py'
        entry.write_text('import pages.admin.home\n', encoding='utf-8')

        monkeypatch.setattr(sys, 'argv', [str(entry)])
        monkeypatch.setattr(sys, 'dont_write_bytecode', True)
        monkeypatch.syspath_prepend(str(tmp_path))
        main = types.ModuleType('__main__')
        main.__file__ = str(entry)
        monkeypatch.setitem(sys.modules, '__main__', main)
        exec(entry.read_text(encoding='utf-8'), main.__dict__)

        ca = CreatApp(target=None)
        try:
            assert sys.modules['pages.admin.home'].TITLE == 'v1'
            card.write_text("TITLE = 'v2'\n", encoding='utf-8')
            with patch.object(ca, 'load_target'), patch.object(ca, 'reset_reload_globals'):
                ca.reload_modules(str(card))
            assert sys.modules['pages.admin.home'].TITLE == 'v2'
        finally:
            for name in ('main', 'pages', 'pages.admin', 'pages.admin.home', 'components', 'components.card'):
                sys.modules.pop(name, None)

    def test_reload_modules_keeps_old_modules_when_entry_fails(self, tmp_path, monkeypatch):
        helper = tmp_path / 'helper.py'
        helper.write_text('VALUE = 1\n', encoding='utf-8')
        entry = tmp_path / 'main.py'
        entry.write_text('raise SyntaxError("broken")\n', encoding='utf-8')

        module = types.ModuleType('helper')
        module.__file__ = str(helper)
        module.__spec__ = types.SimpleNamespace(name='helper')
        monkeypatch.setitem(sys.modules, 'helper', module)
        monkeypatch.setattr(sys, 'argv', [str(entry)])
        main = types.ModuleType('__main__')
        main.__file__ = str(entry)
        monkeypatch.setitem(sys.modules, '__main__', main)

        ca = CreatApp(target=None)
        with patch.object(ca, 'load_target') as load_mock, \
             patch('pyweber.models.create_app.PrintLine'):
            ca.reload_modules(str(helper))

        assert sys.modules['helper'] is module
        load_mock.assert_not_called()
        sys.modules.pop('main', None)

    def test_project_modules_ignore_virtualenv_inside_project(self, creat_app, tmp_path):
        lib = types.ModuleType('somelib')
        lib.__file__ = str(tmp_path / '.venv' / 'Lib' / 'site-packages' / 'somelib.py')
        sys.modules['somelib'] = lib
        try:
            with patch.object(CreatApp, 'project_path', tmp_path):
                assert 'somelib' not in creat_app.project_modules()
        finally:
            sys.modules.pop('somelib', None)

    def test_reload_modules_does_not_import_skipped_migrations(self, tmp_path):
        entry = tmp_path / 'main.py'
        entry.write_text('app = None\n', encoding='utf-8')
        env_path = tmp_path / 'migrations' / 'env.py'
        env_path.parent.mkdir()
        env_path.write_text('raise RuntimeError("env.py must not be imported")\n', encoding='utf-8')

        def target(app):
            pass

        with patch.object(sys, 'argv', [str(entry)]):
            ca = CreatApp(target=target)
            with patch.object(CreatApp, 'project_path', tmp_path), \
                 patch.object(ca, 'load_target'), \
                 patch.object(ca, 'reset_reload_globals'), \
                 patch.object(ca, '_reload_entry_script'), \
                 patch('pyweber.models.create_app.import_module') as import_mock:
                ca.reload_modules(str(env_path))
                import_mock.assert_not_called()
        assert 'migrations.env' not in sys.modules

    def test_should_reload_module_skips_non_reloadable(self, creat_app):
        module = types.ModuleType('myapp.database.models')
        module.__file__ = str(creat_app.project_path / 'database' / 'models.py')
        assert creat_app._should_reload_module('myapp.database.models', module) is False

    def test_should_reload_module_skips_main_and_alias(self, creat_app, monkeypatch):
        entry = types.ModuleType('__main__')
        entry.__file__ = str(Path(sys.argv[0]).resolve())
        monkeypatch.setitem(sys.modules, '__main__', entry)
        sys.modules['main'] = entry
        assert creat_app._should_reload_module('__main__', entry) is False
        assert creat_app._should_reload_module('main', entry) is False

    def test_should_reload_module_skips_without_spec(self, creat_app, tmp_path):
        module = types.ModuleType('views')
        module.__file__ = str(tmp_path / 'views.py')
        module.__spec__ = None
        assert creat_app._should_reload_module('views', module) is False

    def test_should_reload_module_skips_entities(self):
        ca = CreatApp(target=None)
        module = types.ModuleType('models.entities')
        module.__file__ = 'models/entities.py'
        module.__spec__ = types.SimpleNamespace(name='models.entities')
        assert ca.is_reloadable_module('models.entities') is False
        assert ca._should_reload_module('models.entities', module) is False

    def test_html_reload_clears_template_cache_only(self, creat_app):
        creat_app.app = MagicMock()
        creat_app.load_target = MagicMock()
        creat_app.reload_modules('/project/templates/home.html')
        creat_app.app.clear_cache_templates.assert_called_once()
        creat_app.load_target.assert_not_called()

    def test_reload_ignore_dirs_from_env(self, tmp_path, monkeypatch):
        entry = tmp_path / 'main.py'
        entry.write_text('app = None\n', encoding='utf-8')
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv('PYWEBER_RELOAD_IGNORE_DIRS', 'mycache, exports')
        monkeypatch.setattr(sys, 'argv', [str(entry)])
        ca = CreatApp(target=None, reload_mode=False, ignore_reload_time=0)
        assert 'mycache' in ca.reload_server.ignore_dirs
        assert 'exports' in ca.reload_server.ignore_dirs

    def test_reload_ignore_dirs_from_kwargs(self, tmp_path, monkeypatch):
        entry = tmp_path / 'main.py'
        entry.write_text('app = None\n', encoding='utf-8')
        monkeypatch.setattr(sys, 'argv', [str(entry)])
        ca = CreatApp(
            target=None,
            reload_mode=False,
            ignore_reload_time=0,
            reload_ignore_dirs=['kwdir'],
        )
        assert ca.reload_server.ignore_dirs == frozenset({'kwdir'})

