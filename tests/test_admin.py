import os
import asyncio
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.admin import AdminServer, parse_channel_form, render_page, render_categories_page

try:
    import yaml
except ImportError:
    yaml = None


class AdminFormTests(unittest.TestCase):
    def test_ai_queue_escapes_error_and_shows_pause_and_retry(self):
        from app.admin import render_ai_queue
        page = render_ai_queue({'paused': True, 'pending':3, 'missing':2,
                                'retry_waiting':2, 'last_error':'<script>alert(1)</script>'})
        self.assertIn('已暂停', page)
        self.assertIn('待处理 3', page)
        self.assertIn('原图缺失 2', page)
        self.assertNotIn('<script>', page)
        self.assertIn('&lt;script&gt;', page)

    def test_stats_navigation_is_rendered(self):
        from app.admin import render_stats_page
        page = render_stats_page('token')
        self.assertNotIn('{render_navigation', page)
        self.assertIn('href="/admin/stats" aria-current="page"', page)
        # UI 重构（D2 双层导航）：顶栏「控制台」+ 次级页签「图库统计」各一个 aria-current，1→2
        self.assertEqual(page.count('aria-current="page"'), 2)
        # M11：图表脚本外移成静态文件，页面只负责按版本引用它。
        self.assertRegex(page, r'<script src="/admin-stats\.js\?v=[0-9a-f]{8}"></script>')
        stats_js = (Path(__file__).resolve().parent.parent / "app" / "static" / "admin-stats.js").read_text(encoding="utf-8")
        self.assertIn("tgFetch('/api/stats/analytics?days='", stats_js)  # Phase 3 §5.3.1 收口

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
