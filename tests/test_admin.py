import os
import asyncio
import base64
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

from app.admin import AdminServer, parse_channel_form, render_page, render_categories_page

try:
    import yaml
except ImportError:
    yaml = None


class AdminFormTests(unittest.TestCase):
    def test_parses_enabled_category_and_deduplicates_sources(self):
        channels = parse_channel_form(
            {
                'count': ['1'],
                'name_0': ['风景'],
                'category_0': ['scenery'],
                'enabled_0': ['1'],
                'sources_0': ['@one\n@two\n@one\n'],
            }
        )
        self.assertEqual(
            channels,
            [{
                'name': '风景',
                'category': 'scenery',
                'enabled': True,
                'sources': ['@one', '@two'],
            }],
        )

    def test_disabled_category_may_have_no_source(self):
        channels = parse_channel_form(
            {
                'count': ['1'],
                'name_0': ['备用'],
                'category_0': ['standby'],
                'sources_0': [''],
            }
        )
        self.assertFalse(channels[0]['enabled'])

    def test_rejects_directory_traversal(self):
        with self.assertRaises(ValueError):
            parse_channel_form(
                {
                    'count': ['1'],
                    'name_0': ['危险'],
                    'category_0': ['../outside'],
                    'enabled_0': ['1'],
                    'sources_0': ['@one'],
                }
            )

    def test_parses_category_download_overrides(self):
        channels = parse_channel_form(
            {
                'count': ['1'],
                'name_0': ['高清'],
                'category_0': ['hd'],
                'enabled_0': ['1'],
                'sources_0': ['@one'],
                'rule_min_width_0': ['1080'],
                'rule_max_size_mb_0': ['12.5'],
                'rule_history_limit_0': ['300'],
                'rule_phash_enabled_0': ['off'],
            }
        )
        self.assertEqual(
            channels[0]['download'],
            {
                'min_width': 1080,
                'max_size_mb': 12.5,
                'history_limit': 300,
                'phash_enabled': False,
            },
        )

    def test_rejects_duplicate_enabled_source_across_categories(self):
        with self.assertRaises(ValueError):
            parse_channel_form(
                {
                    'count': ['2'],
                    'name_0': ['一'],
                    'category_0': ['one'],
                    'enabled_0': ['1'],
                    'sources_0': ['@same'],
                    'name_1': ['二'],
                    'category_1': ['two'],
                    'enabled_1': ['1'],
                    'sources_1': ['https://t.me/same'],
                }
            )

    def test_page_escapes_channel_values(self):
        page = render_categories_page(
            [{
                'name': '<script>alert(1)</script>',
                'category': 'safe',
                'enabled': True,
                'sources': ['"><img src=x>'],
            }],
            'token',
        )
        self.assertNotIn('<script>alert(1)</script>', page)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', page)

    def test_page_renders_dashboard_and_category_rules(self):
        page = render_page(
            [{
                'name': '高清',
                'category': 'hd',
                'enabled': True,
                'sources': ['@one'],
                'download': {'min_width': 1080},
            }],
            'token',
            status={
                'healthy': True,
                'telegram_connected': True,
                'category_rows': [
                    {'category': 'hd', 'count': 7, 'size': '3 MB'},
                ],
            },
            backups=['config-20260815-120000-000001.yaml'],
        )
        self.assertIn('TG 图库控制台', page)
        self.assertIn('运行状态', page)
        category_page = render_categories_page([{"name": "高清", "category": "hd", "enabled": True, "sources": ["@one"], "download": {"min_width": 1080}}], "token", status={"category_rows": [{"category": "hd", "count": 7, "size": "3 MB"}]})
        self.assertIn('value="1080"', category_page)
        self.assertIn('7 张', category_page)
        self.assertIn('恢复配置备份', page)
        self.assertIn('id="theme-toggle"', page)
        self.assertIn('id="category-search"', category_page)
        self.assertIn('有未保存修改', category_page)
        self.assertIn('1 个来源', category_page)
        self.assertIn('id="refresh-status"', page)
        self.assertIn('data-metric="memory"', page)
        self.assertRegex(page, r'<script src="/admin\.js\?v=[^"]+"></script>')
        script = (Path(__file__).resolve().parents[1] / "app/static/admin.js").read_text(encoding="utf-8")
        self.assertIn("fetch('/api/status'", script)
        self.assertIn("credentials:'same-origin'", script)
        self.assertIn("response.status === 401", script)
        self.assertIn("location.assign('/admin/login?expired=1')", script)
        self.assertNotIn("classList.add('stale')", script)
        self.assertIn("if (statsBody)", script)


