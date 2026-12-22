# -*- coding: utf-8 -*-
"""管理台路由级全栈守卫：真实 HTTP 打进来，protect_media、线程池、真实 framing 都在路径上。

背景（IMPROVEMENT_PLAN §3 批次 7 第 2 项）：既有管理页测试全部直调 `route.endpoint`
（test_admin_page_routes.py、test_csrf_session_bound.py、test_hotfix_regressions.py、
test_trash_*.py、test_ui_field_errors.py），因此以下四层从来没有被走过：
  1. `webapi.protect_media` 这个 http 中间件（它还会覆写 /admin 的 Cache-Control）；
  2. sync handler 的线程池卸载（H-07）；
  3. 真实 HTTP framing：Set-Cookie 属性、303 的 Location、Content-Length 上限、重定向抑制；
  4. `RequestValidationError` → 400 的异常处理器。

口径沿用 tests/test_gallery_http.py：uvicorn 线程 + urllib。不要用 `httpx.ASGITransport`
——镜像只装 requirements.txt，httpx 在 fastapi 未安装的 `standard` extra 里，
引进来会让候选镜像门禁直接 ModuleNotFoundError（tests/test_release_readiness.py 钉着）。
"""
import asyncio
import base64
import http.cookiejar
import os
import re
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

ADMIN_USER = 'stack-admin'
ADMIN_PASSWORD = 'stack-test-password-long-enough'
COOKIE_NAME = 'tg_admin_session'
CLIENT_ADDRESS = '127.0.0.1'

# 批次 2：控制台 Vue 化后，页面是「壳」：未登录 data-auth="anonymous"、已登录
# data-auth="session"。登录表单/CSRF 隐藏域不再服务端渲染（前端登录后从 /admin/session 取）。
LOGIN_MARKERS = ('data-auth="anonymous"',)
DASHBOARD_MARKERS = ('data-auth="session"',)

CONFIG_TEXT = """\
channels:
  - name: 栈测试频道
    category: stackcat
    enabled: false
    sources:
      - '@stack_channel'
public_api:
  enabled: true
  api_key: stack-reader
"""


