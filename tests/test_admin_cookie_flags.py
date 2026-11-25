# -*- coding: utf-8 -*-
"""M-09（批次 5 部分）：会话 Cookie 的 Secure 由 TG_COOKIE_SECURE 开，默认关。

CSRF 每会话随机与 CSP 去 unsafe-inline 归批次 6（前者要动 40+ 渲染点，后者要先
迁出内联 script/onclick）；本批次只把「有 TLS 时能一键上 Secure」这条闭环掉，
并且默认值必须保持关闭——NAS 多为纯 HTTP 直连，写死 secure=True 会全站登不上。
"""
import ast
import unittest
from pathlib import Path
from unittest import mock

SRC = (Path(__file__).resolve().parents[1] / 'app' / 'admin_web.py').read_text(encoding='utf-8-sig')
TREE = ast.parse(SRC)


def _cookie_secure_for(raw):
    """按真实表达式求值（跑源码里那一条赋值，不在测试里重抄规则）。"""
    node = next((n for n in TREE.body
                 if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], 'id', '') == 'COOKIE_SECURE'), None)
    if node is None:
        raise AssertionError('admin_web.py 缺少模块级 COOKIE_SECURE')
    env = {'os': mock.Mock(getenv=lambda key, default='': raw)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'admin_web.py', 'exec'), env)
    return env['COOKIE_SECURE']


class CookieSecureSwitchTests(unittest.TestCase):
    def test_default_off(self):
        # 未设置 / 空串 / 0 / 空白都必须为关，否则 HTTP 部署直接登不上
        for raw in ('', ' ', '0', 'off', 'no'):
            self.assertFalse(_cookie_secure_for(raw), f'M-09：TG_COOKIE_SECURE={raw!r} 被判为开')

    def test_switch_on_values(self):
        for raw in ('1', 'true', 'TRUE', 'yes'):
            self.assertTrue(_cookie_secure_for(raw), f'M-09：TG_COOKIE_SECURE={raw!r} 未生效')

    def test_set_cookie_passes_all_three_flags(self):
        calls = [n for n in ast.walk(TREE)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                 and n.func.attr == 'set_cookie']
        self.assertTrue(calls, '未找到 set_cookie 调用')
        for call in calls:
            flags = {kw.arg for kw in call.keywords}
            self.assertIn('secure', flags, 'M-09：会话 Cookie 未传 secure')
            self.assertIn('httponly', flags, 'M-09：会话 Cookie 丢了 httponly')
            self.assertIn('samesite', flags, 'M-09：会话 Cookie 丢了 samesite')
            secure = next(kw.value for kw in call.keywords if kw.arg == 'secure')
            # 必须引用开关，而不是写死 True/False
            self.assertEqual(getattr(secure, 'id', ''), 'COOKIE_SECURE',
                             'M-09：secure 未接 TG_COOKIE_SECURE 开关')


if __name__ == '__main__':
    unittest.main()
