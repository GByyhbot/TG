# -*- coding: utf-8 -*-
"""首屏骨架护栏（frontend.md M35）。

`ui.css` 的 `.ui-skeleton` 之前一直是「定义了但没人用」：similar/trash 在 fetch 返回前
整块空白，登录页二维码在 `showQr` 注入前高度为 0，视觉上像页面坏了。本文件钉死三处
占位真正落地，并且要求骨架节点：

1. 不参与业务选择器（骨架不能伪装成 `article.sim-item` / `.trash-item` 被统计或点选）；
2. 带 `aria-hidden="true"`（读屏不该念占位块）；
3. 在成功和失败两条路径上都被抹掉（否则永远停在「像在读」）。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"

SIMILAR_HTML = (STATIC_DIR / "similar.html").read_text(encoding="utf-8")
TRASH_HTML = (STATIC_DIR / "trash.html").read_text(encoding="utf-8")
TRASH_JS = (STATIC_DIR / "trash.js").read_text(encoding="utf-8")
SIMILAR_JS = (STATIC_DIR / "similar.js").read_text(encoding="utf-8")
# Phase 2 资产外移：登录页 JS 在 tg-login.js、样式在 auth.css
LOGIN_HTML = (
    (ROOT / "app" / "login_html.py").read_text(encoding="utf-8")
    + (STATIC_DIR / "tg-login.js").read_text(encoding="utf-8")
    + (STATIC_DIR / "auth.css").read_text(encoding="utf-8")
)
REVIEW_CSS = (STATIC_DIR / "review.css").read_text(encoding="utf-8")
UI_CSS = (STATIC_DIR / "ui.css").read_text(encoding="utf-8")


def _container(html, element_id):
    """取 `<div id="…">` 的开标签整段，用来同时检查 aria 属性与骨架子节点。"""
    m = re.search(rf'<div id="{element_id}"[^>]*>([\s\S]*?)\n      </div>', html)
    assert m, f"找不到 #{element_id} 区块"
    return m.group(0)


class SkeletonComponentIsUsedTests(unittest.TestCase):
    def test_component_is_defined_with_shimmer(self):
        self.assertIn(".ui-skeleton {", UI_CSS)
        self.assertIn("animation: ui-shimmer", UI_CSS)

    def test_no_longer_zero_consumers(self):
        for label, text in (("similar.html", SIMILAR_HTML), ("trash.html", TRASH_HTML),
                            ("login_html.py", LOGIN_HTML)):
            self.assertIn("ui-skeleton", text, f"{label} 仍未使用 .ui-skeleton 骨架")


class SimilarSkeletonTests(unittest.TestCase):
    def test_four_candidate_skeletons_before_fetch(self):
        block = _container(SIMILAR_HTML, "candidates")
        self.assertEqual(block.count('class="sim-skel"'), 4, "候选骨架数量变了")
        self.assertIn('aria-busy="true"', block.split(">")[0], "首屏没有声明 aria-busy")

    def test_trash_slot_has_one_skeleton(self):
        block = _container(SIMILAR_HTML, "trash")
        self.assertEqual(block.count('class="sim-skel"'), 1)

    def test_skeletons_are_hidden_from_assistive_tech(self):
        for block in re.findall(r'<div class="sim-skel"[^>]*>', SIMILAR_HTML):
            self.assertIn('aria-hidden="true"', block)

    def test_skeleton_is_not_a_real_card(self):
        """骨架不得混进 article.sim-item：候选计数、←/→ 与高亮都按真实卡片选择。"""
        for block in re.findall(r'<div class="sim-skel"[^>]*>', SIMILAR_HTML):
            self.assertNotIn("sim-item", block)
        self.assertIn("#candidates article.sim-item", SIMILAR_JS)

    def test_skeleton_sizes_come_from_page_css(self):
        self.assertIn(".sim-skel .sk-img { display:block; width:100%; height:360px", REVIEW_CSS)
        self.assertIn(".sim-skel .sk-img { height:220px; }", REVIEW_CSS)

    def test_load_always_drops_the_skeleton(self):
        self.assertIn("finally{dropSkeletons();", SIMILAR_JS)
        self.assertIn(".sim-skel", SIMILAR_JS.split("function dropSkeletons")[1])
        self.assertIn("removeAttribute('aria-busy')", SIMILAR_JS)


class TrashSkeletonTests(unittest.TestCase):
    def test_six_cards_replace_the_blank_grid(self):
        block = _container(TRASH_HTML, "trash-grid")
        self.assertEqual(block.count('class="trash-skel"'), 6, "回收站骨架数量变了")
        self.assertIn('aria-busy="true"', block.split(">")[0])

    def test_skeletons_are_hidden_from_assistive_tech(self):
        for block in re.findall(r'<div class="trash-skel"[^>]*>', TRASH_HTML):
            self.assertIn('aria-hidden="true"', block)

    def test_skeleton_is_not_a_real_item(self):
        """骨架类名单独一套：actionButtons/itemCard 都按 .trash-item / #trash-grid button 取。"""
        for block in re.findall(r'<div class="trash-skel"[^>]*>', TRASH_HTML):
            self.assertNotIn("trash-item", block)

    def test_grid_css_gives_the_skeleton_a_card_shape(self):
        # 靛夜 2.0 R4：回收卡改 4:3 视觉缩略区（aspect-ratio 取代固定高）
        self.assertIn(".trash-skel .sk-img { width:100%; aspect-ratio:4 / 3;", REVIEW_CSS)

    def test_load_always_drops_the_skeleton(self):
        self.assertIn("finally { dropSkeletons();", TRASH_JS)
        self.assertIn("grid.querySelectorAll('.trash-skel')", TRASH_JS)
        self.assertIn("grid.removeAttribute('aria-busy')", TRASH_JS)


class LoginQrSkeletonTests(unittest.TestCase):
    def test_box_is_exactly_200_square(self):
        # Phase 2：规则外移 auth.css 且按页面 scope（body.tg-auth）
        rule = next(l for l in LOGIN_HTML.splitlines() if l.startswith(".tg-auth .qr-skeleton{"))
        self.assertIn("width:200px;height:200px", rule)

    def test_waiting_for_the_qr_shows_the_skeleton(self):
        self.assertIn("document.getElementById('btnGetQr').disabled=true;showQrBusy();", LOGIN_HTML)
        self.assertIn("s.className='ui-skeleton qr-skeleton'", LOGIN_HTML)

    def test_failure_restores_the_hint_instead_of_a_stuck_skeleton(self):
        self.assertIn("catch(e){setMsg(e.message,'error');showQrHint('点击下方按钮获取二维码');", LOGIN_HTML)

    def test_hint_nodes_are_built_not_concatenated(self):
        """M13 口径：容器文案走 DOM 构造，不再往 innerHTML 里塞字符串。"""
        self.assertNotIn("qrImage').innerHTML", LOGIN_HTML)


if __name__ == "__main__":
    unittest.main()
