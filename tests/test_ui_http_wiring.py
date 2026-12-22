"""全站 fetch 封装接入（frontend.md M14/M15，附带 L11 门户超时）——Vue 版。

批次 2：控制台 9 页 + 登录页 + 门户/图库已全部 Vue 化。旧的 `app/static/ui-http.js`
（tgFetch / tgPolling）与各页静态脚本已下线，全部请求收口到 `frontend/src/api/`：
  - `api/http.ts`：同源凭证、默认 15s 超时、非 2xx 保留 detail、401 交回调用方；
  - `api/admin.ts`：控制台 JSON API（adminGet / adminPost / …，自动带 CSRF 字段）；
  - `api/gallery.ts` / `api/portal.ts`：公开页接口。
本文件钉死等价口径：
1. 源码里不得出现裸 `fetch(`（只能出现在 api/http.ts）；
2. 轮询不得用 `setInterval`（统一 setTimeout 链 + visibilitychange，见 composables/usePolling.ts）；
3. 二维码轮询有次数上限、切页签会停、失败有提示；
4. 门户三个状态请求有超时，401 回退访客卡片。
"""

import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TG_DATA_DIR", str(ROOT / "data"))

FRONTEND_SRC = ROOT / "frontend" / "src"
FE_HTTP = (FRONTEND_SRC / "api" / "http.ts").read_text(encoding="utf-8")
FE_ADMIN_API = (FRONTEND_SRC / "api" / "admin.ts").read_text(encoding="utf-8")
FE_PORTAL_API = (FRONTEND_SRC / "api" / "portal.ts").read_text(encoding="utf-8")
FE_PORTAL_PAGE = (FRONTEND_SRC / "pages" / "PortalPage.vue").read_text(encoding="utf-8")
FE_TG_LOGIN = (FRONTEND_SRC / "pages" / "TgLogin.vue").read_text(encoding="utf-8")
FE_JUNK_PAGE = (FRONTEND_SRC / "pages" / "admin" / "JunkPage.vue").read_text(encoding="utf-8")
FE_POLLING = (FRONTEND_SRC / "composables" / "usePolling.ts").read_text(encoding="utf-8")
FE_ADMIN_API_SRC = FE_ADMIN_API


def frontend_sources():
    return sorted(p for p in FRONTEND_SRC.rglob("*") if p.suffix in (".ts", ".vue"))


# 裸 fetch(：排除 httpRequest(、adminGet( 这类带前缀的调用
BARE_FETCH = re.compile(r'(?<![\w$.])fetch\s*\(')


class HttpLayerTests(unittest.TestCase):
    """封装层本身：页面接入的前提是它有可信行为。"""

    def test_same_origin_credentials_and_default_timeout(self):
        self.assertIn("credentials: 'same-origin'", FE_HTTP)
        self.assertIn("const DEFAULT_TIMEOUT = 15000", FE_HTTP)
        self.assertIn("opts.timeout ?? DEFAULT_TIMEOUT", FE_HTTP)
        self.assertIn("throw new HttpError('请求超时，请稍后重试', 0)", FE_HTTP)

    def test_non_2xx_keeps_server_detail(self):
        self.assertIn("typeof value === 'string'", FE_HTTP)
        self.assertIn("return detail || `请求失败（HTTP ${status}）`", FE_HTTP)

    def test_401_carries_status_for_the_caller(self):
        self.assertIn("throw new HttpError('登录已过期，请重新登录', 401)", FE_HTTP)
        self.assertIn("opts.onUnauthorized?.(response.status)", FE_HTTP)

    def test_no_csrf_header_dead_code(self):
        # 头注释要说明「故意不发这个头」，所以先剥掉注释再查代码。
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", FE_HTTP, flags=re.S)
        self.assertNotIn("X-CSRF-Token", code,
                         "后端全仓不读这个头（历史 ui-http.js 里那一行是死代码）")
        self.assertNotIn("csrf", code.lower())

    def test_external_abort_is_not_translated_into_a_timeout(self):
        """翻页/切分类的主动 abort 必须原样抛出，否则会被当成超时提示。"""
        self.assertIn("if (timedOut) throw new HttpError('请求超时，请稍后重试', 0)", FE_HTTP)
        self.assertIn("      throw error", FE_HTTP)


