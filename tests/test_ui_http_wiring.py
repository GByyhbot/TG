"""全站 fetch 封装接入（frontend.md M14/M15，附带 L11 门户超时）。

`app/static/ui-http.js` 把「超时、非 2xx、401、后台标签页」四类边界收敛成一处，
但只有页面真的引用它才算数。本文件钉死：接入点在、裸 `fetch(` 不再出现、
轮询走 `tgPolling`（隐藏即停、401 即停、连续失败上报），以及二维码轮询不再泄漏。

反面清单（刻意不迁移，勿被"顺手统一"改掉）：
- `app/static/admin.js` 的状态轮询：tests/test_admin.py 依赖
  `fetch('/api/status'` / `credentials:'same-origin'` / `response.status === 401` 三段文本，
  且它自带 AbortController + 指数退避（INVENTORY.md「admin.js 轮询逻辑三段文本保留」）。
- `app/static/admin-stats.js` / `app/static/admin-ai.js`：M11 只是把这两页的内联脚本原样搬出
  admin.py（等价迁移），封装接入属另一件事，动它们会同时改 test_admin.py 的既有契约。
- `app/gallery_html.py` 的 `api()`：需要把 `key=` 拼进查询串并透传 `detail`，与封装层不同构。
"""

import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TG_DATA_DIR", str(ROOT / "data"))

from app.index_html import INDEX_HTML  # noqa: E402
from app.login_html import LOGIN_HTML  # noqa: E402
from app.admin import render_junk_page  # noqa: E402

STATIC_DIR = ROOT / "app" / "static"
HTTP_JS = (STATIC_DIR / "ui-http.js").read_text(encoding="utf-8")
SIMILAR_HTML = (STATIC_DIR / "similar.html").read_text(encoding="utf-8")
SIMILAR_JS = (STATIC_DIR / "similar.js").read_text(encoding="utf-8")
TRASH_HTML = (STATIC_DIR / "trash.html").read_text(encoding="utf-8")
JUNK_HTML = render_junk_page("csrf-token")
# Phase 2 资产外移：门户 / TG 登录的脚本搬到 static/，行为断言跟着换来源。
PORTAL_JS = (STATIC_DIR / "portal.js").read_text(encoding="utf-8")
TG_LOGIN_JS = (STATIC_DIR / "tg-login.js").read_text(encoding="utf-8")
# M11：图库检测页的脚本外移成静态文件，行为断言跟着换来源（封装层要求不变）。
ADMIN_JUNK_JS = (STATIC_DIR / "admin-junk.js").read_text(encoding="utf-8")
ADMIN_STATS_JS = (STATIC_DIR / "admin-stats.js").read_text(encoding="utf-8")
ADMIN_AI_JS = (STATIC_DIR / "admin-ai.js").read_text(encoding="utf-8")

# 静态页写死 `<script src="/ui-http.js">`，Python 模块串在导入时被改写成 `?v=xxxxxxxx`
SCRIPT_TAG = re.compile(r'<script src="/ui-http\.js(\?v=[0-9a-f]{8})?"></script>')
# 裸 fetch(：排除 tgFetch(、window.fetch( 这类带前缀的调用
BARE_FETCH = re.compile(r'(?<![\w$.])fetch\s*\(')

PAGES = {
    "门户": INDEX_HTML + PORTAL_JS,
    "TG 登录": LOGIN_HTML + TG_LOGIN_JS,
    "图库检测": JUNK_HTML,
    "相似审核": SIMILAR_HTML,
    "回收站": TRASH_HTML,
}


class SharedLayerTests(unittest.TestCase):
    """封装层本身：页面接入的前提是它有可信行为。"""

    def test_exports_both_helpers(self):
        self.assertIn("window.tgFetch = tgFetch;", HTTP_JS)
        self.assertIn("window.tgPolling = tgPolling;", HTTP_JS)

    def test_same_origin_credentials_and_default_timeout(self):
        self.assertIn("credentials: 'same-origin'", HTTP_JS)
        self.assertIn("opts.timeout == null ? 15000 : opts.timeout", HTTP_JS)
        self.assertIn("throw httpError('请求超时，请稍后重试', 0)", HTTP_JS)

    def test_non_2xx_keeps_server_detail(self):
        # M14：500/HTML 不能再以「Unexpected token '<'」的形式暴露给用户
        self.assertIn("typeof parsed.detail === 'string'", HTTP_JS)
        self.assertIn("detail || ('请求失败（HTTP ' + status + '）')", HTTP_JS)

    def test_401_lands_on_expired_login(self):
        self.assertIn("var LOGIN_URL = '/admin/login?expired=1';", HTTP_JS)
        self.assertIn("} else if (opts.admin) {", HTTP_JS)
        self.assertIn("location.assign(LOGIN_URL)", HTTP_JS)

    def test_polling_pauses_when_hidden_and_stops_on_401(self):
        self.assertIn("if (stopped || document.hidden) return;", HTTP_JS)
        self.assertIn("document.addEventListener('visibilitychange', onVisibility)", HTTP_JS)
        self.assertIn("if (e && e.status === 401) { stop(); return; }", HTTP_JS)
        self.assertIn("opts.onError(e, failures)", HTTP_JS)


