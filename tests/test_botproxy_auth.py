# -*- coding: utf-8 -*-
"""O-03：botproxy 鉴权 fail-closed、密钥只走请求头、配置读取带签名缓存。

改前三处洞（docs/review/2026-11-24/ops.md 的 O-03）：
1. `if not enabled or not token: return` —— 忘填 `auth_token` 等于把一个
   `0.0.0.0:59311 → api.telegram.org` 的公开跳板留在局域网里；
2. 密钥可以从查询串 `?proxy_key=` 读取，会落进访问日志与浏览器历史；
3. `_proxy_auth_config` 与 `_socks_proxy` 各在事件循环里同步读盘 + `safe_load` 一遍。

现在无密钥即 503，只有配置里**显式**写 `auth_enabled: false` 才允许无鉴权运行。
2026-11-26 NAS 实测线上这份是 `auth_enabled: false` + 32 位 token，
`test_current_install_shape_still_serves` 钉住该形态不被本次改动打成 503。

只用 stdlib + 已 pin 的 fastapi/starlette（不引 httpx），候选镜像门禁可直接跑。
"""
import ast
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "1234567890:AAAAAAAAAAAAAAAAAAAAAAAAAAA"
HEADER = "X-TG-Proxy-Key"


def make_request(headers=None, query=""):
    """真 starlette Request：headers/query_params 的语义交给框架，不在测试里自造。"""
    from starlette.requests import Request

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request({
        "type": "http", "http_version": "1.1", "method": "GET",
        "path": "/bot123456/getMe", "raw_path": b"/bot123456/getMe", "root_path": "",
        "scheme": "http", "query_string": query.encode("latin-1"),
        "headers": [(k.lower().encode("latin-1"), str(v).encode("latin-1"))
                    for k, v in (headers or {}).items()],
        "server": ("testserver", 80), "client": ("127.0.0.1", 51234),
    }, receive)


class BotProxyCase(unittest.TestCase):
    """配置一律走真实临时文件，缓存签名（mtime_ns + size）才被真正走到。"""

    def setUp(self):
        from app import botproxy
        self.botproxy = botproxy
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "config.yaml"
        patcher = patch.object(botproxy, "_config_candidates", lambda: (self.config,))
        patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TG_BOTPROXY_AUTH", None)
        cache_patch = patch.object(botproxy, "_CONFIG_CACHE", {"signature": None, "data": ()})
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        self.write('botproxy:\n  enabled: true\n  auth_enabled: true\n  auth_token: "%s"\n' % TOKEN)

    def write(self, text):
        self.config.write_text(text, encoding="utf-8")
        # 缓存签名含 mtime_ns：不把时间戳推后，同一 tick 内的两次写入会被判成"文件没变"。
        stamp = self.config.stat().st_mtime_ns + 1_000_000_000
        os.utime(self.config, ns=(stamp, stamp))

    def assert_rejected(self, status, headers=None, query=""):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            self.botproxy._check_proxy_auth(make_request(headers, query))
        self.assertEqual(status, ctx.exception.status_code)
        return ctx.exception

    def assert_allowed(self, headers=None, query=""):
        self.assertIsNone(self.botproxy._check_proxy_auth(make_request(headers, query)))


class FailClosedTests(BotProxyCase):
    def test_configured_token_still_enforced(self):
        self.assert_allowed(headers={HEADER: TOKEN})
        self.assert_rejected(401, headers={HEADER: "wrong"})
        self.assert_rejected(401)

    def test_missing_token_is_refused_not_open(self):
        """洞 1：`auth_token` 留空过去直接放行，现在必须 503。"""
        self.write('botproxy:\n  enabled: true\n  auth_token: ""\n')
        error = self.assert_rejected(503)
        self.assertIn("auth_token", error.detail)
        self.assert_rejected(503, headers={HEADER: TOKEN})  # 带什么都一样，没有可比对的密钥

    def test_absent_botproxy_section_is_refused(self):
        self.write("runtime:\n  auto_prune_channels: false\n")
        self.assert_rejected(503)

    def test_missing_config_file_is_refused(self):
        """配置没挂上/路径写错时，代理端口不能变成开放跳板。"""
        self.config.unlink()
        self.assert_rejected(503)

    def test_broken_yaml_is_refused(self):
        self.write("botproxy: [unclosed\n")
        self.assert_rejected(503)

    def test_non_mapping_section_is_refused(self):
        self.write("botproxy: true\n")
        self.assert_rejected(503)

    def test_explicit_disable_without_token_passes_with_warning(self):
        """运维出口：显式写了 `auth_enabled: false` 才叫"就是不设防"，且必须留痕。"""
        self.write('botproxy:\n  auth_enabled: false\n  auth_token: ""\n')
        with self.assertLogs("botproxy", level="WARNING") as logs:
            self.assert_allowed()
        self.assertTrue(any("无鉴权" in line for line in logs.output), logs.output)

    def test_current_install_shape_still_serves(self):
        """2026-11-26 NAS：auth_enabled=false + 32 位 token，fail-closed 不能把它打成 503。"""
        self.write('botproxy:\n  enabled: true\n  port: 8091\n  auth_enabled: false\n'
                   '  auth_token: "%s"\n' % TOKEN)
        self.assert_allowed()

    def test_environment_token_is_a_valid_source(self):
        self.write("botproxy:\n  enabled: true\n")
        os.environ["TG_BOTPROXY_AUTH"] = TOKEN
        self.assert_rejected(401)
        self.assert_allowed(headers={HEADER: TOKEN})

    def test_auth_runs_before_every_other_forward_check(self):
        """`_forward` 里鉴权排在 aiohttp/Token 格式/体积之前——否则换个坏 token 就绕过了。"""
        from fastapi import HTTPException
        self.write('botproxy:\n  auth_token: ""\n')
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(self.botproxy._forward("not-a-bot-token", "getMe", make_request()))
        self.assertEqual(503, ctx.exception.status_code)


