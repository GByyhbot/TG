# -*- coding: utf-8 -*-
"""靛夜 2.0 UI 布局重构的结构护栏（R1-R4，REFACTOR_AND_GPU_PLAN 同代指令）。

每条断言钉住本轮重构的核心结构契约：
  R1 管理台分组侧边栏（单一来源 + 双栏壳 + 静态页占位注入）
  R2 图库沉浸式（去框瀑布流 + 灯箱手势）
  R3 门户 Bento + 概览三层 KPI
  R4 review.css 去重 + 排除模型的汇总显示
"""
from html.parser import HTMLParser
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
sys_path = str(ROOT)
import sys
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

FRONTEND = ROOT / "frontend" / "src"
GALLERY_CSS = (FRONTEND / "styles" / "gallery.css").read_text(encoding="utf-8")
REVIEW_CSS = (FRONTEND / "styles" / "review.css").read_text(encoding="utf-8")
PORTAL_CSS = (FRONTEND / "styles" / "portal.css").read_text(encoding="utf-8")
# 批次 2：旧 similar.html / trash.html 已 Vue 化 → SimilarPage.vue / TrashPage.vue
SIMILAR_HTML = (FRONTEND / "pages" / "admin" / "SimilarPage.vue").read_text(encoding="utf-8")
TRASH_HTML = (FRONTEND / "pages" / "admin" / "TrashPage.vue").read_text(encoding="utf-8")
ADMIN_LAYOUT = (FRONTEND / "layouts" / "AdminLayout.vue").read_text(encoding="utf-8")
UI_SIDEBAR = (FRONTEND / "components" / "shell" / "UiSidebar.vue").read_text(encoding="utf-8")
CATEGORIES_PAGE = (FRONTEND / "pages" / "admin" / "CategoriesPage.vue").read_text(encoding="utf-8")
AI_PAGE = (FRONTEND / "pages" / "admin" / "AiClassifyPage.vue").read_text(encoding="utf-8")
DASHBOARD_PAGE = (FRONTEND / "pages" / "admin" / "DashboardPage.vue").read_text(encoding="utf-8")
# 门户 / 图库已 Vue 化（批次 1）：DOM 契约在组件模板里
LIGHTBOX = (FRONTEND / "components" / "gallery" / "Lightbox.vue").read_text(encoding="utf-8")
SEL_BAR = (FRONTEND / "components" / "gallery" / "SelBar.vue").read_text(encoding="utf-8")
PORTAL_PAGE = (FRONTEND / "pages" / "PortalPage.vue").read_text(encoding="utf-8")


def vue_templates():
    """所有 .vue 的 <template> 块（标签配对检查的对象）。"""
    for path in sorted(FRONTEND.rglob("*.vue")):
        match = re.search(r"<template>([\s\S]*)</template>", path.read_text(encoding="utf-8"))
        if match:
            yield path.name, match.group(1)