def basic_header(username=ADMIN_USER, password=ADMIN_PASSWORD):
    raw = ('%s:%s' % (username, password)).encode('utf-8')
    return 'Basic ' + base64.b64encode(raw).decode('ascii')


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """303/302 必须原样 observed：管理台的成败都靠 Location 里的 query 表达。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _StackMixin(unittest.TestCase):
    """共享一套真实的 web_app + 真 AdminServer + 真 uvicorn 监听套接字。"""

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
        (cls.library / 'stackcat').mkdir(parents=True)
        cls.db = Database(root / 'collector.db')
        cls.addClassCleanup(cls.db.close)

        cls.loop = asyncio.new_event_loop()
        cls.loop_thread = threading.Thread(target=cls.loop.run_forever, daemon=True)
        cls.loop_thread.start()
        cls.addClassCleanup(cls._stop_loop)

        cls.reloaded = []
        cls.actions = []
        cls.status_sleep = 0.0

        async def reload_callback(_channels):
            cls.reloaded.append(_channels)

        async def status_callback():
            if cls.status_sleep:
                # 故意阻塞：模拟「handler 里跑同步重活」。放在同步 handler 里时它只占
                # 线程池的工作线程，事件循环必须照常服务别的请求。
                time.sleep(cls.status_sleep)
            return {
                'healthy': True,
                'database_ok': True,
                'library_writable': True,
                'telegram_connected': True,
                'today_count': 0,
                'total_count': 0,
                'queue': {},
                'channels': [],
            }

        async def action_callback(action, label=''):
            cls.actions.append((action, label))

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
            {'host': '127.0.0.1', 'port': 0},
            cls.config_path,
            cls.data_dir,
            cls.loop,
            reload_callback,
            status_callback,
            action_callback,
            health_callback,
            lambda: cls.db,
            lambda label: False,
            None,
        )

        route_patch = patch.object(webapi.web_app.router, 'routes',
                                   list(webapi.web_app.router.routes))
        cache_patch = patch.object(webapi, '_PUBLIC_KEY_CACHE', {})
        route_patch.start()
        cache_patch.start()
        cls.addClassCleanup(route_patch.stop)
        cls.addClassCleanup(cache_patch.stop)
        webapi.mount_admin_router(cls.server)
        cls.sock = socket.socket()
        cls.sock.bind((CLIENT_ADDRESS, 0))
        cls.base = 'http://127.0.0.1:%d' % cls.sock.getsockname()[1]
        cls.uvicorn = uvicorn.Server(uvicorn.Config(
            webapi.web_app, log_level='error', lifespan='off'))
        cls.thread = threading.Thread(
            target=cls.uvicorn.run, kwargs={'sockets': [cls.sock]}, daemon=True)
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
        # 失败计数是按 IP 累计的滑动窗口，跨用例残留会把后面的用例全变 429。
        self.server._clear_auth_failures(CLIENT_ADDRESS)

    # ── 请求助手 ─────────────────────────────────
    def fetch(self, path, data=None, headers=None, follow=False, timeout=10,
              use_cookies=True):
        body = None
        send_headers = dict(headers or {})
        if data is not None:
            body = urllib.parse.urlencode(data).encode('utf-8')
            send_headers.setdefault(
                'Content-Type', 'application/x-www-form-urlencoded')
        request = urllib.request.Request(
            self.base + path, data=body, headers=send_headers,
            method='POST' if body is not None else 'GET')
        handlers = []
        if use_cookies:
            handlers.append(urllib.request.HTTPCookieProcessor(self.jar))
        if not follow:
            handlers.append(_NoRedirects())
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=timeout) as response:
                return _Result(response.status, response.headers,
                               response.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as error:
            result = _Result(error.code, error.headers,
                             error.read().decode('utf-8', 'replace'))
            error.close()  # 303/429 也带 fp，不关会在临时目录清理时刷 ResourceWarning
            return result

    def login(self, username=ADMIN_USER, password=ADMIN_PASSWORD):
        """表单 POST 登录（保留 303 语义；JSON 模式由前端 fetch 使用）。"""
        return self.fetch('/admin/login', data={
            'username': username, 'password': password})

    def csrf_token(self):
        """当前会话的 CSRF 令牌（批次 2：改为 /admin/session 或 /admin/csrf 的 JSON）。"""
        data = self.fetch('/admin/session').json()
        return data.get('csrf', '')

    def config_text(self):
        return self.config_path.read_text(encoding='utf-8')


class _Result(object):
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def location(self):
        return self.headers.get('Location', '')

    def location_query(self):
        query = urllib.parse.urlparse(self.location()).query
        return {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}

    def header_lines(self, name):
        return self.headers.get_all(name) or []

    def has_session_cookie(self):
        return any('tg_admin_session=' in line and 'Max-Age=0' not in line
                   for line in self.header_lines('Set-Cookie'))

    def json(self):
        import json
        return json.loads(self.body)


def _csrf_from_html(html_text):
    found = urllib.parse.unquote(
        html_text.split('name="csrf" value="', 1)[1].split('"', 1)[0]
    ) if 'name="csrf" value="' in html_text else ''
    return found


class AdminStackCspTests(_StackMixin):
    PAGE_ROUTES = (
        '/admin', '/admin/categories', '/admin/ai-classify',
        '/admin/api', '/admin/stats', '/admin/export', '/admin/junk',
        '/admin/similar', '/admin/trash',
    )

    def test_every_admin_response_uses_external_scripts_only(self):
        login = self.fetch('/admin')
        self.assertEqual(200, login.status)
        self.assertIn("script-src 'self';", login.headers.get('Content-Security-Policy', ''))
        self.assertNotIn("script-src 'self' 'unsafe-inline'", login.headers.get('Content-Security-Policy', ''))
        self.assertEqual([], re.findall(r'<script\b(?![^>]*\bsrc=)[^>]*>', login.body))
        self.assertEqual([], re.findall(r'\bon(?:click|submit|error|keydown)\s*=', login.body))
        self.assertEqual(303, self.login().status)

        for path in self.PAGE_ROUTES:
            with self.subTest(path=path):
                result = self.fetch(path)
                self.assertEqual(200, result.status)
                csp = result.headers.get('Content-Security-Policy', '')
                self.assertIn("script-src 'self';", csp)
                self.assertNotIn('unsafe-inline', csp.split('script-src', 1)[1].split(';', 1)[0])
                self.assertEqual([], re.findall(r'<script\b(?![^>]*\bsrc=)[^>]*>', result.body))
                self.assertEqual([], re.findall(r'\bon(?:click|submit|error|keydown)\s*=', result.body))

    def test_trash_script_is_external_versioned_and_served(self):
        """批次 2：回收站页脚本由 Vite 产物 /assets/* 提供（文件名自带 hash → immutable）。"""
        self.assertEqual(303, self.login().status)
        page = self.fetch('/admin/trash')
        assets = re.findall(r'src="(/assets/[^"]+\.js)"', page.body)
        self.assertTrue(assets, page.body[-500:])
        script = self.fetch(assets[0])
        self.assertEqual(200, script.status)
        self.assertIn('application/javascript', script.headers.get('Content-Type', ''))
        self.assertIn('immutable', script.headers.get('Cache-Control', ''))


class AdminStackAuthTests(_StackMixin):
    """未登录面：页面回登录卡片、API 回 401、中间件不放行 /api/tg。"""

    def test_unauthenticated_dashboard_serves_login_card(self):
        result = self.fetch('/admin')
        self.assertEqual(200, result.status,
                         '页面级未登录应当重新渲染登录页（200），不是 303/401：%s' % result.body[:200])
        for marker in LOGIN_MARKERS:
            self.assertIn(marker, result.body, '登录页缺少锚点 %r' % marker)
        # 未登录壳：不得出现已登录标记与业务数据
        self.assertNotIn('data-auth="session"', result.body)
        self.assertNotIn('栈测试频道', result.body, '未登录泄漏了配置内容')
        self.assertFalse(result.has_session_cookie(), '未登录却下发了会话 Cookie')
        self.assertEqual('', result.location(), '页面级未登录不应带 Location')
        # protect_media 会把 /admin 的 Cache-Control 覆写成 private, no-store。
        self.assertEqual('private, no-store', result.headers.get('Cache-Control'),
                         '中间件没有在真实 HTTP 响应上覆写缓存头')

    def test_unauthenticated_status_api_is_401_json(self):
        result = self.fetch('/api/status')
        self.assertEqual(401, result.status)
        self.assertEqual('需要登录', result.json().get('error'))

    def test_tg_admin_routes_reject_basic_and_accept_the_session_cookie(self):
        """`protect_media` 只认会话 Cookie：Basic 拿不到 /api/tg/*，这是有意的分工。"""
        result = self.fetch('/api/tg/session/info', headers={'Authorization': basic_header()})
        self.assertEqual(403, result.status, 'Basic 不该满足 /api/tg 的管理员 Cookie 门槛')
        self.login()
        granted = self.fetch('/api/tg/session/info')
        self.assertEqual(200, granted.status,
                         '会话 Cookie 应当满足 /api/tg 门槛（路由本身的行为在别的用例里）：%s' % granted.body[:200])

    def test_login_page_itself_is_reachable_without_credentials(self):
        result = self.fetch('/admin/login')
        self.assertEqual(200, result.status)
        for marker in LOGIN_MARKERS:
            self.assertIn(marker, result.body)

    def test_bare_requests_do_not_count_as_login_failures(self):
        for _ in range(8):
            self.fetch('/admin')
        self.fetch('/admin', headers={'Authorization': basic_header(password='wrong')})
        result = self.login()
        self.assertEqual(303, result.status,
                         '无凭证浏览被当成登录失败，会把正常用户锁在门外：%s' % result.body[:200])


class AdminStackSessionTests(_StackMixin):
    """真登录 → 真 Cookie → 真 CSRF → 真落盘，全链路只在 HTTP 上跑通才算数。"""

    def test_login_sets_session_cookie_then_dashboard_renders(self):
        result = self.login()
        self.assertEqual(303, result.status)
        self.assertEqual('/admin', result.location())
        cookies = result.header_lines('Set-Cookie')
        self.assertEqual(1, len(cookies), '登录应恰好下发一条 Set-Cookie：%s' % cookies)
        issued = cookies[0]
        self.assertTrue(issued.startswith(COOKIE_NAME + '='), issued)
        for attribute in ('HttpOnly', 'SameSite=lax', 'Path=/'):
            self.assertIn(attribute, issued, '会话 Cookie 少了 %r：%s' % (attribute, issued))
        self.assertIn('Max-Age=604800', issued, '会话 TTL 与 SESSION_TTL 不一致')
        dashboard = self.fetch('/admin')
        self.assertEqual(200, dashboard.status)
        for marker in DASHBOARD_MARKERS:
            self.assertIn(marker, dashboard.body, '登录后没渲染真页面：%s' % dashboard.body[:200])
        for marker in LOGIN_MARKERS:
            self.assertNotIn(marker, dashboard.body)
        self.assertIn('data-auth="session"', dashboard.body)

    def test_wrong_password_reopens_login_without_cookie(self):
        """批次 2：失败统一 200 + {ok:false, error}（JSON）；不发 Cookie，页面仍是匿名壳。"""
        result = self.login(password='definitely-wrong')
        self.assertEqual(200, result.status)
        self.assertIn('用户名或密码错误', result.body)
        self.assertFalse(result.has_session_cookie(), '密码错误却下发了会话 Cookie')
        after = self.fetch('/admin')
        self.assertEqual(200, after.status)
        self.assertIn('data-auth="anonymous"', after.body)

    def test_wrong_password_json_mode_returns_error_without_cookie(self):
        result = self.fetch('/admin/login', data={'username': ADMIN_USER, 'password': 'wrong'},
                            headers={'X-Requested-With': 'fetch', 'Accept': 'application/json'})
        self.assertEqual(200, result.status)
        payload = result.json()
        self.assertFalse(payload.get('ok'))
        self.assertIn('用户名或密码错误', payload.get('error', ''))
        self.assertFalse(result.has_session_cookie())

    def test_five_bad_logins_lock_the_address_and_clearing_releases_it(self):
        for _ in range(5):
            self.login(password='wrong-one')
        blocked = self.login()
        self.assertEqual(429, blocked.status, '连续失败 5 次后仍放行，锁定没生效')
        self.assertEqual('300', blocked.headers.get('Retry-After'))
        self.assertIn('过于频繁', blocked.json().get('error', ''))
        self.server._clear_auth_failures(CLIENT_ADDRESS)
        released = self.login()
        self.assertEqual(303, released.status, '清除计数后仍被锁住')

    def test_logout_clears_the_cookie_and_page_falls_back_to_login(self):
        self.login()
        token = self.csrf_token()
        self.assertTrue(token, '拿不到会话 CSRF，后面的登出用例失去意义')
        result = self.fetch('/admin/logout', data={'csrf': token})
        self.assertEqual(303, result.status)
        self.assertEqual('/', result.location())
        expired = [line for line in result.header_lines('Set-Cookie')
                   if line.startswith(COOKIE_NAME + '=;') or 'Max-Age=0' in line]
        self.assertTrue(expired, '登出没有撤销会话 Cookie：%s' % result.header_lines('Set-Cookie'))
        after = self.fetch('/admin')
        self.assertIn('data-auth="anonymous"', after.body, '登出后仍能读到真页面')

    def test_basic_credentials_render_dashboard_over_http(self):
        result = self.fetch('/admin', headers={'Authorization': basic_header()})
        self.assertEqual(200, result.status)
        self.assertIn('data-auth="session"', result.body, 'Basic 认证没渲染真页面')
        self.assertNotIn('data-auth="anonymous"', result.body)
        self.assertFalse(result.has_session_cookie(), 'Basic 不该顺带下发会话 Cookie')

    def test_wrong_basic_credentials_are_rejected(self):
        result = self.fetch('/admin', headers={'Authorization': basic_header(password='nope')})
        self.assertEqual(200, result.status)
        self.assertIn('data-auth="anonymous"', result.body)


class AdminStackCsrfTests(_StackMixin):
    """CSRF：令牌由凭据派生，只认表单字段，且拒绝时不得留下副作用。"""

    def test_embedded_input_matches_the_csrf_endpoint(self):
        """批次 2：CSRF 不再内嵌进页面 HTML；前端从 /admin/session 或 /admin/csrf 取，
        两个来源必须同值（同一会话的派生令牌）。"""
        self.login()
        session = self.fetch('/admin/session').json()
        endpoint = self.fetch('/admin/csrf').json().get('csrf')
        self.assertTrue(session.get('csrf'), '/admin/session 没带 csrf')
        self.assertEqual(session['csrf'], endpoint,
                         '同一会话的两个令牌来源不一致，前端动态取 token 会失效')

    def test_cookie_and_basic_credentials_derive_different_tokens(self):
        """M-09 的可观测面：令牌绑定凭据本身，且 cookie 优先于显式 Basic 头。

        取值必须分开发：同一次请求里两个凭据都在时，服务端按 cookie 派生，
        拿它和「cookie 优先」的结果比对会变成自证。
        """
        self.login()
        cookie_token = self.fetch('/admin/csrf').json()['csrf']
        basic_token = self.fetch('/admin/csrf', headers={'Authorization': basic_header()},
                                 use_cookies=False).json()['csrf']
        both = self.fetch('/admin/csrf', headers={'Authorization': basic_header()}).json()['csrf']
        self.assertTrue(cookie_token and basic_token)
        self.assertNotEqual(cookie_token, basic_token,
                            '令牌不随凭据变化，等于回到进程内唯一的静态 token')
        self.assertEqual(cookie_token, both,
                         '同时具备两个凭据时应当按 cookie 派生（_csrf 的优先序）')

    def test_mutation_without_form_token_changes_nothing(self):
        self.login()
        before = self.config_text()
        result = self.fetch('/admin/save', data={
            'count': '1', 'name_0': '越权分类', 'category_0': 'evil', 'sources_0': '@evil'})
        self.assertEqual(303, result.status)
        self.assertIn('页面已过期', urllib.parse.unquote(result.location_query().get('error', '')))
        self.assertEqual(before, self.config_text(), 'CSRF 被拒却已经把配置写进去了')
        self.assertNotIn('evil', self.config_text())

    def test_mutation_with_token_from_another_credential_is_rejected(self):
        before = self.config_text()
        basic_token = self.fetch('/admin/csrf', headers={'Authorization': basic_header()},
                                  use_cookies=False).json()['csrf']
        self.login()
        result = self.fetch('/admin/save', data={
            'count': '1', 'name_0': '串会分类', 'category_0': 'cross', 'sources_0': '@cross',
            'csrf': basic_token})
        self.assertEqual(303, result.status)
        self.assertIn('页面已过期', urllib.parse.unquote(result.location_query().get('error', '')))
        self.assertEqual(before, self.config_text(), '别的凭据派生的令牌被接受了')

    def test_csrf_header_alone_is_not_accepted(self):
        """钉住服务端契约：只读表单字段 `csrf`。

        `app/static/ui-http.js` 会把 token 放进 `X-CSRF-Token` 头，而 `_check_csrf`
        不读该头——目前没有任何页面用 `csrfToken` 选项提交管理台 mutation，所以两边
        还没接错。这条用例的作用是：一旦有人只发头不发字段，就必须在这里显式改契约，
        而不是等页面 412 般地报「页面已过期」。
        """
        self.login()
        token = self.fetch('/admin/csrf').json()['csrf']
        result = self.fetch('/admin/save',
                            data={'count': '1', 'name_0': '只看头', 'category_0': 'hdr',
                                  'sources_0': '@hdr'},
                            headers={'X-CSRF-Token': token})
        self.assertEqual(303, result.status)
        self.assertIn('页面已过期', urllib.parse.unquote(result.location_query().get('error', '')))

    def test_matching_token_writes_config_backups_and_reloads(self):
        self.login()
        token = self.csrf_token()
        before = self.config_text()
        result = self.fetch('/admin/save', data={
            'count': '1', 'name_0': '栈测试频道', 'category_0': 'stackcat',
            'sources_0': '@stack_channel\n@second_channel', 'enabled_0': 'on', 'csrf': token})
        self.assertEqual(303, result.status)
        self.assertEqual('/admin/categories', urllib.parse.urlparse(result.location()).path)
        self.assertEqual('1', result.location_query().get('saved'))
        written = self.config_text()
        self.assertNotEqual(before, written, '保存没有改动配置文件')
        self.assertIn('@second_channel', written, '表单里的第二个源没落盘')
        self.assertIn('enabled: true', written, 'enabled_0 复选框没被当成启用')
        self.assertTrue(self.reloaded, '保存后没有回调 reload（运行期频道未更新）')
        backups = list((self.data_dir / 'config-backups').glob('config-*.yaml'))
        self.assertTrue(backups, '保存前没有生成配置备份')
        self.assertEqual(before, backups[-1].read_text(encoding='utf-8'),
                         '备份内容不是写入前的配置')

    def test_empty_body_mutation_is_rejected_as_empty_not_expired(self):
        self.login()
        request = urllib.request.Request(
            self.base + '/admin/save', data=b'', method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'})
        opener = urllib.request.build_opener(_NoRedirects(),
                                            urllib.request.HTTPCookieProcessor(self.jar))
        try:
            with opener.open(request, timeout=10) as response:
                location = response.headers.get('Location', '')
        except urllib.error.HTTPError as error:
            location = error.headers.get('Location', '')
            error.close()
        detail = urllib.parse.unquote(
            urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get('error', [''])[0])
        self.assertEqual('请求内容为空。', detail,
                         '空 body 与缺 CSRF 混成同一条提示，排障时无法区分')


class AdminStackEventLoopTests(_StackMixin):
    """H-07 的真实形态：同步 handler 的重活不能拖住事件循环。"""

    def test_blocking_dashboard_leaves_the_event_loop_responsive(self):
        self.login()
        type(self).status_sleep = 0.45
        try:
            in_flight = []
            thread = threading.Thread(
                target=lambda: in_flight.append(self.fetch('/admin/api/dashboard', timeout=15)),
                daemon=True)
            started = time.monotonic()
            thread.start()
            time.sleep(0.05)  # 让页面请求真正进到 handler
            probe_start = time.monotonic()
            health = self.fetch('/api/health')
            probe_elapsed = time.monotonic() - probe_start
            thread.join(timeout=15)
            page_elapsed = time.monotonic() - started
        finally:
            type(self).status_sleep = 0.0

        self.assertEqual(200, health.status, '公开健康检查在管理页处理期间失败')
        self.assertLess(probe_elapsed, 0.25,
                        'handler 的同步阻塞拖住了事件循环（H-07 的线程池卸载被绕过）：%.3fs' % probe_elapsed)
        self.assertGreaterEqual(page_elapsed, 0.4,
                                '桩回调没有真的阻塞，这条用例是空跑的：%.3fs' % page_elapsed)
        self.assertEqual(200, in_flight[0].status)
        self.assertIn('"status"', in_flight[0].body)


if __name__ == '__main__':
    unittest.main()
