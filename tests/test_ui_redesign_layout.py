# -*- coding: utf-8 -*-
"""靛夜 2.0 UI 布局重构的结构护栏（R1-R4，REFACTOR_AND_GPU_PLAN 同代指令）。

每条断言钉住本轮重构的核心结构契约：
  R1 管理台分组侧边栏（单一来源 + 双栏壳 + 静态页占位注入）
  R2 图库沉浸式（去框瀑布流 + 灯箱手势）
  R3 门户 Bento + 概览三层 KPI
  R4 review.css 去重 + 排除模型的汇总显示
"""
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


if __name__ == "__main__":
    unittest.main()