class AdminAuthTests(unittest.TestCase):
    def test_basic_auth_uses_environment_credentials(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(
            os.environ,
            {'TG_ADMIN_USER': 'operator', 'TG_ADMIN_PASSWORD': 'long-password'},
        ):
            server = AdminServer({}, 'config.yaml', temp_dir, None, None)
            self.assertTrue(server._authorized('Basic b3BlcmF0b3I6bG9uZy1wYXNzd29yZA=='))
            self.assertFalse(server._authorized('Basic b3BlcmF0b3I6d3Jvbmc='))

    def test_repeated_auth_failures_are_rate_limited(self):
        server = AdminServer({}, 'config.yaml', 'data', None, None)
        for _ in range(5):
            server._record_auth_failure('127.0.0.1')
        self.assertTrue(server._auth_blocked('127.0.0.1'))
        server._clear_auth_failures('127.0.0.1')
        self.assertFalse(server._auth_blocked('127.0.0.1'))


@unittest.skipIf(yaml is None, 'PyYAML is installed in the container only')
class AdminServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config_path = self.root / 'config.yaml'
        self.config_path.write_text(
            yaml.safe_dump({
                'proxy': {},
                'download': {},
                'channels': [{
                    'name': '原分类',
                    'category': 'old',
                    'enabled': True,
                    'sources': ['@old'],
                }],
            }, allow_unicode=True, sort_keys=False),
            encoding='utf-8',
        )
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(
            target=self.loop.run_forever,
            daemon=True,
        )
        self.loop_thread.start()
        self.applied = []
        self.actions = []

        async def reload_callback(channels):
            self.applied.append(channels)

        self.reload_callback = reload_callback

        async def status_callback():
            return {
                'healthy': True,
                'database_ok': True,
                'library_writable': True,
                'telegram_connected': True,
            }

        async def action_callback(action, label=""):
            self.actions.append(action)

        self.status_callback = status_callback
        self.action_callback = action_callback

    def tearDown(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.loop_thread.join(timeout=2)
        self.loop.close()
        self.temp.cleanup()

    def _server(self, health_callback=None):
        return AdminServer(
            {'host': '127.0.0.1', 'port': 0},
            self.config_path,
            self.root / 'data',
            self.loop,
            self.reload_callback,
            self.status_callback,
            self.action_callback,
            health_callback,
        )

    def test_save_creates_backup_and_applies_channels(self):
        server = self._server()
        channels = [{
            'name': '新分类',
            'category': 'new',
            'enabled': True,
            'sources': ['@new'],
        }]
        server._save_channels(channels)
        saved = yaml.safe_load(self.config_path.read_text(encoding='utf-8'))
        self.assertEqual(saved['channels'], channels)
        self.assertEqual(self.applied, [channels])
        self.assertEqual(
            len(list((self.root / 'data' / 'config-backups').glob('*.yaml'))),
            1,
        )

    def test_restore_backup_first_preserves_current_config(self):
        server = self._server()
        server._save_channels([{
            'name': '新分类',
            'category': 'new',
            'enabled': True,
            'sources': ['@new'],
        }])
        original_backup = server._backup_names()[0]

        server._restore_backup(original_backup)

        restored = yaml.safe_load(
            self.config_path.read_text(encoding='utf-8')
        )
        self.assertEqual(restored['channels'][0]['category'], 'old')
        self.assertEqual(self.applied[-1][0]['category'], 'old')
        self.assertEqual(len(server._backup_names()), 2)

    def test_restore_rejects_path_traversal(self):
        server = self._server()
        with self.assertRaises(ValueError):
            server._restore_backup('../config.yaml')

    def test_ai_save_preserves_runtime_model_settings(self):
        current = yaml.safe_load(self.config_path.read_text(encoding='utf-8'))
        current['ai_classify'] = {
            'model': {
                'text_context_length': 52,
                'max_tags_per_image': 3,
                'exclusive_groups': [['黑丝', '白丝']],
            }
        }
        self.config_path.write_text(
            yaml.safe_dump(current, allow_unicode=True, sort_keys=False),
            encoding='utf-8',
        )
        saved = self._server()._save_ai_classify({
            'enabled': ['1'], 'model_enabled': ['1'],
'model_max_tags': ['99'],
            'label_name': ['黑丝'], 'label_prompt': ['黑色丝袜'],
        })
        self.assertEqual(saved['model']['max_tags_per_image'], 8)
        self.assertEqual(saved['model']['text_context_length'], 52)
        self.assertEqual(saved['model']['exclusive_groups'], [['黑丝', '白丝']])
        self.assertEqual(self.applied, [None])

    def test_cleanup_save_refreshes_runtime_config(self):
        saved = self._server()._save_cleanup({
            'enabled': ['1'],
            'interval_hours': ['12'],
            'keep_days': ['60'],
            'min_size_mb': ['1.5'],
            'max_width': ['800'],
        })
        self.assertTrue(saved['enabled'])
        self.assertEqual(saved['interval_hours'], 12)
        self.assertEqual(self.applied, [None])

    def test_http_requires_auth_and_renders_page(self):
        with patch.dict(
            os.environ,
            {'TG_ADMIN_USER': 'operator', 'TG_ADMIN_PASSWORD': 'long-password'},
        ):
            server = self._server().start()
        try:
            url = f'http://127.0.0.1:{server.httpd.server_port}/'
            with self.assertRaises(urllib.error.HTTPError) as unauthorized:
                urllib.request.urlopen(url, timeout=3)
            self.assertEqual(unauthorized.exception.code, 401)
            unauthorized.exception.close()

            credentials = base64.b64encode(b'operator:long-password').decode()
            request = urllib.request.Request(
                url,
                headers={'Authorization': f'Basic {credentials}'},
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                page = response.read().decode('utf-8')
            self.assertIn('TG 图库控制台', page)
            self.assertIn('/admin/categories', page)
        finally:
            server.stop()

    def test_health_endpoint_does_not_expose_private_status(self):
        server = self._server().start()
        try:
            url = f'http://127.0.0.1:{server.httpd.server_port}/healthz'
            with urllib.request.urlopen(url, timeout=3) as response:
                body = response.read().decode('utf-8')
            self.assertEqual(response.status, 200)
            self.assertIn('"status":"ok"', body)
            self.assertNotIn('recent_errors', body)
        finally:
            server.stop()

    def test_health_endpoint_uses_lightweight_callback(self):
        calls = []

        async def health_callback():
            calls.append('health')
            return {
                'healthy': True,
                'database_ok': True,
                'library_writable': True,
                'telegram_connected': True,
            }

        server = self._server(health_callback=health_callback).start()
        try:
            url = f'http://127.0.0.1:{server.httpd.server_port}/healthz'
            with urllib.request.urlopen(url, timeout=3) as response:
                body = json.loads(response.read().decode('utf-8'))
            self.assertEqual(response.status, 200)
            self.assertEqual(body['status'], 'ok')
            self.assertEqual(calls, ['health'])
        finally:
            server.stop()

    def test_status_api_requires_auth_and_returns_full_snapshot(self):
        with patch.dict(
            os.environ,
            {'TG_ADMIN_USER': 'operator', 'TG_ADMIN_PASSWORD': 'long-password'},
        ):
            server = self._server().start()
        try:
            url = f'http://127.0.0.1:{server.httpd.server_port}/api/status'
            with self.assertRaises(urllib.error.HTTPError) as unauthorized:
                urllib.request.urlopen(url, timeout=3)
            self.assertEqual(unauthorized.exception.code, 401)
            unauthorized.exception.close()

            credentials = base64.b64encode(b'operator:long-password').decode()
            request = urllib.request.Request(
                url,
                headers={
                    'Authorization': f'Basic {credentials}',
                    'Accept': 'application/json',
                },
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                body = json.loads(response.read().decode('utf-8'))
            self.assertEqual(response.status, 200)
            self.assertTrue(body['healthy'])
            self.assertTrue(body['telegram_connected'])
        finally:
            server.stop()

    def test_authenticated_action_checks_csrf_and_invokes_callback(self):
        with patch.dict(
            os.environ,
            {'TG_ADMIN_USER': 'operator', 'TG_ADMIN_PASSWORD': 'long-password'},
        ):
            server = self._server().start()
        try:
            url = f'http://127.0.0.1:{server.httpd.server_port}/action'
            credentials = base64.b64encode(b'operator:long-password').decode()
            body = urllib.parse.urlencode({
                'csrf': server.csrf_token,
                'action': 'test_notify',
            }).encode()
            request = urllib.request.Request(
                url,
                data=body,
                headers={'Authorization': f'Basic {credentials}'},
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                response.read()
            self.assertEqual(self.actions, ['test_notify'])
        finally:
            server.stop()