class AdminSidebarLayoutTests(unittest.TestCase):
    """R1：双栏应用壳是管理台唯一外壳，分组侧边栏只有一个定义来源（Vue 版）。"""

    def test_shell_uses_admin_layout_with_sidebar(self):
        self.assertIn('<div class="ui-admin-layout">', ADMIN_LAYOUT)
        self.assertIn("<UiSidebar", ADMIN_LAYOUT)
        self.assertIn('<nav class="ui-sidebar" aria-label="控制台导航">', UI_SIDEBAR)
        self.assertNotIn('class="ui-subtabs"', ADMIN_LAYOUT, "旧横栏不得回归")
        # 侧栏当前页用 .is-context 弱高亮，aria-current 只归顶栏
        self.assertIn("props.markCurrent ? 'nav-link active' : 'nav-link is-context'", UI_SIDEBAR)

    def test_static_pages_use_layout_and_placeholder(self):
        """旧静态页的占位注入已删：控制台页面都是 RouterView 里的子页，外壳统一由 AdminLayout 提供。"""
        for name, page in (("SimilarPage.vue", SIMILAR_HTML), ("TrashPage.vue", TRASH_HTML)):
            self.assertNotIn("ui-sidebar-group", page, f"{name} 不得手写侧栏分组")
            self.assertNotIn("ui-admin-layout", page, f"{name} 不得自带外壳（外壳在 AdminLayout）")

    def test_sidebar_groups_defined_once_and_complete(self):
        from app.ui_nav import ADMIN_NAV_GROUPS
        text = (ROOT / "app" / "ui_nav.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("ADMIN_NAV_GROUPS = ("), 1)
        pages = [href for _, items in ADMIN_NAV_GROUPS for href, _ in items]
        self.assertEqual(sorted(set(pages)), sorted(pages))
        self.assertEqual(len(pages), 9)
        for admin_page in ("/admin", "/admin/stats", "/admin/categories",
                           "/admin/ai-classify", "/admin/junk", "/admin/similar", "/admin/trash",
                           "/admin/api", "/admin/export"):
            self.assertIn(admin_page, pages)
        # 前端侧栏同源：ADMIN_NAV_GROUPS 也在 adminNav.ts 里定义一次
        admin_nav_ts = (FRONTEND / "shared" / "adminNav.ts").read_text(encoding="utf-8")
        self.assertIn("ADMIN_NAV_GROUPS", admin_nav_ts)
        for href in pages:
            self.assertIn(f"'{href}'", admin_nav_ts)


class GalleryImmersiveTests(unittest.TestCase):
    """R2：去框瀑布流与灯箱手势。"""

    def test_gallery_frame_is_frameless(self):
        rule = GALLERY_CSS.split(".gallery-frame{", 1)[1].split("}", 1)[0]
        self.assertIn("border:0", rule)
        self.assertIn("background:transparent", rule)
        self.assertNotIn("max-height", rule)
        self.assertNotIn("overflow-y", rule)

    def test_lightbox_has_touch_swipe_and_meta_bar(self):
        self.assertIn('@touchstart.passive="onTouchStart"', LIGHTBOX)
        self.assertIn('@touchend.passive="onTouchEnd"', LIGHTBOX)
        self.assertIn("Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5", LIGHTBOX)
        self.assertIn('id="lightboxMeta"', LIGHTBOX)
        self.assertIn('id="lightboxOpen"', LIGHTBOX)
        self.assertIn(".lightbox.lb-loading img{opacity:.35}", GALLERY_CSS)

    def test_selection_dock_collapses_outside_sel_mode(self):
        self.assertIn("body:not(.sel-mode) .sel-bar{", GALLERY_CSS)
        self.assertIn("☑ 批量管理", SEL_BAR)


class PortalBentoTests(unittest.TestCase):
    """R3：门户 Bento 化。"""

    def test_primary_cards_are_three_column(self):
        self.assertIn(".cards{grid-template-columns:repeat(3,minmax(0,1fr))}", PORTAL_CSS)

    def test_hero_has_no_duplicate_stat_chips(self):
        self.assertNotIn('id="hero-total"', PORTAL_PAGE)
        self.assertNotIn('id="hero-channels"', PORTAL_PAGE)
        self.assertIn('id="hero-last"', PORTAL_PAGE)
        self.assertIn('id="status-web"', PORTAL_PAGE)
        self.assertIn('id="status-inference"', PORTAL_PAGE)
        self.assertIn('id="status-session"', PORTAL_PAGE)
        # 状态条已上移进 Hero（在第一个 </section> 之前）
        hero = PORTAL_PAGE.split("</section>")[0]
        self.assertIn('id="status-web"', hero)

    def test_guest_banner_has_login_cta(self):
        self.assertIn('class="guest-login"', PORTAL_PAGE)
        self.assertIn("立即登录控制台", PORTAL_PAGE)

    def test_quick_links_carry_descriptions(self):
        self.assertIn("<b>我的收藏</b>", PORTAL_PAGE)
        self.assertIn("只看标星图片", PORTAL_PAGE)


class ReviewDeskTests(unittest.TestCase):
    """R4：对比台规格与 review.css 去重。"""

    def test_review_css_shared_baselines_defined_once(self):
        self.assertEqual(REVIEW_CSS.count("#message {"), 1)
        self.assertEqual(REVIEW_CSS.count("#message:empty"), 1)
        self.assertEqual(REVIEW_CSS.count(".info-note {"), 1)
        self.assertEqual(len(re.findall(r"^button:disabled \{", REVIEW_CSS, re.M)), 1)
        self.assertEqual(REVIEW_CSS.count("z-index:var(--z-toolbar)"), 1)

    def test_compare_desk_spec(self):
        self.assertIn("height:360px", REVIEW_CSS)
        self.assertIn("height:220px", REVIEW_CSS)
        self.assertIn("figure.keep figcaption", REVIEW_CSS)
        self.assertIn("aspect-ratio:4 / 3", REVIEW_CSS)

    def test_excluded_model_keeps_gpu_summary(self):
        """R1.1：排除名单模型的 CPU 会话不改写全局汇总（详见 test_model_runtime_gpu）。"""
        src = (ROOT / "app" / "model_runtime.py").read_text(encoding="utf-8")
        self.assertIn("if _key not in _GPU_EXCLUDED_MODELS:", src)
        self.assertIn("_LAST_BACKEND.update(backend=\"ort-cpu\", path=str(path))", src)


class TagBalanceTests(unittest.TestCase):
    """复审 P0：模板输出必须标签严格配对（防再次出现悬空 </div>）。"""

    class _StackParser(HTMLParser):
        VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                "link", "meta", "param", "source", "track", "wbr"}

        def __init__(self):
            super().__init__()
            self.errors = []

        def handle_starttag(self, tag, attrs):
            if tag not in self.VOID:
                self.stack.append(tag)

        def handle_startendtag(self, tag, attrs):
            pass

        def handle_endtag(self, tag):
            if tag in self.VOID:
                return
            if not self.stack:
                self.errors.append(f"多余的闭合 </{tag}>")
                return
            if self.stack[-1] != tag:
                # 宽容配对：向后找同名未闭合标签（容忍浏览器式纠错），找不到才算错
                if tag in self.stack:
                    while self.stack and self.stack[-1] != tag:
                        self.errors.append(f"</{self.stack.pop()}> 未闭合")
                    self.stack.pop()
                else:
                    self.errors.append(f"多余的闭合 </{tag}>")
                return
            self.stack.pop()

    def _assert_balanced(self, name, html):
        checker = self._StackParser()
        checker.stack = []
        checker.feed(html)
        checker.close()
        self.assertEqual([], checker.errors, f"{name} 存在错配标签")
        self.assertEqual([], [t for t in checker.stack if t not in ("html", "body")],
                         f"{name} 存在未闭合标签: {checker.stack}")

    def test_dashboard_page_tags_balance(self):
        self._assert_balanced("DashboardPage.vue", DASHBOARD_PAGE)

    def test_categories_page_tags_balance(self):
        self._assert_balanced("CategoriesPage.vue", CATEGORIES_PAGE)

    def test_gallery_and_portal_tags_balance(self):
        # Vue 组件就地渲染（无 teleport），模板标签配对错乱会直接吞掉后面的节点
        templates = list(vue_templates())
        self.assertGreaterEqual(len(templates), 8, "前端组件模板数量异常，扫描可能落空")
        for name, markup in templates:
            self._assert_balanced(name, markup)

    def test_login_pages_tags_balance(self):
        """Vue 模板扫描已覆盖 AdminLogin.vue / TgLogin.vue（见 vue_templates）。"""
        names = [name for name, _ in vue_templates()]
        for want in ("AdminLogin.vue", "TgLogin.vue"):
            self.assertIn(want, names, f"{want} 不在模板扫描清单里")


class ReviewPatchRegressionTests(unittest.TestCase):
    """复审修补（8 项）的回归护栏（Vue 版）。"""

    ADMIN_SRC = DASHBOARD_PAGE

    def test_lightbox_close_clickable_and_safe_area(self):
        self.assertIn(".lightbox-top .lightbox-close{pointer-events:auto}", GALLERY_CSS)
        self.assertNotIn("var(--safe-b, 0px)", GALLERY_CSS.split(".lightbox-top{")[1].split("}")[0])
        self.assertIn("env(safe-area-inset-top, 0px)",
                      GALLERY_CSS.split(".lightbox-top{")[1].split("}")[0])

    def test_open_lightbox_loading_order(self):
        """加载态只挂一次，且在 src 变化之前——Vue 里两者都由 open 驱动。"""
        self.assertIn(":class=\"{ 'lb-loading': loading }\"", LIGHTBOX)
        self.assertEqual(1, LIGHTBOX.count("loading.value = true"),
                         "加载态只允许挂一次（残留的第二次会把已就绪的缓存图重新盖灰）")
        self.assertIn("function onImgLoad(): void {\n  loading.value = false", LIGHTBOX)
        self.assertIn("function onImgError(): void {\n  loading.value = false", LIGHTBOX)
        self.assertIn("if (img && img.complete && img.naturalWidth > 0) loading.value = false",
                      LIGHTBOX, "缓存命中的图不会触发 load，必须在打开后补一次收尾")

    def test_positioning_anchors(self):
        self.assertIn(".album-card{position:relative;", GALLERY_CSS)
        auth_css = (FRONTEND / "styles" / "auth.css").read_text(encoding="utf-8")
        self.assertIn(".tg-auth .panel{position:relative;", auth_css)
        self.assertNotIn(".tg-auth .nav-links", auth_css, "死规则未清除")

    def test_mobile_sel_bar_fullwidth_only_in_sel_mode(self):
        self.assertIn("@media(max-width:760px){body.sel-mode .sel-bar{", GALLERY_CSS)
        self.assertNotIn("@media(max-width:760px){.sel-bar{", GALLERY_CSS)

    def test_polling_updates_metric_meters(self):
        # 批次 2：计量条改由 Vue 绑定 --pct（memoryPct / diskUsedPct computed）
        self.assertIn("memoryPct.toFixed(1)", self.ADMIN_SRC)
        self.assertIn("diskUsedPct.toFixed(1)", self.ADMIN_SRC)
        self.assertIn("memory_percent", self.ADMIN_SRC)
        self.assertIn("100 - Number(v)", self.ADMIN_SRC)

    def test_categories_switch_lives_in_row_head(self):
        self.assertIn('class="row-head-tools"', CATEGORIES_PAGE)
        tools = re.search(r'<div class="row-head-tools">[\s\S]*?</div>', CATEGORIES_PAGE)
        self.assertIsNotNone(tools, "row-head-tools 区块缺失")
        self.assertIn("switch-field", tools.group(0), "启用开关不在卡头右侧动作区")
        self.assertIn("removeRow", tools.group(0), "删除钮不在卡头右侧动作区")
        self.assertNotIn('<label class="switch-field wide">', CATEGORIES_PAGE, "正文旧开关行未移除")

    def test_ai_master_class_landed(self):
        self.assertIn("ai-review-card ai-review-master", AI_PAGE)


if __name__ == "__main__":
    unittest.main()