class HeaderOnlyTransportTests(BotProxyCase):
    def test_query_string_key_is_no_longer_accepted(self):
        """洞 2：`?proxy_key=` 会把密钥写进访问日志与浏览器历史。"""
        self.assert_rejected(401, query="proxy_key=" + TOKEN)

    def test_query_key_cannot_shadow_the_header(self):
        self.assert_allowed(headers={HEADER: TOKEN}, query="proxy_key=attacker-value")

    def test_no_other_query_param_is_consumed(self):
        with patch.object(self.botproxy, "_proxy_auth_config", return_value=(True, "", False)):
            from fastapi import HTTPException
            with self.assertRaises(HTTPException):
                self.botproxy._check_proxy_auth(make_request(query="chat_id=1&key=x&proxy_key=y"))


class ConfigCacheTests(BotProxyCase):
    def counting_reads(self):
        counter, real = [], Path.read_text

        def counting(path, *args, **kwargs):
            counter.append(str(path))
            return real(path, *args, **kwargs)
        return counter, counting

    def test_repeated_requests_read_the_disk_once(self):
        """洞 3：过去每个请求读盘两遍，且都在事件循环里同步做。"""
        counter, counting = self.counting_reads()
        with patch.object(Path, "read_text", counting):
            for _ in range(3):
                self.botproxy._proxy_auth_config()
                self.botproxy._socks_proxy()
        self.assertEqual(1, len(counter), counter)

    def test_edited_token_takes_effect_immediately(self):
        """缓存不能做成固定 TTL：刚换的密钥在一个窗口内不生效比多读一次盘更糟。"""
        self.assert_allowed(headers={HEADER: TOKEN})
        self.write('botproxy:\n  auth_enabled: true\n  auth_token: "brand-new-key"\n')
        self.assert_allowed(headers={HEADER: "brand-new-key"})
        self.assert_rejected(401, headers={HEADER: TOKEN})

    def test_proxy_section_uses_the_same_cache(self):
        counter, counting = self.counting_reads()
        self.write('botproxy:\n  auth_token: "%s"\nproxy:\n  enabled: false\n' % TOKEN)
        with patch.object(Path, "read_text", counting):
            self.botproxy._proxy_auth_config()
            self.assertIsNone(self.botproxy._socks_proxy())
        self.assertEqual(1, len(counter), counter)

    def test_falls_back_to_the_next_candidate(self):
        """旧单文件布局也读得到：候选顺序由 _config_candidates 决定，不是写死一条路径。"""
        self.write("runtime:\n  auto_prune_channels: false\n")   # 新布局里没有 botproxy 段
        legacy = self.config.parent / "legacy.yaml"
        legacy.write_text('botproxy:\n  auth_token: "%s"\n' % TOKEN, encoding="utf-8")
        with patch.object(self.botproxy, "_config_candidates", lambda: (self.config, legacy)):
            self.assert_allowed(headers={HEADER: TOKEN})
            self.assert_rejected(401, headers={HEADER: "wrong"})


