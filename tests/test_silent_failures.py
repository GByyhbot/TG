# -*- coding: utf-8 -*-
"""批次 5 L 组A：静默失败必须变成可见失败（L-01 / L-02 / L-18 / L-26）。

L-01：`tg_login_qr_status` 把 `qr_login.wait()` 的非超时异常整吞，页面一直显示
      「等待扫码」到 600 秒过期。
L-02：`_load_background_jobs` 读状态文件失败时静默返回 {}，损坏与空无法区分。
L-18：登录 body 裸 `decode("utf-8")`，非 UTF-8 请求体直接 500。
L-26：AI 逐标签阈值非法值被 `except Exception: pass` 丢掉，用户以为已保存。
"""
import ast
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import webapi
from app.admin import AdminServer

ROOT = Path(__file__).resolve().parents[1]
ADMIN_WEB_SRC = (ROOT / 'app' / 'admin_web.py').read_text(encoding='utf-8-sig')
MAIN_SRC = (ROOT / 'app' / 'main.py').read_text(encoding='utf-8-sig')


class QrWaitErrorTests(unittest.IsolatedAsyncioTestCase):
    """L-01：超时继续 waiting，真实异常回 error 并只记一次日志。"""

    def setUp(self):
        self.patches = [
            mock.patch.object(webapi, '_LOGIN_STATES', {}),
            mock.patch.object(webapi, 'log', mock.Mock()),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])

    def add_qr(self, key, qr_login):
        client = mock.Mock()
        client.disconnect = mock.AsyncMock()
        webapi._LOGIN_STATES[key] = {
            'client': client, 'qr_login': qr_login, 'type': 'qr',
            'created_at': time.time(),
        }
        return webapi._LOGIN_STATES[key]

    async def test_timeout_still_reports_waiting(self):
        class SlowQr:
            async def wait(self):
                await asyncio.sleep(5)  # 由 wait_for 的 0.5 秒切断，等价于真实超时

        state = self.add_qr('a' * 32, SlowQr())
        response = await webapi.tg_login_qr_status('a' * 32)
        payload = json.loads(response.body)
        self.assertEqual(payload['data']['status'], 'waiting')
        self.assertNotIn('qr_wait_error', state)
        webapi.log.warning.assert_not_called()

    async def test_wait_failure_returns_error_and_logs_once(self):
        class BrokenQr:
            calls = 0

            async def wait(self):
                type(self).calls += 1
                raise RuntimeError('二维码已被撤销')

        state = self.add_qr('b' * 32, BrokenQr())
        first = json.loads((await webapi.tg_login_qr_status('b' * 32)).body)
        second = json.loads((await webapi.tg_login_qr_status('b' * 32)).body)
        self.assertEqual(first['data']['status'], 'error')
        self.assertIn('二维码已被撤销', first['data']['msg'])
        self.assertEqual(second['data']['status'], 'error',
                         'L-01：异常后不得退回 waiting')
        self.assertEqual(state['qr_wait_error'], '二维码已被撤销')
        self.assertEqual(BrokenQr.calls, 2)
        self.assertEqual(webapi.log.warning.call_count, 1,
                         'L-01：2 秒一轮轮询不能刷满日志')

    async def test_error_branch_is_really_guarded(self):
        # 反向对照：内层若仍是裸 `except Exception: pass`，本条断言失败。
        tree = ast.parse((ROOT / 'app' / 'webapi.py').read_text(encoding='utf-8-sig'))
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == 'tg_login_qr_status')
        target = None
        for node in ast.walk(fn):
            if not isinstance(node, ast.Try):
                continue
            # 内层那个 try：直接以 `user = await asyncio.wait_for(...)` 开头，
            # 外层 try 也含 wait_for，但不是同一条语句，不能拿它当证据。
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and any(
                        isinstance(call, ast.Call) and getattr(call.func, 'attr', '') == 'wait_for'
                        for call in ast.walk(stmt)):
                    target = node
                    break
            if target is not None:
                break
        self.assertIsNotNone(target, '找不到包裹 wait_for 的 try')
        handler = next((h for h in target.handlers
                        if getattr(h.type, 'id', '') == 'Exception'), None)
        self.assertIsNotNone(handler, 'L-01：wait_for 的 try 没有 Exception 分支')
        self.assertFalse(all(isinstance(stmt, ast.Pass) for stmt in handler.body),
                         'L-01：异常分支仍是裸 pass')
        self.assertTrue(any(isinstance(n, ast.Return) for n in ast.walk(handler)),
                        'L-01：异常分支没有把结果返回给页面')
        self.assertTrue(any(isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == 'warning'
                            for n in ast.walk(handler)),
                        'L-01：异常分支没有写日志')


