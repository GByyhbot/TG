# -*- coding: utf-8 -*-
"""批次 3 · M16 瀑布流每帧一次重排的源码护栏。

`tests/gallery_masonry.cjs` 已经把布局函数跑起来数「读了多少次、写了多少次」；
这里补的是它够不着的两件事：
- 布局数学不能再和 `MASONRY_GAP=12` 硬耦合——列间距来自 CSS，桌面 `--space-3`、
  移动端 `--space-2`，写死 12 会让移动端每行少算 4px，卡片按 span 排下去就错位；
- 「同步排 + 200ms 兜底」必须只属于 `urgent` 分支：批量 onload 时每张图都同步排一遍
  全量卡片，正是这条缺陷的成本来源。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GALLERY_JS = (ROOT / "app" / "static" / "gallery.js").read_text(encoding="utf-8")
GALLERY_CSS = (ROOT / "app" / "static" / "gallery.css").read_text(encoding="utf-8")


def _block(name):
    """取 `function name(...){...}` 的函数体，按花括号配对截取。"""
    head = GALLERY_JS.index("function " + name + "(")
    open_at = GALLERY_JS.index("{", head)
    depth, i = 1, open_at + 1
    while i < len(GALLERY_JS) and depth:
        if GALLERY_JS[i] == "{":
            depth += 1
        elif GALLERY_JS[i] == "}":
            depth -= 1
        i += 1
    return GALLERY_JS[open_at:i]


class MasonryGapSourceTests(unittest.TestCase):
    def test_gap_comes_from_computed_style(self):
        body = _block("layoutMasonry")
        self.assertIn("cs.columnGap", body)
        self.assertIn("getComputedStyle(grid)", body)
        self.assertNotIn("MASONRY_GAP=", GALLERY_JS.replace("MASONRY_GAP_FALLBACK", ""))

    def test_fallback_constant_exists_and_is_documented(self):
        self.assertIn("var MASONRY_GAP_FALLBACK=12", GALLERY_JS)
        self.assertIn("if(!(gap>=0))gap=MASONRY_GAP_FALLBACK", _block("layoutMasonry"))

    def test_css_still_owns_the_gap(self):
        self.assertIn("grid-auto-rows:1px", GALLERY_CSS)
        self.assertIn(".image-grid{display:grid", GALLERY_CSS)
        desktop = re.search(r"\.image-grid\{[^}]*\}", GALLERY_CSS).group(0)
        self.assertIn("column-gap:var(--space-3)", desktop)
        self.assertIn(".image-grid{grid-template-columns:repeat(2,minmax(0,1fr));column-gap:var(--space-2)}", GALLERY_CSS)


class MasonryLayoutCostTests(unittest.TestCase):
    def test_metrics_read_once_per_pass(self):
        body = _block("layoutMasonry")
        self.assertEqual(
            body.count("getComputedStyle(grid)"),
            1,
            "容器尺寸每趟只能读一次；读第二次就把布局变成读写交替",
        )
        self.assertEqual(body.count("grid.clientWidth"), 1)

    def test_unchanged_span_is_not_rewritten(self):
        self.assertIn("if(c.style.gridRowEnd!==span)c.style.gridRowEnd=span", _block("layoutMasonry"))

    def test_span_is_integer_row_count(self):
        self.assertRegex(_block("layoutMasonry"), r"Math\.max\(2,Math\.ceil\(colW/ratio\+gap\)\)")

    def test_sync_layout_and_fallback_are_urgent_only(self):
        body = _block("queueMasonryLayout")
        guard = body.index("if(masonryRaf)return;")
        sync_zone, tail = body[:guard], body[guard:]
        self.assertIn("if(urgent){", sync_zone)
        self.assertIn("layoutMasonry()", sync_zone)
        self.assertIn("masonryTimer=setTimeout(", sync_zone)
        self.assertNotIn("if(urgent){", tail)
        # rAF 之后只剩回调里那一次布局，没有额外的同步补排
        self.assertEqual(tail.count("layoutMasonry()"), 1)
        self.assertIn("masonryRaf=0;try{layoutMasonry();}", tail)

    def test_one_raf_per_frame(self):
        body = _block("queueMasonryLayout")
        self.assertIn("if(masonryRaf)return;", body)
        self.assertEqual(body.count("requestAnimationFrame("), 1)

    def test_pending_fallback_is_not_duplicated(self):
        self.assertIn("if(!masonryTimer)masonryTimer=setTimeout(", _block("queueMasonryLayout"))


class MasonryCallSiteTests(unittest.TestCase):
    def test_batch_append_is_urgent(self):
        # 追加一批卡片后必须在本帧内排版，否则新卡片按 1px 行高闪一下
        self.assertIn("});queueMasonryLayout(true);}", GALLERY_JS)

    def test_per_image_calls_stay_coalesced(self):
        self.assertIn("img.onerror=function(){if(img._mediaToken!==mediaToken)return;recoverImage(card,img,item);};", GALLERY_JS)
        self.assertIn("img.onload=function(){imageLoaded(card,img,item);};", GALLERY_JS)
        resize = re.search(r"window\.addEventListener\('resize',[^\n]*", GALLERY_JS).group(0)
        self.assertNotIn("queueMasonryLayout(true)", resize)
        self.assertNotIn("window.addEventListener('resize',queueMasonryLayout)", GALLERY_JS)
        correct = _block("correctRatio")
        self.assertIn("queueMasonryLayout();", correct)
        self.assertNotIn("queueMasonryLayout(true)", correct)


if __name__ == "__main__":
    unittest.main()
