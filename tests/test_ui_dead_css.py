"""死 CSS 清理护栏（frontend.md M19）。

这些规则的共同点是「看起来还在，其实永远不命中」——要么模板里没有对应元素，要么 JS 只做
`remove` 从不 `add`。它们不会报错，只会让下一次读码的人以为某个行为存在（`.stale` 最典型：
`admin.js` 每次刷新都 `classList.remove('stale')`，而全站没有任何地方 `add`，
`test_admin.py` 还钉死了「不得 add」——那条 `.dashboard.stale` 规则于是成了永久死码）。

同批补的 `.section-head` 通用规则也在本文件里钉住：8 个页面的标题块原本靠页内
`style="display:flex;…"` 才能把动作按钮排到右侧，现在这条布局必须留在 admin.css。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STYLES = ROOT / "frontend" / "src" / "styles"
ADMIN_CSS = (STYLES / "admin.css").read_text(encoding="utf-8")
# 批次 2：admin.js 已随控制台 Vue 化下线，旧类名由组件源码承接扫描
SRC_ALL = chr(10).join(
    p.read_text(encoding="utf-8")
    for p in sorted((ROOT / "frontend" / "src").rglob("*"))
    if p.suffix in (".vue", ".ts"))
GALLERY_CSS = (STYLES / "gallery.css").read_text(encoding="utf-8")
SIMILAR_PAGE = (ROOT / "frontend" / "src" / "pages" / "admin" / "SimilarPage.vue").read_text(encoding="utf-8")
ADMIN_PY = (ROOT / "app" / "admin.py").read_text(encoding="utf-8")

COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


def css(text):
    """护栏管的是「规则」，不是注释——删掉死规则时写的说明文字里必然带着旧类名。"""
    return COMMENT_RE.sub("", text)


class DeadCssRemovedTests(unittest.TestCase):
    def test_admin_css_drops_the_never_matched_rules(self):
        sheet = css(ADMIN_CSS)
        for needle in (".dashboard.stale", "#maintenance", ".maintain-note",
                       ".hero-actions", ".hero-inner"):
            self.assertNotIn(needle, sheet, f"admin.css 里 {needle} 已确认无元素命中，不得回归")

    def test_admin_sources_have_no_stale_class(self):
        # test_admin.py 钉死了「不得 add('stale')」，两边一起消失才算真清干净
        self.assertNotIn("classList.remove('stale')", SRC_ALL)
        self.assertNotIn("'stale'", SRC_ALL, "控制台源码不该再出现 stale 类名")

    def test_gallery_drops_unused_selectors(self):
        sheet = css(GALLERY_CSS)
        self.assertNotIn(".grid-sentinel", sheet, "图库续页用的是 .grid-footer，哨兵节点从未创建")
        self.assertNotIn(".home-link", sheet)

    def test_similar_page_drops_unused_selectors(self):
        # similar.js 的 figcaption 走 textContent，pHash 那行 <p> 从未挂 sim-score 类
        sheet = css(SIMILAR_PAGE)
        self.assertNotIn("figcaption b", sheet)
        self.assertNotIn(".sim-score", sheet)


class SectionHeadSingleSourceTests(unittest.TestCase):
    def _rule(self, selector):
        match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", ADMIN_CSS)
        self.assertIsNotNone(match, f"admin.css 缺少 {selector} 规则")
        return match.group(1)

    def test_generic_section_head_owns_the_layout(self):
        body = self._rule(".section-head")
        for decl in ("display:flex", "justify-content:space-between",
                    "align-items:flex-start", "flex-wrap:wrap"):
            self.assertIn(decl, body, f".section-head 缺 {decl}")
        self.assertIn("var(--space-4)", body, "gap 必须走间距令牌，不写死 12px")

    def test_task_output_head_stays_block(self):
        """AI 任务面板是「标题块 + 表单」纵向排布，显式保持块级，不靠 !important 兜底。"""
        self.assertIn("display:block", self._rule(".section-head.task-output"))

    def test_junk_head_keeps_centered_actions(self):
        self.assertIn("align-items:center", self._rule(".junk-page .section-head"))

    def test_inline_layout_style_is_gone(self):
        self.assertNotIn('style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"', ADMIN_PY)


if __name__ == "__main__":
    unittest.main()