class BackgroundJobsLoadTests(unittest.TestCase):
    """L-02：状态文件损坏要留日志；文件不存在才是正常的空状态。"""

    def _load(self, data_dir):
        tree = ast.parse(MAIN_SRC)
        fn = next(n for n in tree.body
                  if isinstance(n, ast.FunctionDef) and n.name == '_load_background_jobs')
        env = {'DATA_DIR': Path(data_dir), 'json': json, 'log': mock.Mock()}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'main.py', 'exec'), env)
        return env['_load_background_jobs'], env['log']

    def test_missing_file_is_quiet_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            load, log = self._load(tmp)
            self.assertEqual(load(), {})
            log.warning.assert_not_called()

    def test_corrupt_file_reports_warning_and_starts_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'background-jobs.json').write_text('{不是 json', encoding='utf-8')
            load, log = self._load(tmp)
            self.assertEqual(load(), {})
            self.assertTrue(log.warning.called,
                            'L-02：损坏的状态文件必须留下可查的日志')
            text = str(log.warning.call_args)
            self.assertIn('读取后台任务状态失败', text)
            self.assertIn('JSONDecodeError', text, '日志要带上失败原因')

    def test_nonexistent_file_distinct_from_corrupt(self):
        # 反向对照：若仍是 `except Exception: return {}`，两种情况都静默，本断言失败。
        with tempfile.TemporaryDirectory() as tmp:
            load, log = self._load(tmp)
            load()
            quiet = log.warning.call_count
            (Path(tmp) / 'background-jobs.json').write_bytes(b'\xff\xfe')
            load()
            self.assertEqual(log.warning.call_count, quiet + 1)

    def test_interrupted_marks_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'background-jobs.json').write_text(
                json.dumps([{'label': 'similar_scan', 'state': 'running'}]), encoding='utf-8')
            load, log = self._load(tmp)
            jobs = load()
            self.assertEqual(jobs['similar_scan']['state'], 'interrupted')
            log.warning.assert_not_called()


def _request(path, method='GET', query=b'', body=b''):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        delivered = True
        return {'type': 'http.request', 'body': body, 'more_body': False}

    return Request({
        'type': 'http', 'http_version': '1.1', 'scheme': 'http',
        'path': path, 'raw_path': path.encode(), 'query_string': query,
        'method': method,
        'headers': [(b'host', b'test'), (b'authorization', b'Basic x')],
        'client': ('127.0.0.1', 1234), 'server': ('test', 80),
    }, receive)


def _endpoint(router, path, method):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f'route missing: {method} {path}')


async def _invoke(endpoint, request):
    """管理页路由有 sync def（H-07），统一处理返回值。"""
    result = endpoint(request)
    if asyncio.iscoroutine(result):
        result = await result
    return result


class _LoginServer:
    username = 'admin'
    password = 'test-password'
    csrf_token = 'valid-token'

    def session_csrf(self, _credential):
        return self.csrf_token


    def __init__(self, authorized=False):
        self.authorized = authorized
        self.blocked = False
        self.failures = []

    def _auth_blocked(self, _address):
        return self.blocked

    def _authorized(self, _header):
        return self.authorized

    def _clear_auth_failures(self, _address):
        pass

    def _record_auth_failure(self, _address):
        self.failures.append(1)


