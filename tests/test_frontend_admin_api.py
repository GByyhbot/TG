# -*- coding: utf-8 -*-
"""控制台 JSON API 契约守卫（批次 2 Vue 化落地，文档 docs/frontend-admin-contract.md §2）。

控制台 Vue 前端全部走 JSON：读接口 GET → JSON；写接口用表单 POST + 字段 `csrf`，
并带 `X-Requested-With: fetch`（或 `Accept: application/json`）触发「双模」返回 JSON，
否则保留旧表单 303 语义（D9）。

本文件在真实 uvicorn + urllib 上验证五类行为：
1. 未登录：JSON 读接口 401 + {error}；页面壳 200 + data-auth="anonymous"；
2. 登录：POST /admin/login JSON 模式 → 200 {ok, redirect} + Set-Cookie；表单模式 → 303；
3. CSRF：只认 urlencoded 字段 csrf（X-CSRF-Token 头不算），错误令牌 → 403 JSON；
4. 双模：同一写路由 JSON 模式返回 {ok}，表单模式 303 Location；
5. 关键业务路径：保存分类 → 备份 + reload；导出 CSV/JSON；AI 校验 reset；
   以及 /admin/session 与 /admin/csrf 同值。
"""
import base64
import http.cookiejar
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

import uvicorn

from app import webapi
from app.admin import AdminServer
from app.db import Database

ADMIN_USER = 'api-admin'
ADMIN_PASSWORD = 'api-test-password-long-enough'
COOKIE_NAME = 'tg_admin_session'

CONFIG_TEXT = """\
channels:
  - name: 测试频道
    category: testcat
    enabled: false
    sources:
      - '@test_channel'
"""


def basic_header(username=ADMIN_USER, password=ADMIN_PASSWORD):
    raw = ('%s:%s' % (username, password)).encode('utf-8')
    return 'Basic ' + base64.b64encode(raw).decode('ascii')


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Result:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        return json.loads(self.body)

    def location(self):
        return self.headers.get('Location', '')

    def has_session_cookie(self):
        return any(COOKIE_NAME + '=' in line and 'Max-Age=0' not in line
                   for line in (self.headers.get_all('Set-Cookie') or []))


