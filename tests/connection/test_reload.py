import asyncio
from unittest.mock import AsyncMock, Mock, patch
from time import time

import pytest

from pyweber.connection.reload import ReloadHandler, ReloadServer, should_ignore_reload_path


@pytest.fixture
def reload_server():
    return ReloadServer(
        ws_reload=AsyncMock(),
        http_reload=Mock(),
        extension_files=['.py', '.css', '.html'],
        ignore_reload_time=0,
        reload_cooldown=0,
    )


@pytest.fixture
def handler(reload_server):
    h = ReloadHandler(reload_server)
    h.start_server_time = 0
    return h


class TestReloadHandler:
    def test_get_hash_file_returns_sha256(self, handler, tmp_path):
        file_path = tmp_path / 'app.py'
        file_path.write_text('print("hello")', encoding='utf-8')
        digest = handler.get_hash_file(str(file_path))
        assert digest is not None
        assert len(digest) == 64

    def test_get_hash_file_missing_returns_none(self, handler):
        assert handler.get_hash_file('/nonexistent/file.py') is None

    @patch('pyweber.connection.reload.asyncio.run')
    @patch('pyweber.connection.reload.PrintLine')
    def test_on_modified_triggers_reload_on_real_change(self, _print, mock_run, handler, tmp_path):
        file_path = tmp_path / 'routes.py'
        file_path.write_text('x = 1', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        file_path.write_text('x = 2', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)

        handler.reload_server.http_reload.assert_called_once_with(path)
        mock_run.assert_called_once()

    @patch('pyweber.connection.reload.asyncio.run')
    @patch('pyweber.connection.reload.PrintLine')
    def test_css_change_refreshes_assets_without_py_restart_message(self, _print, mock_run, handler, tmp_path):
        file_path = tmp_path / 'style.css'
        file_path.write_text('body {}', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        file_path.write_text('body { color: red; }', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)

        handler.reload_server.http_reload.assert_called_once_with(path)
        mock_run.assert_called_once()
        joined = ' '.join(str(call) for call in _print.call_args_list)
        assert 'Refreshing templates' in joined or 'static assets' in joined

    @patch('pyweber.connection.reload.asyncio.run')
    @patch('pyweber.connection.reload.PrintLine')
    def test_html_change_triggers_http_reload(self, _print, mock_run, handler, tmp_path):
        file_path = tmp_path / 'page.html'
        file_path.write_text('<p>a</p>', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        file_path.write_text('<p>b</p>', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)
        handler.on_modified(event)

        handler.reload_server.http_reload.assert_called_once_with(path)
        mock_run.assert_called_once()

    @patch('pyweber.connection.reload.PrintLine')
    def test_runtime_data_dir_is_ignored(self, _print, handler, tmp_path):
        data = tmp_path / 'data'
        data.mkdir()
        file_path = data / 'cache.json'
        file_path.write_text('{}', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = 'old'

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)
        handler.on_modified(event)

        handler.reload_server.http_reload.assert_not_called()

    def test_should_ignore_reload_path_helpers(self):
        assert should_ignore_reload_path(r'C:\app\data\file.json')
        assert should_ignore_reload_path('/app/uploads/x.pdf')
        assert should_ignore_reload_path('/app/page.db')
        assert not should_ignore_reload_path('/app/templates/home.html')
        assert should_ignore_reload_path('/app/foo/bar.py', extra_dirs=frozenset({'foo'}))

    @patch('pyweber.connection.reload.PrintLine')
    def test_on_modified_ignores_unknown_extension(self, _print, handler, tmp_path):
        file_path = tmp_path / 'notes.txt'
        file_path.write_text('x', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)
        handler.reload_server.http_reload.assert_not_called()

    @patch('pyweber.connection.reload.PrintLine')
    def test_on_modified_skips_same_hash(self, _print, handler, tmp_path):
        file_path = tmp_path / 'app.py'
        file_path.write_text('stable', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        digest = handler.get_hash_file(path)
        handler.hash_files[path] = digest

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)
        handler.reload_server.http_reload.assert_not_called()

    @patch('pyweber.connection.reload.asyncio.run')
    @patch('pyweber.connection.reload.PrintLine')
    def test_reload_error_does_not_escape_handler(self, _print, mock_run, handler, tmp_path):
        file_path = tmp_path / 'routes.py'
        file_path.write_text('x = 1', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        file_path.write_text('x = (', encoding='utf-8')
        handler.reload_server.http_reload.side_effect = SyntaxError('bad code')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)

        mock_run.assert_not_called()
        assert any(call.kwargs.get('level') == 'ERROR' for call in _print.call_args_list)

    @patch('pyweber.connection.reload.asyncio.run')
    @patch('pyweber.connection.reload.PrintLine')
    def test_atomic_save_via_move_triggers_reload(self, _print, mock_run, handler, tmp_path):
        file_path = tmp_path / 'routes.py'
        file_path.write_text('x = 1', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        file_path.write_text('x = 2', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(tmp_path / 'routes.py.tmp')
        event.dest_path = str(file_path)

        handler.on_moved(event)

        handler.reload_server.http_reload.assert_called_once_with(path)
        mock_run.assert_called_once()

    @patch('pyweber.connection.reload.PrintLine')
    def test_first_seen_file_establishes_baseline_without_reload(self, _print, handler, tmp_path):
        file_path = tmp_path / 'new.py'
        file_path.write_text('first', encoding='utf-8')
        path = handler._normalize_path(str(file_path))

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)

        handler.on_modified(event)

        handler.reload_server.http_reload.assert_not_called()
        assert handler.hash_files[path] is not None

    @patch('pyweber.connection.reload.PrintLine')
    def test_cooldown_updates_hash_without_reload(self, _print, handler, tmp_path):
        file_path = tmp_path / 'routes.py'
        file_path.write_text('x = 1', encoding='utf-8')
        path = handler._normalize_path(str(file_path))
        handler.hash_files[path] = handler.get_hash_file(path)
        handler.reload_server.reload_cooldown = 60
        handler._last_reload_at = time()
        file_path.write_text('x = 2', encoding='utf-8')

        event = Mock()
        event.is_directory = False
        event.src_path = str(file_path)
        handler.on_created(event)

        handler.reload_server.http_reload.assert_not_called()
        assert handler.hash_files[path] == handler.get_hash_file(path)

    def test_seed_hashes_skips_ignored_dirs(self, tmp_path):
        watch = tmp_path / 'proj'
        (watch / 'data').mkdir(parents=True)
        (watch / 'data' / 'x.json').write_text('{}', encoding='utf-8')
        (watch / 'app.py').write_text('x=1', encoding='utf-8')
        server = ReloadServer(
            ws_reload=AsyncMock(),
            http_reload=Mock(),
            watch_path=str(watch),
            extension_files=['.py', '.json'],
            ignore_reload_time=0,
            reload_cooldown=0,
            ignore_dirs=['customcache'],
        )
        (watch / 'customcache').mkdir()
        (watch / 'customcache' / 'y.py').write_text('y=1', encoding='utf-8')
        handler = ReloadHandler(server)
        seeded = ' '.join(handler.hash_files)
        assert 'app.py' in seeded.replace('\\', '/')
        assert 'data' not in seeded.replace('\\', '/') or 'x.json' not in seeded