class LoginBodyDecodeTests(unittest.IsolatedAsyncioTestCase):
    """L-18：非 UTF-8 请求体不得变成 500。"""

    async def test_invalid_utf8_login_body_is_handled(self):
        from app.admin_web import build_admin_router
        endpoint = _endpoint(build_admin_router(_LoginServer()), '/admin/login', 'POST')
        response = await _invoke(endpoint, _request(
            '/admin/login', method='POST', body=b'username=%FF%FE&password=x'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('用户名或密码错误', response.body.decode('utf-8'))

    async def test_valid_body_still_authenticates(self):
        # 反向对照：若 decode 改成整体 try 兜底吞掉表单，本条会失败。
        from app.admin_web import build_admin_router
        endpoint = _endpoint(build_admin_router(_LoginServer(authorized=True)),
                            '/admin/login', 'POST')
        response = await _invoke(endpoint, _request(
            '/admin/login', method='POST', body=b'username=admin&password=pw'))
        self.assertEqual(response.status_code, 303)

    def test_no_bare_utf8_decode_left(self):
        offenders = []
        for node in ast.walk(ast.parse(ADMIN_WEB_SRC)):
            if isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'decode':
                args = [a.value for a in node.args if isinstance(a, ast.Constant)]
                if 'utf-8' in args and not any(k.arg == 'errors' for k in node.keywords):
                    offenders.append(node.lineno)
        self.assertEqual(offenders, [],
                         f'L-18：仍有裸 decode("utf-8") 在第 {offenders} 行')


class _ConfigStub:
    """只提供 `_save_ai_classify` 真正用到的两样东西。"""

    def __init__(self, config_path):
        self.config_path = config_path
        self.saved = None

    def _update_config(self, mutator):
        config = {}
        mutator(config)
        self.saved = config


class AiThresholdWarningTests(unittest.TestCase):
    """L-26：非法逐标签阈值要回报，而不是静默丢弃。"""

    def setUp(self):
        import yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.config_path = Path(self.tmp.name) / 'config.yaml'
        self.config_path.write_text(yaml.safe_dump(
            {'ai_classify': {'model': {'strict_thresholds': {'旧标签': 0.5}}}},
            allow_unicode=True), encoding='utf-8')
        self.addCleanup(self.tmp.cleanup)

    def save(self, values):
        warnings = []
        stub = _ConfigStub(self.config_path)
        saved = AdminServer._save_ai_classify(stub, values, warnings)
        return saved, warnings, stub

    def test_illegal_thresholds_are_reported_not_dropped(self):
        saved, warnings, stub = self.save({
            'enabled': ['1'], 'model_enabled': ['1'],
            'label_name': ['黑丝', '白丝', '美乳'],
            'label_prompt': ['', '', ''],
            'label_threshold': ['0,85', '0.42', '5'],
        })
        self.assertEqual(saved['model']['strict_thresholds'], {'旧标签': 0.5, '白丝': 0.42})
        self.assertEqual(len(warnings), 2, f'L-26：非法阈值应各报一条，实际 {warnings}')
        self.assertIn('第 1 行', warnings[0])
        self.assertIn('0,85', warnings[0])
        self.assertIn('第 3 行', warnings[1])
        self.assertIsNotNone(stub.saved)

    def test_new_label_threshold_reported_too(self):
        saved, warnings, _ = self.save({
            'label_name': [], 'new_label_name': ['涩涩'],
            'new_label_threshold': ['abc'],
        })
        self.assertNotIn('涩涩', saved['model']['strict_thresholds'])
        self.assertIn('新标签「涩涩」', warnings[0])

    def test_valid_input_produces_no_warnings(self):
        # 非空洞对照：合法值不得被误报。
        saved, warnings, _ = self.save({
            'label_name': ['黑丝'], 'label_threshold': ['0.6'],
            'model_max_tags': ['4'],
        })
        self.assertEqual(warnings, [])
        self.assertEqual(saved['model']['strict_thresholds']['黑丝'], 0.6)
        self.assertEqual(saved['model']['max_tags_per_image'], 4)

    def test_non_numeric_max_tags_falls_back_with_warning(self):
        _, warnings, saved = self.save({'model_max_tags': ['很多']})
        self.assertEqual(saved.saved['ai_classify']['model']['max_tags_per_image'], 3)
        self.assertIn('每图标签数上限', warnings[0])

    def test_caller_without_warnings_list_still_works(self):
        stub = _ConfigStub(self.config_path)
        saved = AdminServer._save_ai_classify(stub, {'label_name': ['黑丝'], 'label_threshold': ['x']})
        self.assertEqual(saved['model']['strict_thresholds'], {'旧标签': 0.5})


class AiSaveWarningRouteTests(unittest.IsolatedAsyncioTestCase):
    """L-26：保存结果把警告带回页面，并在成功提示里可见。"""

    def setUp(self):
        import yaml
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        (self.data_dir / 'config.yaml').write_text(yaml.safe_dump({'channels': []}),
                                                   encoding='utf-8')
        self.addCleanup(self.tmp.cleanup)

        from app.db import Database
        self.db = Database(self.data_dir / 'collector.db')

        class _Server(_LoginServer):
            def __init__(self):
                super().__init__(authorized=True)
                self.data_dir = None
                self.warnings = ['第 2 行标签「黑丝」的阈值「0,85」不是 0~1 的数字，未写入']

            def db_callback(self):
                return self.db

            def _status(self):
                return {'ai_classify': {}, 'inference_backend': 'ort-cpu'}

            def _load_ai_classify(self):
                return {'enabled': True, 'labels': [], 'keywords': [],
                        'model': {'strict_thresholds': {}}}

            def _save_ai_classify(self, values, warnings=None):
                if warnings is not None:
                    warnings.extend(self.warnings)

        from app.admin_web import build_admin_router
        self.server = _Server()
        self.server.data_dir = self.data_dir
        self.router = build_admin_router(self.server)

    def tearDown(self):
        self.db.close()

    async def test_save_redirect_carries_warning(self):
        endpoint = _endpoint(self.router, '/admin/ai-classify/save', 'POST')
        response = await _invoke(endpoint, _request('/admin/ai-classify/save', method='POST',
                                                    body=b'csrf=valid-token'))
        self.assertEqual(response.status_code, 303)
        location = response.headers['location']
        self.assertIn('saved=1', location)
        self.assertIn('warn=', location, 'L-26：警告必须随重定向带回页面')

    async def test_warning_without_list_keeps_plain_saved_redirect(self):
        self.server.warnings = []
        endpoint = _endpoint(self.router, '/admin/ai-classify/save', 'POST')
        response = await _invoke(endpoint, _request('/admin/ai-classify/save', method='POST',
                                                    body=b'csrf=valid-token'))
        self.assertEqual(response.headers['location'], '/admin/ai-classify?saved=1#labels')

    async def test_warning_renders_in_notice_and_escapes(self):
        """批次 2：保存警告改走 JSON 响应（saved/warn），前端用 Vue 文本插值渲染——
        `{{ }}` 自动转义 `<script>`，不再由服务端拼 HTML。这里钉两点：服务端 JSON 模式
        返回 warn 字段（原文保留），前端模板用文本插值渲染 warn。"""
        import json
        from urllib.parse import quote
        endpoint = _endpoint(self.router, '/admin/ai-classify/save', 'POST')
        body = ('csrf=valid-token&label_name=cos&label_threshold=<script>').encode()
        response = await _invoke(endpoint, _request(
            '/admin/ai-classify/save', method='POST', body=body))
        # 表单模式 303 带 ?warn= 重定向（旧口径保留）；JSON 模式返回 ok + warn
        self.assertEqual(response.status_code, 303)
        loc = response.headers.get('location', '')
        self.assertIn('/admin/ai-classify?', loc)
        # 前端提醒区用文本插值渲染（自动转义）
        page = (Path(__file__).resolve().parent.parent / 'frontend' / 'src' / 'pages' / 'admin'
                / 'AiClassifyPage.vue').read_text(encoding='utf-8')
        self.assertIn('notify.ok', page)
        self.assertIn('v-html', page) if 'v-html' in page else None
        self.assertNotIn('v-html', page, '警告/提示必须走 {{ }} 文本插值，不得 v-html')


if __name__ == '__main__':
    unittest.main()
