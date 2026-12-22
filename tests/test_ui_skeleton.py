# -*- coding: utf-8 -*-
"""首屏骨架护栏（frontend.md M35，Vue 版）。

`ui.css` 的 `.ui-skeleton` 之前一直是「定义了但没人用」：similar/trash 在 fetch 返回前
整块空白，登录页二维码在注入前高度为 0，视觉上像页面坏了。本文件钉死三处占位真正落地
（批次 2 起都在 Vue 组件里），并且要求骨架节点：

1. 不参与业务选择器（骨架不能伪装成 `article.sim-item` / `.trash-item` 被统计或点选）；
2. 带 `aria-hidden="true"`（读屏不该念占位块）；
3. 在成功和失败两条路径上都被收起（否则永远停在「像在读」）。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"

SIMILAR_PAGE = (SRC / "pages" / "admin" / "SimilarPage.vue").read_text(encoding="utf-8")
TRASH_PAGE = (SRC / "pages" / "admin" / "TrashPage.vue").read_text(encoding="utf-8")
TG_LOGIN = (SRC / "pages" / "TgLogin.vue").read_text(encoding="utf-8")
AUTH_CSS = (SRC / "styles" / "auth.css").read_text(encoding="utf-8")
REVIEW_CSS = (SRC / "styles" / "review.css").read_text(encoding="utf-8")
UI_CSS = (SRC / "styles" / "ui.css").read_text(encoding="utf-8")


class SkeletonComponentIsUsedTests(unittest.TestCase):
    def test_component_is_defined_with_shimmer(self):
        self.assertIn(".ui-skeleton {", UI_CSS)
        self.assertIn("animation: ui-shimmer", UI_CSS)

    def test_no_longer_zero_consumers(self):
        for label, text in (("SimilarPage.vue", SIMILAR_PAGE), ("TrashPage.vue", TRASH_PAGE),
                            ("TgLogin.vue", TG_LOGIN)):
            self.assertIn("ui-skeleton", text, f"{label} 仍未使用 .ui-skeleton 骨架")


class SimilarSkeletonTests(unittest.TestCase):
    def test_four_candidate_skeletons_before_fetch(self):
        self.assertIn('v-for="i in 4"', SIMILAR_PAGE)
        self.assertIn('class="sim-skel"', SIMILAR_PAGE)
        self.assertIn(':aria-busy="loading ? \'true\' : \'false\'"', SIMILAR_PAGE)

    def test_trash_slot_has_one_skeleton(self):
        self.assertIn('v-if="loading && !trash.length && !candidates.length"', SIMILAR_PAGE)

    def test_skeletons_are_hidden_from_assistive_tech(self):
        tag = re.search(r'<div[^>]*class="sim-skel"[^>]*>', SIMILAR_PAGE).group(0)
        self.assertIn('aria-hidden="true"', tag)

    def test_skeleton_is_not_a_real_card(self):
        """骨架不得混进 article.sim-item：候选计数、←/→ 与高亮都按真实卡片选择。"""
        self.assertNotIn('class="sim-skel sim-item"', SIMILAR_PAGE)
        self.assertNotIn("sim-item sim-skel", SIMILAR_PAGE)
        self.assertIn('class="sim-item sim-enter"', SIMILAR_PAGE)

    def test_skeleton_sizes_come_from_page_css(self):
        self.assertIn(".sim-skel .sk-img { display:block; width:100%; height:360px", REVIEW_CSS)
        self.assertIn(".sim-skel .sk-img { height:220px; }", REVIEW_CSS)

    def test_load_always_drops_the_skeleton(self):
        # 骨架由 loading 状态驱动：finally 里 loading=false 收起，成功/失败都走
        self.assertIn("loading.value = false", SIMILAR_PAGE)
        self.assertIn("finally {", SIMILAR_PAGE)


class TrashSkeletonTests(unittest.TestCase):
    def test_six_cards_replace_the_blank_grid(self):
        self.assertIn('v-for="i in 6"', TRASH_PAGE)
        self.assertIn('class="trash-skel"', TRASH_PAGE)
        self.assertIn(':aria-busy="loading ? \'true\' : \'false\'"', TRASH_PAGE)

    def test_skeletons_are_hidden_from_assistive_tech(self):
        tag = re.search(r'<div[^>]*class="trash-skel"[^>]*>', TRASH_PAGE).group(0)
        self.assertIn('aria-hidden="true"', tag)

    def test_skeleton_is_not_a_real_item(self):
        self.assertNotIn('class="trash-skel trash-item"', TRASH_PAGE)

    def test_grid_css_gives_the_skeleton_a_card_shape(self):
        # 靛夜 2.0 R4：回收卡改 4:3 视觉缩略区（aspect-ratio 取代固定高）
        self.assertIn(".trash-skel .sk-img { width:100%; aspect-ratio:4 / 3;", REVIEW_CSS)

    def test_load_always_drops_the_skeleton(self):
        self.assertIn("loading.value = false", TRASH_PAGE)
        self.assertIn("finally {", TRASH_PAGE)


class LoginQrSkeletonTests(unittest.TestCase):
    def test_box_is_exactly_200_square(self):
        rule = next(l for l in AUTH_CSS.splitlines() if l.startswith(".tg-auth .qr-skeleton{"))
        self.assertIn("width:200px;height:200px", rule)

    def test_waiting_for_the_qr_shows_the_skeleton(self):
        self.assertIn('class="ui-skeleton qr-skeleton"', TG_LOGIN)
        self.assertIn("qrBusy.value = true", TG_LOGIN)

    def test_failure_restores_the_hint_instead_of_a_stuck_skeleton(self):
        self.assertIn("qrBusy.value = false", TG_LOGIN)
        self.assertIn("点击下方按钮获取二维码", TG_LOGIN)

    def test_hint_nodes_are_built_not_concatenated(self):
        """M13 口径：容器文案走 Vue 模板文本插值，不往 innerHTML 里塞字符串。"""
        self.assertNotIn("innerHTML", TG_LOGIN)


if __name__ == "__main__":
    unittest.main()