class SourceRatchetTests(unittest.TestCase):
    def body(self, name, source=None):
        tree = ast.parse(source if source is not None
                         else (ROOT / "app" / "botproxy.py").read_bytes().decode("utf-8"))
        node = next(n for n in ast.walk(tree)
                    if isinstance(n, ast.FunctionDef) and n.name == name)
        statements = list(node.body)
        if (statements and isinstance(statements[0], ast.Expr)
                and isinstance(statements[0].value, ast.Constant)
                and isinstance(statements[0].value.value, str)):
            statements = statements[1:]   # 文档串里的"改前长这样"不是实现，扫到就恒假
        return "\n".join(ast.unparse(statement) for statement in statements)

    def test_auth_check_never_reads_the_query_string(self):
        body = self.body("_check_proxy_auth")
        self.assertNotIn("query_params", body)
        self.assertNotIn("proxy_key", body)

    def test_fail_open_shape_is_gone(self):
        body = self.body("_check_proxy_auth")
        self.assertNotIn("if not enabled or not token", body)
        self.assertIn("503", body)

    def test_readers_share_the_cache(self):
        for name in ("_proxy_auth_config", "_socks_proxy"):
            body = self.body(name)
            self.assertIn("_cached_configs()", body, "%s 又回去各自读盘了" % name)
            self.assertNotIn("safe_load", body)
            self.assertNotIn("config_path()", body)

    def test_ratchets_are_not_vacuous(self):
        legacy = ('def _check_proxy_auth(request):\n'
                  '    enabled, token = _proxy_auth_config()\n'
                  '    if not enabled or not token:\n        return\n'
                  "    provided = request.headers.get('X-TG-Proxy-Key', '')"
                  " or request.query_params.get('proxy_key', '')\n"
                  'def _proxy_auth_config():\n'
                  '    with open(config_path()) as f:\n        return yaml.safe_load(f)\n')
        self.assertIn("query_params", self.body("_check_proxy_auth", legacy))
        self.assertIn("if not enabled or not token", self.body("_check_proxy_auth", legacy))
        self.assertNotIn("_cached_configs()", self.body("_proxy_auth_config", legacy))
        # 反证：扫描只看实现，文档串里引用旧写法不该把棘轮点红。
        prose = ('def _check_proxy_auth(request):\n'
                 '    """改前会读 request.query_params，也可能 fail-open。"""\n'
                 '    return None\n')
        self.assertEqual([], [hit for hit in ("query_params", "if not enabled")
                              if hit in self.body("_check_proxy_auth", prose)])


class FrontendKeyTransportTests(unittest.TestCase):
    """图库前端（批次 1 Vue 化后）的密钥传输口径。"""

    def source(self):
        return (ROOT / "frontend" / "src" / "api" / "gallery.ts").read_bytes().decode("utf-8")

    def leaks(self, source):
        """把密钥拼进 URL 的行：查询串会进 uvicorn/反代访问日志与浏览器历史。"""
        return [lineno for lineno, line in enumerate(source.splitlines(), 1)
                if "?key=" in line or "key='+encodeURIComponent" in line]

    def test_gallery_never_puts_the_key_in_a_url(self):
        self.assertEqual([], self.leaks(self.source()))

    def test_gallery_sends_the_key_as_a_header(self):
        self.assertIn("'X-API-Key'", self.source())

    def test_delete_relies_on_the_session_cookie(self):
        """写操作只认管理会话（_check_write_auth），额外挂 key 纯属泄漏。"""
        source = self.source()
        self.assertIn("galleryWrite('/api/gallery/delete', { ids })", source)
        write = source.split("export function galleryWrite", 1)[1].split("}", 1)[0]
        self.assertNotIn("apiKeyHeaders()", write,
                         "写接口不得再挂 API Key（_check_write_auth 只认会话 Cookie + 同源 Origin）")

    def test_scanner_is_not_vacuous(self):
        legacy = "if(sk)q.push('key='+encodeURIComponent(sk));\n"
        self.assertEqual([1], self.leaks(legacy))
        self.assertEqual([], self.leaks("var u=path+'?'+q.join('&');\n"))


class TemplateContractTests(unittest.TestCase):
    """模板要写清 fail-closed 的开关，否则新装只看到一个没有来由的 503。"""

    def section(self):
        source = (ROOT / "config.example.yaml").read_bytes().decode("utf-8")
        return self.slice(source)

    def slice(self, source):
        body = []
        for line in source.split("\nbotproxy:\n", 1)[1].splitlines():
            if line.strip() and not line[:1] in (" ", "\t", "#"):
                break          # 下一个顶层键开始，本段结束
            body.append(line)
        return "\n".join(body)

    def test_documents_the_switch(self):
        for key in ("auth_enabled", "auth_token"):
            self.assertIn(key + ":", self.section())

    def test_documents_the_status_and_header(self):
        section = self.section()
        self.assertIn("503", section)
        self.assertIn("X-TG-Proxy-Key", section)

    def test_slice_helper_is_not_vacuous(self):
        # 反证：段尾之后另一个顶层键不能被算进本段。
        text = "x:\n  a: 1\nbotproxy:\n  auth_token: \"\"\n# note\nchannels:\n  - name: n\n"
        self.assertNotIn("channels", self.slice(text))
        self.assertIn("auth_token", self.slice(text))


if __name__ == "__main__":
    unittest.main()