class _ApiStackMixin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.config_path = root / 'config.yaml'
        cls.config_path.write_text(CONFIG_TEXT, encoding='utf-8')
        cls.data_dir = root / 'data'
        cls.data_dir.mkdir()
        cls.library = root / 'library'
        (cls.library / 'testcat').mkdir(parents=True)
        cls.db = Database(root / 'collector.db')
        cls.addClassCleanup(cls.db.close)

        import asyncio
        cls.loop = asyncio.new_event_loop()
        cls.loop_thread = threading.Thread(target=cls.loop.run_forever, daemon=True)
        cls.loop_thread.start()
        cls.addClassCleanup(cls._stop_loop)

        cls.reloaded = []
        cls.actions = []

        async def reload_callback(_channels):
            cls.reloaded.append(_channels)

        async def action_callback(action, label=''):
            cls.actions.append((action, label))

        async def status_callback():
            return {'healthy': True, 'telegram_connected': True, 'total_images': 0}

        async def health_callback():
            return {'healthy': True}

        env = patch.dict(os.environ, {
            'TG_ADMIN_USER': ADMIN_USER,
            'TG_ADMIN_PASSWORD': ADMIN_PASSWORD,
            'TG_DATA_DIR': str(cls.data_dir),
            'TG_CONFIG': str(cls.config_path),
            'TG_LIBRARY_DIR': str(cls.library),
        })
        env.start()
        cls.addClassCleanup(env.stop)

        cls.server = AdminServer(
            {'host': '127.0.0.1', 'port': 0}, cls.config_path, cls.data_dir, cls.loop,
            reload_callback, status_callback, action_callback, health_callback,
            lambda: cls.db, lambda label: False, None)
        route_patch = patch.object(webapi.web_app.router, 'routes',
                                   list(webapi.web_app.router.routes))
        route_patch.start()
        cls.addClassCleanup(route_patch.stop)
        webapi.mount_admin_router(cls.server)
        cls.sock = socket.socket()
        cls.sock.bind(('127.0.0.1', 0))
        cls.base = 'http://127.0.0.1:%d' % cls.sock.getsockname()[1]
        cls.uvicorn = uvicorn.Server(uvicorn.Config(webapi.web_app, log_level='error', lifespan='off'))
        cls.thread = threading.Thread(target=cls.uvicorn.run, kwargs={'sockets': [cls.sock]}, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls._stop_server)
        deadline = time.monotonic() + 10
        while not cls.uvicorn.started:
            if time.monotonic() > deadline:
                raise AssertionError('uvicorn 未在 10s 内起来')
            time.sleep(0.01)

    @classmethod
    def _stop_loop(cls):
        cls.loop.call_soon_threadsafe(cls.loop.stop)
        cls.loop_thread.join(timeout=5)
        cls.loop.close()

    @classmethod
    def _stop_server(cls):
        cls.uvicorn.should_exit = True
        cls.uvicorn.force_exit = True
        cls.thread.join(timeout=10)
        cls.sock.close()
        webapi.close_all_read_conns()

    def setUp(self):
        self.jar = http.cookiejar.CookieJar()
        self.server._clear_auth_failures('127.0.0.1')

    def fetch(self, path, data=None, headers=None, use_cookies=True, json_mode=False):
        body = None
        send_headers = dict(headers or {})
        if data is not None:
            body = urllib.parse.urlencode(data).encode('utf-8')
            send_headers.setdefault('Content-Type', 'application/x-www-form-urlencoded')
        if json_mode:
            send_headers.setdefault('X-Requested-With', 'fetch')
            send_headers.setdefault('Accept', 'application/json')
        request = urllib.request.Request(
            self.base + path, data=body, headers=send_headers,
            method='POST' if body is not None else 'GET')
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)] if use_cookies else []
        handlers.append(_NoRedirects())
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=10) as response:
                return _Result(response.status, response.headers,
                               response.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as error:
            result = _Result(error.code, error.headers,
                             error.read().decode('utf-8', 'replace'))
            error.close()
            return result

    def login(self, **kw):
        data = {'username': ADMIN_USER, 'password': ADMIN_PASSWORD}
        return self.fetch('/admin/login', data=data, json_mode=kw.get('json_mode', False))

    def csrf(self):
        return self.fetch('/admin/session').json().get('csrf', '')


class JsonAuthTests(_ApiStackMixin):
    def test_unauthenticated_json_reads_are_401(self):
        """JSON 读接口未登录 → 401 + {error}（不是 200 壳，也不是 403）。"""
        for path in ('/admin/session', '/admin/api/dashboard', '/admin/api/channels',
                     '/admin/junk/list', '/admin/trash/list', '/admin/api/junk',
                     '/admin/similar/list', '/admin/api/ai-classify'):
            with self.subTest(path=path):
                r = self.fetch(path, headers={'Accept': 'application/json'}, use_cookies=False)
                self.assertEqual(401, r.status, path)
                self.assertIn('error', r.json())

    def test_unauthenticated_page_shell_is_anonymous(self):
        r = self.fetch('/admin/categories')
        self.assertEqual(200, r.status)
        self.assertIn('data-auth="anonymous"', r.body)
        self.assertNotIn('data-auth="session"', r.body)
        self.assertEqual('private, no-store', r.headers.get('Cache-Control'))

    def test_login_json_mode_returns_ok_and_redirect(self):
        r = self.login(json_mode=True)
        self.assertEqual(200, r.status)
        payload = r.json()
        self.assertTrue(payload.get('ok'))
        self.assertEqual('/admin', payload.get('redirect'))
        self.assertTrue(r.has_session_cookie(), 'JSON 登录必须下发会话 Cookie')
        self.assertIn('HttpOnly', r.headers.get('Set-Cookie', ''))
        # 登录后页面壳切到 session
        page = self.fetch('/admin')
        self.assertIn('data-auth="session"', page.body)

    def test_login_form_mode_keeps_303(self):
        r = self.login()
        self.assertEqual(303, r.status)
        self.assertEqual('/admin', r.location())

    def test_logout_requires_csrf_and_clears_cookie(self):
        self.login()
        token = self.csrf()
        self.assertTrue(token)
        bad = self.fetch('/admin/logout', data={'csrf': 'wrong'}, json_mode=True)
        self.assertEqual(403, bad.status, '登出 CSRF 失败应是 403（保留会话）')
        ok = self.fetch('/admin/logout', data={'csrf': token}, json_mode=True)
        self.assertEqual(200, ok.status)
        self.assertTrue(ok.json().get('ok'))
        self.assertIn('Max-Age=0', ok.headers.get('Set-Cookie', ''))


class JsonAdminApiTests(_ApiStackMixin):
    def test_session_and_csrf_endpoints_agree(self):
        self.login()
        s = self.fetch('/admin/session').json()
        c = self.fetch('/admin/csrf').json()
        self.assertTrue(s.get('authenticated'))
        self.assertTrue(s.get('csrf'))
        self.assertEqual(s['csrf'], c['csrf'])
        self.assertIn('version', s)

    def test_dashboard_json_shape(self):
        self.login()
        d = self.fetch('/admin/api/dashboard').json()
        self.assertIn('status', d)
        self.assertIn('backups', d)
        self.assertIn('csrf', d)
        self.assertEqual('healthy', 'healthy' if d['status'].get('healthy') else 'broken')

    def test_write_json_mode_and_form_mode_diverge(self):
        """保存分类：JSON 模式 → 200 {ok}；表单模式 → 303 Location。"""
        self.login()
        token = self.csrf()
        pairs = {'csrf': token, 'count': '1', 'name_0': '测试频道', 'category_0': 'testcat',
                 'sources_0': '@test_channel\n@second_channel', 'enabled_0': '1'}
        r = self.fetch('/admin/save', data=pairs, json_mode=True)
        self.assertEqual(200, r.status)
        self.assertTrue(r.json().get('ok'), r.body[:300])
        written = self.config_path.read_text(encoding='utf-8')
        self.assertIn('@second_channel', written)
        # 表单模式同一次提交：303 → /admin/categories?saved=1
        r2 = self.fetch('/admin/save', data=pairs)
        self.assertEqual(303, r2.status)
        self.assertEqual('/admin/categories', urllib.parse.urlparse(r2.location()).path)
        self.assertEqual('1', urllib.parse.parse_qs(urllib.parse.urlparse(r2.location()).query).get('saved', [''])[0])

    def test_csrf_header_alone_is_rejected(self):
        """契约：只认 urlencoded 字段 csrf（X-CSRF-Token 头不认）。"""
        self.login()
        token = self.csrf()
        r = self.fetch('/admin/save', data={'count': '1', 'name_0': 'x', 'category_0': 'x',
                                            'sources_0': '@x'},
                       headers={'X-CSRF-Token': token}, json_mode=True)
        self.assertEqual(400, r.status)
        self.assertFalse(r.json().get('ok', False))

    def test_wrong_token_is_403_json_without_side_effect(self):
        self.login()
        before = self.config_path.read_text(encoding='utf-8')
        r = self.fetch('/admin/save', data={'csrf': 'bad', 'count': '1', 'name_0': 'evil',
                                            'category_0': 'evil', 'sources_0': '@evil'},
                       json_mode=True)
        self.assertEqual(400, r.status)
        self.assertIn('页面已过期', r.json().get('error', ''))
        self.assertEqual(before, self.config_path.read_text(encoding='utf-8'))

    def test_action_submits_and_reloads_hook(self):
        self.login()
        r = self.fetch('/admin/action', data={'csrf': self.csrf(), 'action': 'test_notify'},
                       json_mode=True)
        self.assertEqual(200, r.status)
        self.assertTrue(r.json().get('ok'))
        self.assertIn(('test_notify', ''), self.actions)

    def test_unknown_action_is_400_json(self):
        self.login()
        r = self.fetch('/admin/action', data={'csrf': self.csrf(), 'action': 'no_such_action'},
                       json_mode=True)
        self.assertEqual(400, r.status)
        self.assertFalse(r.json().get('ok'))

    def test_restore_backup_json(self):
        self.login()
        token = self.csrf()
        self.fetch('/admin/save', data={'csrf': token, 'count': '1', 'name_0': '测试频道',
                                        'category_0': 'testcat', 'sources_0': '@test_channel',
                                        'enabled_0': '1'}, json_mode=True)
        backups = sorted((self.data_dir / 'config-backups').glob('config-*.yaml'))
        self.assertTrue(backups, '保存应生成配置备份')
        r = self.fetch('/admin/restore', data={'csrf': token, 'backup': backups[-1].name},
                       json_mode=True)
        self.assertEqual(200, r.status)
        self.assertTrue(r.json().get('ok'), r.body[:200])

    def test_export_csv_and_json_download(self):
        self.login()
        for path in ('/admin/export/csv', '/admin/export/json'):
            r = self.fetch(path)
            self.assertEqual(200, r.status, path)
            self.assertTrue(r.body.strip(), f'{path} 导出为空')
        self.assertIn('content-disposition', {k.lower() for k in r.headers.keys()})

    def test_cleanup_json_save_and_run(self):
        self.login()
        token = self.csrf()
        r = self.fetch('/admin/cleanup', data={'csrf': token, 'enabled': '1',
                                               'interval_hours': '12', 'keep_days': '30',
                                               'min_size_mb': '1', 'max_width': '1920'},
                       json_mode=True)
        self.assertEqual(200, r.status, r.body[:200])
        saved = self.server._load_cleanup()
        self.assertTrue(saved.get('enabled'))
        self.assertEqual(12, saved.get('interval_hours'))
        run = self.fetch('/admin/cleanup/run', data={'csrf': token}, json_mode=True)
        self.assertEqual(200, run.status, run.body[:200])
        self.assertTrue(run.json().get('ok'))

    def test_ai_validation_reset_json(self):
        self.login()
        r = self.fetch('/admin/ai-classify/validation/reset', data={'csrf': self.csrf()},
                       json_mode=True)
        self.assertEqual(200, r.status, r.body[:200])
        self.assertTrue(r.json().get('ok'))

    def test_ai_classify_read_and_section(self):
        self.login()
        d = self.fetch('/admin/api/ai-classify').json()
        self.assertIn('cfg', d)
        self.assertIn('validation', d)
        f = self.fetch('/admin/ai-classify/validation/fragment')
        self.assertEqual(200, f.status)
        self.assertIn('validation', f.json())

    def test_categories_read_json(self):
        self.login()
        d = self.fetch('/admin/api/channels').json()
        self.assertIn('channels', d)
        self.assertTrue(any(c.get('name') == '测试频道' for c in d['channels']))


if __name__ == '__main__':
    unittest.main()
