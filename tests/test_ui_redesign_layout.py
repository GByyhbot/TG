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

from app.gallery_html import GALLERY_HTML  # noqa: E402
from app.index_html import INDEX_HTML  # noqa: E402

GALLERY_CSS = (STATIC / "gallery.css").read_text(encoding="utf-8")
GALLERY_JS = (STATIC / "gallery.js").read_text(encoding="utf-8")
REVIEW_CSS = (STATIC / "review.css").read_text(encoding="utf-8")
PORTAL_CSS = (STATIC / "portal.css").read_text(encoding="utf-8")
SIMILAR_HTML = (STATIC / "similar.html").read_text(encoding="utf-8")
TRASH_HTML = (STATIC / "trash.html").read_text(encoding="utf-8")


def admin_shell(active="/admin/stats"):
    from app.admin import render_shell
    return render_shell(title="t", heading="h", subtitle="s", active=active, body="", csrf_token="c")


def static_page(name, active):
    from app.ui_nav import inject_admin_subnav, inject_static_nav
    return inject_admin_subnav(
        inject_static_nav((STATIC / name).read_text(encoding="utf-8"), active), active, "csrf")


class AdminSidebarLayoutTests(unittest.TestCase):
    """R1：双栏应用壳是管理台唯一外壳，分组侧边栏只有一个定义来源。"""

    def test_shell_uses_admin_layout_with_sidebar(self):
        page = admin_shell()
        self.assertIn('<div class="ui-admin-layout">', page)
        self.assertIn('<nav class="ui-sidebar" aria-label="控制台导航">', page)
        self.assertNotIn('class="ui-subtabs"', page, "旧横栏不得回归")
        # 当前页精确标记一次（侧栏），顶栏主导航另有一次
        self.assertIn('class="nav-link active" href="/admin/stats" aria-current="page"', page)

    def test_static_pages_use_layout_and_placeholder(self):
        from app.ui_nav import ADMIN_SIDEBAR_PLACEHOLDER
        for name, active in (("similar.html", "/admin/similar"), ("trash.html", "/admin/trash")):
            raw = (STATIC / name).read_text(encoding="utf-8")
            self.assertIn('<div class="ui-admin-layout">', raw, name)
            self.assertEqual(raw.count(ADMIN_SIDEBAR_PLACEHOLDER), 1, name)
            self.assertNotIn("ui-subtabs", raw, name)
            self.assertNotIn("ui-sidebar-group", raw, f"{name} 不得手写侧栏分组")
            page = static_page(name, active)
            self.assertIn('<nav class="ui-sidebar"', page)
            self.assertEqual(page.count('aria-current="page"'), 1, f"{name} 当前页语义只能归顶栏")

    def test_sidebar_groups_defined_once_and_complete(self):
        from app.ui_nav import ADMIN_NAV_GROUPS
        text = (ROOT / "app" / "ui_nav.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("ADMIN_NAV_GROUPS = ("), 1)
        pages = [href for _, items in ADMIN_NAV_GROUPS for href, _ in items]
        self.assertEqual(sorted(set(pages)), sorted(pages))
        self.assertEqual(len(pages), 10)
        for admin_page in ("/admin", "/admin/stats", "/admin/categories", "/admin/tag-rules",
                           "/admin/ai-classify", "/admin/junk", "/admin/similar", "/admin/trash",
                           "/admin/api", "/admin/export"):
            self.assertIn(admin_page, pages)


class GalleryImmersiveTests(unittest.TestCase):
    """R2：去框瀑布流与灯箱手势。"""

    def test_gallery_frame_is_frameless(self):
        rule = GALLERY_CSS.split(".gallery-frame{", 1)[1].split("}", 1)[0]
        self.assertIn("border:0", rule)
        self.assertIn("background:transparent", rule)
        self.assertNotIn("max-height", rule)
        self.assertNotIn("overflow-y", rule)

    def test_lightbox_has_touch_swipe_and_meta_bar(self):
        self.assertIn("lb.addEventListener('touchstart'", GALLERY_JS)
        self.assertIn("lb.addEventListener('touchend'", GALLERY_JS)
        self.assertIn("Math.abs(dx)>50&&Math.abs(dx)>Math.abs(dy)*1.5", GALLERY_JS)
        self.assertIn('id="lightboxMeta"', GALLERY_HTML)
        self.assertIn('id="lightboxOpen"', GALLERY_HTML)
        self.assertIn(".lightbox.lb-loading img{opacity:.35}", GALLERY_CSS)

    def test_selection_dock_collapses_outside_sel_mode(self):
        self.assertIn("body:not(.sel-mode) .sel-bar{", GALLERY_CSS)
        self.assertIn("☑ 批量管理", GALLERY_HTML)


class PortalBentoTests(unittest.TestCase):
    """R3：门户 Bento 化。"""

    def test_primary_cards_are_three_column(self):
        self.assertIn(".cards{grid-template-columns:repeat(3,minmax(0,1fr))}", PORTAL_CSS)

    def test_hero_has_no_duplicate_stat_chips(self):
        self.assertNotIn('id="hero-total"', INDEX_HTML)
        self.assertNotIn('id="hero-channels"', INDEX_HTML)
        self.assertIn('id="hero-last"', INDEX_HTML)
        self.assertIn('id="status-web"', INDEX_HTML)
        self.assertIn('id="status-inference"', INDEX_HTML)
        self.assertIn('id="status-session"', INDEX_HTML)
        # 状态条已上移进 Hero（在 </section> 之前）
        hero = INDEX_HTML.split("</section>")[0]
        self.assertIn('id="status-web"', hero)

    def test_guest_banner_has_login_cta(self):
        self.assertIn('class="guest-login"', INDEX_HTML)
        self.assertIn("立即登录控制台", INDEX_HTML)

    def test_quick_links_carry_descriptions(self):
        self.assertIn("<b>我的收藏</b>", INDEX_HTML)
        self.assertIn("只看标星图片", INDEX_HTML)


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
        from app.admin import render_page
        page = render_page("token", status={"healthy": True, "inference_backend": "ov-gpu",
                                            "inference_gpu_available": True})
        self._assert_balanced("dashboard", page)

    def test_categories_page_tags_balance(self):
        from app.admin import render_categories_page
        page = render_categories_page(channels=[], csrf_token="token", status={}, error="")
        self._assert_balanced("categories", page)

    def test_gallery_and_portal_tags_balance(self):
        self._assert_balanced("gallery", GALLERY_HTML)
        self._assert_balanced("index", INDEX_HTML)

    def test_login_pages_tags_balance(self):
        from app.admin_web import LOGIN_HTML as ADMIN_LOGIN
        from app.login_html import LOGIN_HTML as TG_LOGIN
        self._assert_balanced("admin-login", ADMIN_LOGIN)
        self._assert_balanced("tg-login", TG_LOGIN)


class ReviewPatchRegressionTests(unittest.TestCase):
    """复审修补（8 项）的回归护栏。"""

    GALLERY_JS = (STATIC / "gallery.js").read_text(encoding="utf-8")
    ADMIN_JS = (STATIC / "admin.js").read_text(encoding="utf-8")

    def test_lightbox_close_clickable_and_safe_area(self):
        self.assertIn(".lightbox-top .lightbox-close{pointer-events:auto}", GALLERY_CSS)
        self.assertNotIn("var(--safe-b, 0px)", GALLERY_CSS.split(".lightbox-top{")[1].split("}")[0])
        self.assertIn("env(safe-area-inset-top, 0px)",
                      GALLERY_CSS.split(".lightbox-top{")[1].split("}")[0])

    def test_open_lightbox_loading_order(self):
        open_body = GALLERY_JS.split("function openLightbox(idx){")[1].split("function closeLightbox")[0]
        add_at = open_body.index("lb.classList.add('lb-loading');")
        src_at = open_body.index("lbImg.src=mediaUrl(item.url)")
        self.assertLess(add_at, src_at, "必须先挂加载态再赋 src")
        self.assertIn("if(lbImg.complete&&lbImg.naturalWidth>0)lb.classList.remove('lb-loading');", open_body)
        # 复审补丁勘误：加载态只允许挂一次（残留的第二次会把已就绪的缓存图重新盖灰）
        self.assertEqual(1, open_body.count("lb.classList.add('lb-loading');"))
        self.assertIn("lbImg.onerror=function(){lb.classList.remove('lb-loading');", GALLERY_JS)

    def test_positioning_anchors(self):
        self.assertIn(".album-card{position:relative;", GALLERY_CSS)
        auth_css = (STATIC / "auth.css").read_text(encoding="utf-8")
        self.assertIn(".tg-auth .panel{position:relative;", auth_css)
        self.assertNotIn(".tg-auth .nav-links", auth_css, "死规则未清除")

    def test_mobile_sel_bar_fullwidth_only_in_sel_mode(self):
        self.assertIn("@media(max-width:760px){body.sel-mode .sel-bar{", GALLERY_CSS)
        self.assertNotIn("@media(max-width:760px){.sel-bar{", GALLERY_CSS)

    def test_polling_updates_metric_meters(self):
        self.assertIn("memoryBar.style.setProperty('--pct'", self.ADMIN_JS)
        self.assertIn("diskBar.style.setProperty('--pct'", self.ADMIN_JS)
        self.assertIn("clampPct(memoryPercent ?? 0)", self.ADMIN_JS)
        self.assertIn("100 - diskPercent", self.ADMIN_JS)

    def test_categories_switch_lives_in_row_head(self):
        from app.admin import render_categories_page
        page = render_categories_page(channels=[], csrf_token="token", status={}, error="")
        self.assertIn('class="row-head-tools"', page)
        tools = re.search(r'<div class="row-head-tools">[\s\S]*?</div>', page)
        self.assertIsNotNone(tools, "row-head-tools 区块缺失")
        self.assertIn("switch-field", tools.group(0), "启用开关不在卡头右侧动作区")
        self.assertIn("remove-row", tools.group(0), "删除钮不在卡头右侧动作区")
        src = (ROOT / "app" / "views" / "categories.py").read_text(encoding="utf-8")
        self.assertNotIn('<label class="switch-field wide">', src, "正文旧开关行未移除")

    def test_ai_master_class_landed(self):
        src = (ROOT / "app" / "views" / "ai.py").read_text(encoding="utf-8")
        self.assertIn("ai-review-card ai-review-master", src)


if __name__ == "__main__":
    unittest.main()