class PageWiringTests(unittest.TestCase):
    def test_every_migrated_page_loads_ui_http(self):
        for name, page in PAGES.items():
            self.assertTrue(SCRIPT_TAG.search(page), f'{name} 未引用 ui-http.js')

    def test_script_preloads_before_first_use(self):
        for name, page in PAGES.items():
            tag = SCRIPT_TAG.search(page)
            self.assertIsNotNone(tag, f'{name} 未引用 ui-http.js')
            use = page.find("tgFetch(")
            if use == -1:
                continue
            self.assertLess(tag.start(), use, f'{name} 的 ui-http.js 加载晚于首次调用')
        self.assertLess(SIMILAR_HTML.index("ui-http.js"), SIMILAR_HTML.index("/admin/similar.js"))
        # M11 之后 junk 的调用点搬到 admin-junk.js，封装层仍须排在它前面。
        self.assertLess(JUNK_HTML.index("ui-http.js"), JUNK_HTML.index("/admin-junk.js"))

    def test_ui_http_is_part_of_admin_shell_bundle(self):
        self.assertIn("UI_HTTP_JS_VERSION = _static_rev(\"ui-http.js\")",
                      (ROOT / "app" / "views" / "shell.py").read_text(encoding="utf-8"))


class NoBareFetchTests(unittest.TestCase):
    def test_migrated_sources_have_no_bare_fetch(self):
        for name, src in list(PAGES.items()) + [("similar.js", SIMILAR_JS),
                                                ("admin-junk.js", ADMIN_JUNK_JS)]:
            hits = BARE_FETCH.findall(src)
            self.assertEqual(hits, [], f"{name} 仍有未接入封装的 fetch 调用：{len(hits)} 处")


class PollingTests(unittest.TestCase):
    def test_stats_and_ai_scripts_use_tgfetch(self):
        """Phase 3 §5.3.1：admin-stats / admin-ai 的自写 fetch 收口到 window.tgFetch。"""
        for name, src in (("admin-stats.js", ADMIN_STATS_JS), ("admin-ai.js", ADMIN_AI_JS)):
            self.assertNotIn("fetch(", src, f"{name} 仍有裸 fetch（应收口 tgFetch）")
            self.assertIn("tgFetch(", src, f"{name} 未接入 tgFetch")

    def test_no_hand_rolled_set_interval_polling(self):
        for name, src in (("图库检测", JUNK_HTML), ("TG 登录", LOGIN_HTML + TG_LOGIN_JS),
                          ("门户", INDEX_HTML + PORTAL_JS), ("回收站", TRASH_HTML),
                          ("similar.js", SIMILAR_JS), ("admin-junk.js", ADMIN_JUNK_JS)):
            self.assertNotIn("setInterval", src, f"{name} 仍用 setInterval 做轮询")

    def test_junk_scan_poll_is_started_and_stopped(self):
        self.assertIn("if (r && !poller) poller = tgPolling(poll, 4000, { onError: pollFailed });", ADMIN_JUNK_JS)
        self.assertIn("else if (!r && poller) { poller.stop(); poller = null; }", ADMIN_JUNK_JS)
        self.assertIn("if (failures < 3) return;", ADMIN_JUNK_JS)
        self.assertIn("var poller = null;", ADMIN_JUNK_JS)

    def test_detection_status_polls_through_helper(self):
        self.assertIn("tgPolling(refresh,15000)", ADMIN_JUNK_JS)
        self.assertIn("tgFetch('/api/status',{timeout:12000", ADMIN_JUNK_JS)


class QrLifecycleTests(unittest.TestCase):
    """M15：切页签不再空转、有次数上限、定时器不会叠。"""

    def test_attempt_cap_and_expired_copy(self):
        self.assertIn("if(qrTries>150){stopQrPolling();", TG_LOGIN_JS)
        self.assertIn("二维码已过期，请重新获取", TG_LOGIN_JS)

    def test_start_stops_previous_poll(self):
        self.assertIn("function startQrPolling(){stopQrPolling();qrTries=0;qrPoll=tgPolling(pollQr,2000,{onError:qrPollFailed})", TG_LOGIN_JS)

    def test_tab_switch_cancels_pending_qr(self):
        self.assertIn("if(!qr&&loginType==='qr')cancelQR();", TG_LOGIN_JS)
        self.assertIn("async function cancelQR(){stopQrPolling();", TG_LOGIN_JS)
        self.assertIn("/api/tg/login/cancel',{login_id:loginId,_method:'POST'}", TG_LOGIN_JS)

    def test_repeated_failures_are_reported(self):
        self.assertIn("function qrPollFailed(e,f){if(f>=3)setQrStatus(", TG_LOGIN_JS)


class PortalTests(unittest.TestCase):
    """L11：门户三个状态请求要有超时，且失败语义不变。"""

    def test_health_and_status_requests_have_timeouts(self):
        self.assertIn("tgFetch('/api/health',{timeout:6000})", PORTAL_JS)
        self.assertIn("tgFetch('/api/tg/session/info',{timeout:6000})", PORTAL_JS)
        self.assertIn("tgFetch('/api/status',{timeout:8000})", PORTAL_JS)

    def test_unauthenticated_status_still_falls_back_to_guest_cards(self):
        self.assertIn("if(e&&e.status===401){", PORTAL_JS)
        self.assertIn("需登录后浏览", PORTAL_JS)

    def test_session_line_uses_hidden_attribute(self):
        self.assertIn('id="status-session" hidden', INDEX_HTML)
        self.assertNotIn('id="status-session" style="display:none"', INDEX_HTML)
        self.assertIn("sessionEl.hidden=false;", PORTAL_JS)


if __name__ == "__main__":
    unittest.main()
