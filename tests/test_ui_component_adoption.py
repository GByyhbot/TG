"""ui.css 共享组件层的采用护栏（frontend.md M1 · 决策见 §6-3、INVENTORY.md）。

改动前的状态：ui.css 定义了 61 个组件类，21 个在任何页面源码里都没出现过；同时各页
自己手写同一种东西——

- `gallery_html.py` 的 `.toast-box`/`.toast` 六条规则与 ui.css `.ui-toast-box`/`.ui-toast`
  逐字重复（`bottom:calc(84px + var(--safe-b))`、`z-index:var(--z-toast)` 完全一致）；
- `.sim-card`/`.trash-card`/`.login-card`/`.card`/`.stats-card` 各写一遍「1px 边框 +
  radius-lg + bg-panel + shadow + min-width:0」这套卡片外壳；
- `.prog-bar`/`.prog-fill` 与 `.ui-progress`/`.ui-progress > i` 同义，且 `.prog-bar`
  在 MP v3 层被第二条 `.prog-bar{height:10px}` 覆盖（同名选择器写两遍）；
- `.ui-modal*` 是 ui-dialog.js 之前的弹窗残留，零引用。

本文件钉的是「收敛结果不再回退」，不是「组件长什么样」：
1. 死块不得复活：ui.css 里没有 `.ui-modal*`，也不再有只被它使用的 `ui-fade-in`。
2. 旧类名不得再出现：`.toast-box`/`.toast{`/`.prog-bar`/`.prog-fill` 在 app 源码中
   只能作为解释性注释存在，选择器与 markup 里必须为零。
3. 卡片外壳只在 `.ui-card` 定义一次：五个页面类（`.card`/`.sim-card`/`.trash-card`/
   `.login-card`/`.stats-card`）不得再声明 ui.css 已提供的 `border`；带该类的元素
   必须同时带 `ui-card`。
4. 采用点必须是活的：`.ui-toast-box`/`.ui-progress`/`.ui-card` 在页面源码里确有使用者。

`test_*_scanner_is_not_vacuous` 用注入回退的方式证明这些判据真的会红。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"

# 批次 2：控制台 9 页 + 登录页已 Vue 化。样式表与页面源都改到 frontend/src 下的
# 对应文件（CSS 与旧 app/static 逐字节一致，视觉冻结）；旧静态页（similar.html /
# trash.html）换成 SimilarPage.vue / TrashPage.vue。
_STYLES = ROOT / "frontend" / "src" / "styles"
SOURCES = {
    "ui.css": _STYLES / "ui.css",
    "admin.css": _STYLES / "admin.css",
    "admin.py": APP / "admin.py",
    "admin_web.py": APP / "admin_web.py",
    "similar.html": ROOT / "frontend" / "src" / "pages" / "admin" / "SimilarPage.vue",
    "trash.html": ROOT / "frontend" / "src" / "pages" / "admin" / "TrashPage.vue",
}
SRC = {name: path.read_text(encoding="utf-8") for name, path in SOURCES.items()}

# 门户 / 图库已 Vue 化（批次 1）：模板与 CSS 换成 frontend/ 下的组件与样式表，
# 护栏口径不变——旧类名不得复活、共享组件必须真被采用。
FRONTEND = ROOT / "frontend" / "src"
PORTAL_PAGE = FRONTEND / "pages" / "PortalPage.vue"
PORTAL_CSS = FRONTEND / "styles" / "portal.css"
GALLERY_PAGE = FRONTEND / "pages" / "GalleryPage.vue"
GALLERY_CSS = FRONTEND / "styles" / "gallery.css"
UI_TOAST = FRONTEND / "components" / "ui" / "UiToast.vue"


def _merged(*paths):
    """Phase 2 资产外移后，页面源 = 模板骨架 + static/ 里的 css/js 合并扫描。"""
    return chr(10).join(path.read_text(encoding="utf-8") for path in paths)


SRC["admin.py"] = (APP / "admin.py").read_text(encoding="utf-8")
SRC["admin_web.py"] = _merged(APP / "admin_web.py", _STYLES / "auth.css")
SRC["StatsPage.vue"] = (ROOT / "frontend" / "src" / "pages" / "admin" / "StatsPage.vue").read_text(encoding="utf-8")
SRC["AdminLogin.vue"] = (ROOT / "frontend" / "src" / "pages" / "AdminLogin.vue").read_text(encoding="utf-8")
SRC["portal"] = _merged(PORTAL_PAGE, PORTAL_CSS)
SRC["gallery"] = _merged(GALLERY_PAGE, GALLERY_CSS, UI_TOAST)
# ui.css 只读 app/static 那一份：frontend/src/styles/ui.css 与它逐字节一致
# （tests/test_frontend_source_guards.py 钉住），合并扫描会把同一条规则数成两条。
# M11：垃圾图页的 JS 外移成静态文件；它不进 SOURCES（类名/卡片扫描口径只看模板与 CSS），
# 但组件选择器是否仍走 .ui-progress，必须继续钉住。
ADMIN_TEMPLATE = chr(10).join(
    p.read_text(encoding="utf-8")
    for p in sorted((ROOT / "frontend" / "src").rglob("*"))
    if p.suffix in (".vue", ".ts"))
ADMIN_JUNK_JS = (ROOT / "frontend" / "src" / "pages" / "admin" / "JunkPage.vue").read_text(encoding="utf-8")

# 卡片外壳由 .ui-card 提供，页面类不得重复声明（--line 是 --border 的别名，见 tokens.css 别名层）
# 页名 -> (写 CSS 的文件, 写 markup 的文件, 该类页面相对 .ui-card 真正保留的差异)
CARD_HOSTS = {
    "portal": (".card", "portal",
               ("border", "border-radius", "background", "box-shadow", "min-width")),
    "similar.html": (".sim-card", "similar.html",
                     ("border", "border-radius", "box-shadow", "min-width")),
    "trash.html": (".trash-card", "trash.html",
                   ("border", "border-radius", "box-shadow", "min-width")),
    "admin_web.py": (".login-card", "AdminLogin.vue",
                     ("border", "border-radius", "background")),
    "admin.css": (".stats-card", "StatsPage.vue", ("border",)),
}


def strip_comments(src):
    out, last = [], 0
    for m in re.finditer(r"/\*.*?\*/", src, re.S):
        out.append(src[last:m.start()])
        out.append("\n" * m.group(0).count("\n"))
        last = m.end()
    out.append(src[last:])
    return "".join(out)


def props(body):
    out = {}
    for decl in body.split(";"):
        name, sep, value = decl.partition(":")
        if sep:
            out[name.strip()] = value.strip()
    return out


def rules_of(selector, src):
    """精确选择器的所有声明体（页面 CSS 混在 Python/HTML 模板里，按文本扫即可）。"""
    return [props(b) for b in re.findall(
        r"(?:^|[};{])\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", strip_comments(src), re.M)]


def class_attrs(src):
    """返回源码里所有 class="…" 的属性值（模板与静态 HTML 通吃）。"""
    return re.findall(r'class="([^"]*)"', src)


DEAD_MODAL_TOKENS = (".ui-modal", ".ui-modal-box", ".ui-modal-title", ".ui-modal-actions",
                     "@keyframes ui-fade-in")


def dead_modal_hits(css):
    return [tok for tok in DEAD_MODAL_TOKENS if tok in strip_comments(css)]


class DeadLayerTests(unittest.TestCase):
    def test_ui_modal_block_is_gone(self):
        self.assertEqual(dead_modal_hits(SRC["ui.css"]), [],
                         "ui.css 弹窗死块回来了（弹层请统一走 ui-dialog.js）")
        attrs = [attr for name in SRC for attr in class_attrs(SRC[name])]
        self.assertEqual([a for a in attrs if "ui-modal" in a], [],
                         "模板里又出现了 ui-modal 类名")

    def test_pop_in_keyframe_still_used_by_toast(self):
        code = strip_comments(SRC["ui.css"])
        self.assertEqual(len(re.findall(r"@keyframes ui-pop-in", code)), 1)
        self.assertRegex(code, r"\.ui-toast\s*\{[^}]*animation:\s*ui-pop-in")

    def test_dead_block_scanner_is_not_vacuous(self):
        legacy = ".ui-modal-box { padding:1px; animation: ui-fade-in 1s; }"
        self.assertIn("@keyframes ui-fade-in", "@keyframes ui-fade-in{from{opacity:0}}")
        self.assertIn(".ui-modal-box", legacy)
        self.assertIn(".ui-modal", legacy)


class ToastConvergenceTests(unittest.TestCase):
    def test_gallery_no_longer_defines_its_own_toast(self):
        code = strip_comments(SRC["gallery"])
        for gone in (".toast-box{", ".toast{", ".toast.success{", ".toast.error{",
                     ".toast.info{", ".toast.out{", "@keyframes toast-in"):
            self.assertNotIn(gone, code, f"图库又自带一套 toast：{gone}")

    def test_gallery_markup_uses_the_shared_component(self):
        toast = UI_TOAST.read_text(encoding="utf-8")
        self.assertIn('<div id="toastBox" class="ui-toast-box" aria-live="polite">', toast)
        self.assertIn('class="ui-toast"', toast, "提示本体必须挂 ui.css 的 .ui-toast")
        self.assertIn(":class=\"[toast.kind, { out: toast.out }]\"", toast)
        page = GALLERY_PAGE.read_text(encoding="utf-8")
        self.assertIn("import UiToast from '../components/ui/UiToast.vue'", page)
        self.assertIn("<UiToast />", page, "图库页没有挂载共享 toast 组件")

    def test_sel_mode_offsets_follow_the_component(self):
        code = strip_comments(SRC["gallery"])
        self.assertIn("body.sel-mode .ui-toast-box{bottom:calc(156px + var(--safe-b))}", code)
        self.assertIn("@media(max-width:640px){body.sel-mode .ui-toast-box{bottom:calc(216px + var(--safe-b))}}", code)
        self.assertNotIn("sel-mode .toast-box", code, "选择模式抬升规则还指向旧类名")

    def test_fab_clearance_delta_survives(self):
        """90vw 的组件宽度在窄屏会压住「返回顶部」按钮，这条页面差异必须留着。"""
        body = rules_of(".ui-toast-box .ui-toast", SRC["gallery"])
        self.assertEqual(len(body), 1, f"让位规则应当只有一条：{body}")
        self.assertIn("calc(100vw - 88px)", body[0].get("max-width", ""))

    def test_toast_scanner_is_not_vacuous(self):
        legacy = ".toast-box{position:fixed}.toast{padding:1px}@keyframes toast-in{to{opacity:1}}"
        self.assertTrue([g for g in (".toast-box{", ".toast{", "@keyframes toast-in")
                         if g in strip_comments(legacy)], "扫描器抓不到被回退的旧类")
        self.assertEqual(rules_of(".ui-toast-box .ui-toast", legacy), [],
                         "精确选择器扫描把 .toast-box 误当成 .ui-toast-box")


class CardConvergenceTests(unittest.TestCase):
    def test_shell_props_declared_once(self):
        for name, (sel, _, shell) in CARD_HOSTS.items():
            for body in rules_of(sel, SRC[name]):
                duplicated = [p for p in shell if p in body]
                self.assertEqual(duplicated, [],
                                 f"{name} 的 {sel} 又自己声明了外壳属性 {duplicated}——"
                                 f"外壳只在 ui.css `.ui-card` 写一次")

    def test_card_elements_carry_ui_card(self):
        for name, (sel, markup_file, _) in CARD_HOSTS.items():
            local = sel[1:]
            hits = [attr for attr in class_attrs(SRC[markup_file])
                    if re.search(r"(^|\s)" + re.escape(local) + r"($|\s)", attr)]
            self.assertTrue(hits, f"{markup_file} 里已没有使用 .{local} 的元素")
            missing = [attr for attr in hits if "ui-card" not in attr.split()]
            self.assertEqual(missing, [], f"{name}：这些元素漏挂 ui-card → {missing}")

    def test_ui_card_actually_provides_the_shell(self):
        bodies = [b for b in rules_of(".ui-card", SRC["ui.css"]) if "border" in b]
        self.assertEqual(len(bodies), 1, f".ui-card 的外壳应当只写一遍：{bodies}")
        for prop in ("border", "border-radius", "background", "box-shadow", "min-width", "padding"):
            self.assertIn(prop, bodies[0], f".ui-card 少了 {prop}，页面类的省略就成了悬空引用")

    def test_index_card_hover_comes_from_the_component(self):
        code = strip_comments(SRC["portal"])
        self.assertFalse(re.search(r"\.card:hover\s*\{", code),
                         "悬停抬起又回到页内定义（该由 .ui-card.hover-lift 负责）")
        self.assertRegex(strip_comments(SRC["ui.css"]),
                         r"\.ui-card\.hover-lift:hover\s*\{[^}]*transform:\s*translateY\(-2px\)")

    def test_card_scanner_is_not_vacuous(self):
        legacy = ".sim-card { padding:22px 24px; background:var(--surface); border:1px solid var(--line); }"
        self.assertEqual(rules_of(".sim-card", legacy),
                         [{"padding": "22px 24px", "background": "var(--surface)",
                           "border": "1px solid var(--line)"}])
        _, _, shell = CARD_HOSTS["similar.html"]
        self.assertEqual([p for p in shell if p in rules_of(".sim-card", legacy)[0]],
                         ["border"], "外壳重复本应被抓到")
        bare = '<section class="sim-card"><h3>x</h3></section>'
        self.assertEqual([a for a in class_attrs(bare) if "ui-card" not in a.split()],
                         ["sim-card"], "漏挂 ui-card 的元素本该被抓到")


PROGRESS_TOKENS = (".prog-bar", ".prog-fill", 'class="prog-bar"', 'class="prog-fill"')


def progress_hits(src):
    code = strip_comments(src)
    return [tok for tok in PROGRESS_TOKENS if tok in code]


class ProgressConvergenceTests(unittest.TestCase):
    def test_old_progress_classes_are_gone(self):
        for name in ("admin.py", "admin.css", "admin_web.py"):
            self.assertEqual(progress_hits(SRC[name]), [], f"{name} 仍在用页内进度条")
        self.assertEqual(progress_hits(ADMIN_TEMPLATE), [], "控制台 Vue 模板仍在用旧进度条类名")

    def test_shared_progress_component_is_in_use(self):
        self.assertIn("ui-progress", ADMIN_JUNK_JS, "图库检测页没有用共享进度条")
        self.assertIn("ui-progress", ADMIN_TEMPLATE, "控制台没有任何页面使用 .ui-progress")
        # 进度条数据变量只投 --pct，宽度规则留在 ui.css
        self.assertIn("--pct", ADMIN_JUNK_JS)
        self.assertNotIn('style="width:', ADMIN_TEMPLATE, "进度条又退回内联宽度")
        # M20：进度条只投数据（--pct），宽度规则留在 ui.css / 容器类留在 admin.css。
        self.assertNotIn('style="width:', SRC["admin.py"], "进度条又退回内联宽度")
        self.assertIn("width: var(--pct, 0%)", SRC["ui.css"])
        self.assertEqual(rules_of(".progress-inline", SRC["admin.css"]),
                         [{"max-width": "480px", "margin-top": "var(--space-3)"}])

    def test_progress_scanner_is_not_vacuous(self):
        legacy = ('<div class="prog-bar"><div class="prog-fill" style="width:30%"></div></div>\n'
                  ".prog-bar{height:8px}.prog-fill{height:100%}")
        self.assertEqual(progress_hits(legacy), list(PROGRESS_TOKENS), "旧进度条回来了却没被抓到")
        self.assertEqual(progress_hits("/* .prog-bar 已删除 */"), [], "注释里的历史名字不该算违规")


if __name__ == "__main__":
    unittest.main()
