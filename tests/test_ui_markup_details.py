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
INDEX_PY = (ROOT / "app" / "index_html.py").read_text(encoding="utf-8")
GALLERY_PY = (ROOT / "app" / "gallery_html.py").read_text(encoding="utf-8")
# Phase 2 资产外移：样式契约改读 static/ 下的 CSS
GALLERY_CSS = (ROOT / "app" / "static" / "gallery.css").read_text(encoding="utf-8")
PORTAL_CSS = (ROOT / "app" / "static" / "portal.css").read_text(encoding="utf-8")
AUTH_CSS = (ROOT / "app" / "static" / "auth.css").read_text(encoding="utf-8")
ADMIN_CSS = (STATIC_DIR / "admin.css").read_text(encoding="utf-8")
TRASH_HTML = (STATIC_DIR / "trash.html").read_text(encoding="utf-8")
TRASH_JS = (STATIC_DIR / "trash.js").read_text(encoding="utf-8")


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
        # 源码里成对写 `\\-`，渲染出的 HTML 才有一个反斜杠
        self.assertIn(r'pattern="[A-Za-z0-9_\\-]{{4,64}}"', ADMIN_PY)
        self.assertNotIn(r'pattern="[A-Za-z0-9_-]{{4,64}}"', ADMIN_PY)
        self.assertNotIn(r'pattern="[A-Za-z0-9_\\\\-]{{4,64}}"', ADMIN_PY)

    def test_rendered_pattern_allows_only_expected_chars(self):
        from app.admin import _render_api_panel

        page = _render_api_panel("csrf", "abc_123", True)
        rendered = re.search(r'pattern="([^"]+)"', page).group(1)
        self.assertEqual(rendered, r"[A-Za-z0-9_\-]{4,64}")
        # 渲染出来只能有一个反斜杠：两个会让 `\` 进入字符类
        self.assertEqual(rendered.count("\\"), 1)
        self.assertTrue(re.fullmatch(rendered, "abcd"))
        self.assertTrue(re.fullmatch(rendered, "a_b-c9"))
        self.assertFalse(re.fullmatch(rendered, "ab\\cd"))
        self.assertFalse(re.fullmatch(rendered, "ab!c"))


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
    """L10：共享库同步脚本留在 head 会阻塞首帧，其它页都在 `</body>` 前。"""

    def test_libraries_load_after_main(self):
        self.assertLess(TRASH_HTML.index("</main>"), TRASH_HTML.index('src="/ui-dialog.js"'))
        self.assertLess(TRASH_HTML.index("</main>"), TRASH_HTML.index('src="/ui-http.js"'))

    def test_libraries_precede_the_external_call_sites(self):
        self.assertRegex(TRASH_HTML, r'src="/trash\.js(?:\?v=[^"]+)?"')
        for script in ("ui-dialog.js", "ui-http.js"):
            self.assertLess(TRASH_HTML.index(script), TRASH_HTML.index('src="/trash.js'),
                            f"{script} 必须早于回收站外部脚本")
        self.assertIn("tgFetch(", TRASH_JS)

    def test_head_stays_script_free_except_theme(self):
        head = TRASH_HTML[:TRASH_HTML.index("</head>")]
        self.assertIn("ui-theme.js", head)
        self.assertNotIn("ui-dialog.js", head)


class LoginLandmarkTests(unittest.TestCase):
    """L12：控制台登录页缺 `<main>` 地标，读屏用户拿不到「主要内容」；按钮 36px 偏小。"""

    def test_login_card_is_the_main_landmark(self):
        self.assertIn('<main class="ui-card login-card ui-auth-shell">', ADMIN_WEB_PY)
        self.assertNotIn('<div class="login-card ui-auth-shell">', ADMIN_WEB_PY)

    def test_theme_button_is_at_least_40(self):
        # Phase 2：控制台登录样式外移 auth.css，选择器按页面 scope
        rule = next(l for l in AUTH_CSS.splitlines() if l.startswith(".admin-login .theme-toggle{"))
        self.assertIn("width:40px;height:40px", rule)


if __name__ == "__main__":
    unittest.main()