class AdminApiTests(unittest.TestCase):
    """控制台 JSON API 客户端：所有写请求走 urlencoded + CSRF 字段（不是 X-CSRF-Token 头）。"""

    def test_json_mode_headers(self):
        self.assertIn("X-Requested-With", FE_ADMIN_API)
        self.assertIn("'fetch'", FE_ADMIN_API)
        self.assertIn("'Accept': 'application/json'", FE_ADMIN_API) if "'Accept': 'application/json'" in FE_ADMIN_API else self.assertIn("application/json", FE_ADMIN_API)

    def test_post_is_urlencoded_with_csrf(self):
        self.assertIn("application/x-www-form-urlencoded", FE_ADMIN_API)
        self.assertIn("csrf", FE_ADMIN_API)

    def test_unauthorized_redirects_to_login(self):
        self.assertIn("/admin/login?expired=1", FE_ADMIN_API)

    def test_admin_pages_use_the_api_layer_not_raw_fetch(self):
        for name in ("DashboardPage.vue", "StatsPage.vue", "CategoriesPage.vue",
                     "AiClassifyPage.vue", "JunkPage.vue", "SimilarPage.vue",
                     "TrashPage.vue", "ApiPage.vue", "ExportPage.vue"):
            text = (FRONTEND_SRC / "pages" / "admin" / name).read_text(encoding="utf-8")
            self.assertIsNone(BARE_FETCH.search(text), f"{name} 绕过 api 层直接 fetch")
            self.assertIn("api/admin", text, f"{name} 没有走 api/admin")


class NoBareFetchTests(unittest.TestCase):
    def test_frontend_fetch_lives_only_in_the_wrapper(self):
        """全站 fetch 只能出现在 api/http.ts（等价于「全站只走 tgFetch」）。"""
        offenders = []
        for path in frontend_sources():
            if path.parent.name == "api" and path.name == "http.ts":
                continue
            hits = BARE_FETCH.findall(path.read_text(encoding="utf-8"))
            if hits:
                offenders.append(f"{path.name}: {len(hits)} 处")
        self.assertEqual([], offenders, f"绕过 httpRequest 直接 fetch：{offenders}")
        self.assertEqual(1, len(BARE_FETCH.findall(FE_HTTP)),
                         "http.ts 应当只有一处 fetch 调用")


class PollingTests(unittest.TestCase):
    def test_no_set_interval_anywhere(self):
        """轮询统一 setTimeout 链 + visibilitychange；后端标签页自动暂停。"""
        for path in frontend_sources():
            self.assertNotIn("setInterval", path.read_text(encoding="utf-8"),
                             f"{path.name} 仍用 setInterval 做轮询")

    def test_polling_helper_pauses_when_hidden(self):
        self.assertIn("document.hidden", FE_POLLING)
        self.assertIn("visibilitychange", FE_POLLING)

    def test_junk_scan_poll_is_started_and_stopped(self):
        self.assertIn("usePolling", FE_JUNK_PAGE)
        self.assertIn("4000", FE_JUNK_PAGE, "图库检测页扫描轮询 4s 口径丢了")
        self.assertIn("pollError", FE_JUNK_PAGE)
        self.assertIn(">= 3", FE_JUNK_PAGE, "连续失败 3 次才提示")


class QrLifecycleTests(unittest.TestCase):
    """M15：切页签不再空转、有次数上限、定时器不会叠。"""

    def test_attempt_cap_and_expired_copy(self):
        self.assertIn("qrTries > 150", FE_TG_LOGIN)
        self.assertIn("二维码已过期，请重新获取", FE_TG_LOGIN)

    def test_start_stops_previous_poll(self):
        self.assertIn("function startQrPolling", FE_TG_LOGIN)
        self.assertIn("stopQrPolling()", FE_TG_LOGIN)

    def test_tab_switch_cancels_pending_qr(self):
        self.assertIn("cancelQR()", FE_TG_LOGIN)
        self.assertIn("/api/tg/login/cancel", FE_TG_LOGIN)
        self.assertIn("_method: 'POST'", FE_TG_LOGIN)

    def test_repeated_failures_are_reported(self):
        self.assertIn("登录状态读取失败", FE_TG_LOGIN)
        self.assertIn("qrTries >= 3", FE_TG_LOGIN)


class PortalTests(unittest.TestCase):
    """L11：门户三个状态请求要有超时，且失败语义不变（Vue 版）。"""

    def test_health_and_status_requests_have_timeouts(self):
        self.assertIn("httpRequest('/api/health', { timeout: 6000 })", FE_PORTAL_API)
        self.assertIn("httpRequest<TgSessionResponse>('/api/tg/session/info', { timeout: 6000 })",
                      FE_PORTAL_API)
        self.assertIn("httpRequest<StatusSnapshot>('/api/status', { timeout: 8000 })",
                      FE_PORTAL_API)

    def test_unauthenticated_status_still_falls_back_to_guest_cards(self):
        self.assertIn("error instanceof HttpError && error.status === 401", FE_PORTAL_PAGE)
        self.assertIn("需登录后浏览", FE_PORTAL_PAGE)

    def test_session_line_uses_hidden_attribute(self):
        self.assertIn('id="status-session" class="status-line" :class="session.tone" '
                      ':hidden="session.hidden"', FE_PORTAL_PAGE)
        self.assertNotIn('id="status-session" style="display:none"', FE_PORTAL_PAGE)


if __name__ == "__main__":
    unittest.main()
