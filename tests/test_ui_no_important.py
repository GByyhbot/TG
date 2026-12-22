"""admin.css `!important` 归零护栏（frontend.md M21）。

admin.css 曾积累 27 处 `!important`，其中 14 处留在「MP v3 统一控件最终层」及其前面的历史层。
真正的问题不是写法不优雅，而是**同一选择器被定义了两次**（`.danger` padding 7px/0 12px、
`.copy-btn` height 26px/30px、`.nav-link` height 34px/32px、`.action-title` padding 15px/12px/14px、
`.rule-actions` gap 8px/9px），旧层那份靠 `!important` 或源码顺序被压住——改旧层的人看不见自己
的声明已经失效，改最终层的人又会被旧层的同名声明反噬。

本护栏钉三件事：
1. admin.css 声明里不再出现 `!important`（注释里提到这个词不算）。
2. 上述四个选择器每个属性只剩一处定义（合并回填）。
3. 「禁用态不抬起」由 `:where(button,.btn):not(:disabled):hover` 表达，而不是靠 `transform:none!important`。
   （M18 把这条和另外两段按钮基线合并成一条 `:where()` 规则，特异性归零。）
"""

import re
import sys
import unittest

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from _css import iter_rules, rules_of
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADMIN_CSS = (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding="utf-8")
ADMIN_PY = (ROOT / "app" / "admin.py").read_text(encoding="utf-8")

COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


def code():
    return COMMENT_RE.sub("", ADMIN_CSS)


def rules(selector):
    """返回该选择器的所有声明体（含媒体查询内那份，按出现顺序）。"""
    escaped = re.escape(selector)
    return re.findall(r"(?:^|[};{])\s*" + escaped + r"\s*\{([^}]*)\}", code(), re.M)


def props(body):
    out = {}
    for decl in body.split(";"):
        if ":" in decl:
            name, _, value = decl.partition(":")
            out[name.strip()] = value.strip()
    return out


class NoImportantTests(unittest.TestCase):
    def test_admin_css_declarations_have_no_important(self):
        hits = [line.strip()[:120] for line in code().splitlines() if "!important" in line]
        self.assertEqual(hits, [], "admin.css 仍有 !important：\n" + "\n".join(hits))

    def test_disabled_lift_is_expressed_by_selector(self):
        self.assertRegex(code(),
                         r":where\(button,\.btn\):not\(:disabled\):hover\s*\{\s*transform:translateY\(-1px\)")
        self.assertNotIn("transform", props(rules(":where(button,.btn):disabled")[0]))

    def test_banner_comment_is_closed(self):
        """MP v3 banner 少一个 `*/`，就会把紧随其后的小节标题一起吞掉。"""
        body = ADMIN_CSS
        self.assertEqual(len(re.findall(r"/\*", body)), len(re.findall(r"\*/", body)),
                         "admin.css 的注释开闭数量不一致")
        self.assertIn("统一控件最终层（唯一权威，覆盖历史逐轮叠加）", body)
        self.assertIn("—— 快捷操作", body)


class SingleDefinitionTests(unittest.TestCase):
    """最终值回填后，这些选择器不得再被写第二遍。"""

    def assert_single(self, selector, **expected):
        bodies = rules(selector)
        self.assertEqual(len(bodies), 1,
                         f"{selector} 被定义 {len(bodies)} 次：{bodies}")
        found = props(bodies[0])
        for name, value in expected.items():
            self.assertEqual(found.get(name), value, f"{selector} 的 {name} 变了")
        return found

    def test_danger_defined_once(self):
        found = self.assert_single(".danger", **{"min-height": "36px", "padding": "0 12px",
                                                 "color": "var(--danger)", "font-size": "var(--fs-12)"})
        self.assertTrue(found["border"].startswith("1px solid color-mix(in srgb,var(--danger)"))

    def test_copy_btn_defined_once(self):
        self.assert_single(".copy-btn", **{"height": "30px", "min-height": "30px"})

    def test_rule_actions_defined_once(self):
        found = self.assert_single(".rule-actions", **{"display": "flex", "gap": "9px",
                                                       "align-items": "center"})
        self.assertEqual(found["margin-top"], "12px")

    def test_action_title_defined_once(self):
        self.assert_single(".action-title", **{"padding": "14px 16px", "margin": "0 0 16px"})

    def test_action_title_grid_needs_no_important(self):
        base = rules(".action-title .actions")
        self.assertEqual(len(base), 2, f"期望基础 1 条 + 760 档 1 条：{base}")
        self.assertEqual(props(base[0]).get("display"), "grid")
        self.assertIn("repeat(2", props(base[1])["grid-template-columns"])

    def test_review_hint_scoped_instead_of_important(self):
        # Phase 3 §5.2：声明文本按结构化口径断言
        self.assertIn("margin:10px 0 0", rules_of(".ai-review-content .ai-review-hint", ADMIN_CSS)[0])
        # 裸 `.ai-review-hint{` 不能再出现：它打不过 `.task-output p{margin:7px 0 0}`
        self.assertFalse(re.search(r"(?:^|[};{])\s*\.ai-review-hint\s*\{", code(), re.M),
                         "提示段落又退回未限定的 .ai-review-hint 选择器")

    def test_inline_styles_that_fought_important_are_gone(self):
        self.assertNotIn('class="rule-actions" style="margin-top:14px;max-width:760px"', ADMIN_PY)
        self.assertNotIn('class="section-head task-output" style=', ADMIN_PY)
        self.assertNotIn('class="task-output ai-evaluation" style=', ADMIN_PY)


class DeadLayerTests(unittest.TestCase):
    def test_nav_link_height_not_doubled_in_small_media(self):
        """≤640 那份页签尺寸被 ≤760 那份同值覆盖，属死声明。"""
        for line in code().splitlines():
            if "@media(max-width:640px)" in line and ".nav-link" in line:
                self.fail(f"≤640 档仍在改 .nav-link：{line[:160]}")
        # Phase 3 §5.2 格式化后改结构化断言：≤760 档页签高度 32px
        hits = [(sel, d) for ctx, sel, d in iter_rules(ADMIN_CSS)
                if ctx == "@media(max-width:760px)" and sel == ".nav-link,.theme-button"
                and "height:32px" in d]
        self.assertTrue(hits, "≤760 档页签高度不再是 32px")

    def test_action_grid_media_order(self):
        """760 档那份 2 列写在 4 列之后，去掉 !important 仍然靠源码顺序取胜。"""
        bodies = [b for b in rules(".action-title .actions")]
        self.assertTrue(any("repeat(2" in b for b in bodies))


if __name__ == "__main__":
    unittest.main()
