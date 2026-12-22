"""批次 3 低风险缺陷（frontend.md L1/L2/L9/L10/L12）的回归护栏。

这五条都是"一行改法"，但正因为小，最容易在下一次顺手重构里被改回去：
`pattern` 的多余转义、门户状态字斜体、防缩放断点、head 里的同步脚本、缺 `<main>` 地标。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"
# Phase 3 视图层拆分：admin.py 只剩业务层，渲染源在 views/，合并扫描
ADMIN_PY = chr(10).join(p.read_text(encoding="utf-8") for p in
                      [(ROOT / "app" / "admin.py"), *sorted((ROOT / "app" / "views").glob("*.py"))])
ADMIN_WEB_PY = (ROOT / "app" / "admin_web.py").read_text(encoding="utf-8")
# 门户 / 图库已 Vue 化（批次 1）：样式契约改读 frontend/src/styles（与 app/static 逐字节一致）
GALLERY_CSS = (ROOT / "frontend" / "src" / "styles" / "gallery.css").read_text(encoding="utf-8")
PORTAL_CSS = (ROOT / "frontend" / "src" / "styles" / "portal.css").read_text(encoding="utf-8")
AUTH_CSS = (ROOT / "frontend" / "src" / "styles" / "auth.css").read_text(encoding="utf-8")
ADMIN_CSS = (ROOT / "frontend" / "src" / "styles" / "admin.css") if False else (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding="utf-8")
# 批次 2：旧回收站页 trash.html/trash.js 已 Vue 化 → TrashPage.vue
FRONTEND_SRC = ROOT / "frontend" / "src"
TRASH_PAGE = (FRONTEND_SRC / "pages" / "admin" / "TrashPage.vue").read_text(encoding="utf-8")
API_PAGE = (FRONTEND_SRC / "pages" / "admin" / "ApiPage.vue").read_text(encoding="utf-8")
ADMIN_LOGIN = (FRONTEND_SRC / "pages" / "AdminLogin.vue").read_text(encoding="utf-8")
CATEGORIES = (FRONTEND_SRC / "pages" / "admin" / "CategoriesPage.vue").read_text(encoding="utf-8")


def _media_blocks(css, width):
    """取出 `@media(max-width:<width>px){…}` 的块体，按花括号配对截取（块内还有嵌套规则）。"""
    blocks = []
    for m in re.finditer(r'@media\(max-width:%dpx\)\s*\{' % width, css):
        depth, end = 1, m.end()
        while end < len(css) and depth:
            if css[end] == "{":
                depth += 1
            elif css[end] == "}":
                depth -= 1
            end += 1
        blocks.append(css[m.end():end - 1])
    return blocks


class ApiKeyPatternTests(unittest.TestCase):
    """L1 + M36：字符类里的短横线必须转义。

    - 未转义（`[A-Za-z0-9_-]`）：浏览器按 `v` 标志编译 pattern，Chrome 直接判语法错误
      并放弃该字段的格式校验——密钥哪怕填 `ab!` 也能提交，M36 的字段级错误也就永远不会触发；
    - 过度转义（`\\\\-`）：反斜杠本身成了合法字符，与提示文案矛盾。
    两种都在这条测试里钉住，只允许 `[A-Za-z0-9_\\-]` 这一种写法。
    """

    def test_pattern_escapes_the_literal_dash(self):
        # 源码里成对写 \\-，渲染出的 HTML 才有一个反斜杠（批次 2：模板在 ApiPage.vue）
        template = API_PAGE[API_PAGE.index("<template>"):]
        self.assertIn(r""":pattern="'[A-Za-z0-9_\\-]{4,64}'" """.strip(), template)
        self.assertNotIn(r"[A-Za-z0-9_-]{4,64}", template)
        self.assertNotIn(r"[A-Za-z0-9_\\\\-]{4,64}", template)

    def test_rendered_pattern_allows_only_expected_chars(self):
        """与 ApiPage.vue 的 pattern 同口径：渲染出来只能有一个反斜杠，且只允许预期字符。"""
        import re as _re
        rendered = r"[A-Za-z0-9_\-]{4,64}"
        self.assertEqual(rendered.count("\\"), 1)
        self.assertTrue(_re.fullmatch(rendered, "abcd"))
        self.assertTrue(_re.fullmatch(rendered, "a_b-c9"))
        self.assertFalse(_re.fullmatch(rendered, "ab\\cd"))
        self.assertFalse(_re.fullmatch(rendered, "ab!c"))


class PortalStatusTypographyTests(unittest.TestCase):
    """L2：状态点用 `<i>`、文字用 `<em>`，两者都不该渲染成斜体。"""

    def test_card_status_resets_font_style(self):
        block = next(l for l in PORTAL_CSS.splitlines() if ".card-status em" in l)
        self.assertIn("font-style:normal", block)


class InputZoomGuardTests(unittest.TestCase):
    """L9：iOS 聚焦放大在 601–760px 同样会发生，16px 规则不能只挂在 ≤640 档。"""

    def test_admin_inputs_bump_to_16px_at_760(self):
        # M18：这条元素级规则已锚到表单容器上，判据跟着换成锚定后的写法
        # Phase 3 §5.2：多行格式化后改结构化断言
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parent))
        from _css import iter_rules as _css_iter
        sel = ":where(form,.ui-form) :is(input,textarea,select)"
        self.assertTrue(
            any("font-size:var(--fs-16)" in d
                for ctx, s, d in _css_iter(ADMIN_CSS)
                if ctx == "@media(max-width:760px)" and s == sel),
            "admin.css 的 16px 防缩放未在 ≤760 档生效")
        for b in _media_blocks(ADMIN_CSS, 640):
            self.assertNotIn(":is(input,textarea,select){font-size", b,
                             "同一条规则不该在 640 档重复定义（断点收敛 M9）")

    def test_gallery_search_input_bumps_to_16px(self):
        self.assertIn(".gallery-search input{height:36px;font-size:var(--fs-16)}", GALLERY_CSS)


class GalleryHeaderAlignmentTests(unittest.TestCase):
    """结构护栏：头部控件共用高度，搜索组不能继承独立工具栏的下边距。"""

    def test_header_controls_share_one_height(self):
        self.assertIn("--gallery-control-h:38px", GALLERY_CSS)
        heights = re.findall(r"height:var\(--gallery-control-h(?:,38px)?\)", GALLERY_CSS)
        self.assertEqual(len(heights), 5)

    def test_search_tools_have_no_toolbar_margin(self):
        rule = re.search(r"^\.gallery-tools\{([^}]*)\}", GALLERY_CSS, re.M)
        self.assertIsNotNone(rule)
        self.assertNotIn("margin-bottom", rule.group(1))


class ScriptPlacementTests(unittest.TestCase):
    """L10：共享库同步脚本留在 head 会阻塞首帧，其它页都在 `</body>` 前。

    批次 2：控制台页面由 Vite 产物统一提供脚本，入口 HTML 的 head 里只允许
    /ui-theme.js（首帧防闪色），不得再有其它同步脚本。
    """

    def test_head_stays_script_free_except_theme(self):
        for name in ("portal.html", "gallery.html", "admin.html", "tg-login.html"):
            html = (ROOT / "frontend" / name).read_text(encoding="utf-8")
            head = html[:html.index("</head>")]
            self.assertIn("ui-theme.js", head, f"{name} 的 head 缺主题脚本")
            self.assertNotIn("admin.js", head, f"{name} 的 head 还挂着旧管理脚本")
            self.assertNotIn("ui-dialog.js", head)

    def test_control_pages_have_no_legacy_script_tags(self):
        for stale in ("/admin.js", "/trash.js", "/similar.js", "/ui-dialog.js", "/ui-http.js",
                      "/admin-junk.js", "/admin-stats.js", "/admin-ai.js", "/tg-login.js"):
            self.assertNotIn(stale, TRASH_PAGE + API_PAGE + ADMIN_LOGIN, f"{stale} 仍被绑定")

    def test_trash_page_uses_shared_http_layer(self):
        # 旧 trash.js 用 tgFetch；批次 2 改走 frontend/src/api/admin.ts 的 adminGet/adminPost
        self.assertIn("fetchTrashList", TRASH_PAGE)
        self.assertIn("decideSimilar", TRASH_PAGE)
        self.assertIn("../../api/admin", TRASH_PAGE)


class LoginLandmarkTests(unittest.TestCase):
    """L12：控制台登录页缺 `<main>` 地标，读屏用户拿不到「主要内容」；按钮 36px 偏小。"""

    def test_login_card_is_the_main_landmark(self):
        self.assertIn('<main class="ui-card login-card ui-auth-shell', ADMIN_LOGIN)
        self.assertNotIn('<div class="login-card ui-auth-shell"', ADMIN_LOGIN)

    def test_theme_button_is_at_least_40(self):
        # Phase 2：控制台登录样式外移 auth.css，选择器按页面 scope
        rule = next(l for l in AUTH_CSS.splitlines() if l.startswith(".admin-login .theme-toggle{"))
        self.assertIn("width:40px;height:40px", rule)


if __name__ == "__main__":
    unittest.main()


class LoginSurfaceRegressionTests(unittest.TestCase):
    """2026-12-22 冒烟复测：登录页的 body 作用域类、入场动画、选择器滚动锁。

    三条都是 Vue 化时「样式还在、DOM 没了」造成的静默回归：
    1) auth.css 全部规则挂在 body.admin-login 下，旧 login_html 的 body 带这个类，
       Vue 版共用 admin.html 后丢了 → 登录卡片被拉成整页宽、按钮贴左。
    2) AdminLogin.vue 的 .login-enter / TgLogin.vue 的 .login-panel-enter 从未定义样式。
    3) 旧 body.picker-open{overflow:hidden} 在 Vue 版没有地方挂类名 → 规则成死代码。
    """

    def test_admin_login_body_class_is_managed_by_the_login_page(self):
        self.assertIn("classList.add('admin-login')", ADMIN_LOGIN)
        self.assertIn("classList.remove('admin-login')", ADMIN_LOGIN)
        # admin.html 被 9 个控制台页共用，不能写死这个类（否则 body 变成 flex 居中）
        admin_html = (ROOT / "frontend" / "admin.html").read_text(encoding="utf-8")
        self.assertNotIn('class="admin-login"', admin_html)

    def test_login_enter_animation_has_a_css_definition(self):
        self.assertIn(".login-enter,", AUTH_CSS)
        self.assertIn(".login-panel-enter", AUTH_CSS)
        self.assertIn("@keyframes ui-auth-enter", AUTH_CSS)
        # 只动 transform/opacity（动效底线），且落在 300ms 档
        block = AUTH_CSS[AUTH_CSS.index("@keyframes ui-auth-enter"):]
        self.assertIn("translateY(8px)", block)
        self.assertIn("300ms", AUTH_CSS[AUTH_CSS.index(".login-enter,"):])

    def test_picker_open_locks_body_scroll(self):
        self.assertIn("body.picker-open", ADMIN_CSS)
        self.assertIn("classList.add('picker-open')", CATEGORIES)
        self.assertIn("classList.remove('picker-open')", CATEGORIES)
