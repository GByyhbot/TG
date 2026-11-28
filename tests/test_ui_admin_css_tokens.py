"""admin.css 颜色令牌化护栏（frontend.md M23）。

32be65b 的「五页颜色清零」只覆盖了五个页面模板，admin.css 这 56KB 里仍留着 4 个 hex +
23 个 rgba——包括整段不走令牌的 junk 灯箱（`rgba(5,7,12,.92)`/`rgba(255,255,255,.25)`/`#fff`）。
后果不是「不好看」，而是**令牌改了它们不跟**：`--accent` 一改，body 光晕、进度条斜纹、
选择器遮罩仍是旧配色；`var(--text,#e7edf9)` 这种回退值更糟——令牌一旦缺失，浅色主题会
直接拿到深色配色，而且没有任何报错。

本护栏把「声明值里不许出现字面色」钉成规则，同时钉住几处容易被人「改回字面量」的映射。
"""

import re
import sys
import unittest

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from _css import iter_rules, rules_of
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADMIN_CSS = (ROOT / "app" / "static" / "admin.css").read_text(encoding="utf-8")

COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)

# 只查「声明值」里的字面色，避免把 `#main-content`、`.sr-only` 这类选择器当成颜色。
PATTERNS = {
    "rgb()/rgba()": re.compile(r":[^;{}]*\brgba?\(\s*[\d.]"),
    "hex 颜色": re.compile(r":[^;{}]*#[0-9a-fA-F]{3,8}\b"),
    "white/black 关键字": re.compile(r":[^;{}]*\b(?:white|black)\b(?![-\w])"),
}
FALLBACK_RE = re.compile(r"var\(\s*(--[a-zA-Z0-9-]+)\s*,\s*((?:[^()]|\([^()]*\))*)\)")
# M20：`--pct` / `--barh` / `--tint` 不是令牌，是 markup 用 `style="--pct:37%"` 投进 CSS 的
# 数据。元素没带数据时必须有兜底（否则整条 var() 失效，进度条会占满整条轨道），
# 所以这三个名字豁免「禁止回退值」——但豁免只针对非令牌，回退里同样不许出现字面色。
DATA_VARS = {"--pct", "--barh", "--tint"}
NON_COLOR_FALLBACK = re.compile(r"^[\d.]+(?:%|px|em|rem|s|ms)?$|^var\(--[a-z0-9-]+\)$")


def declarations():
    """把 CSS 拆成 `声明;` 列表（注释与 f-string 双花括号先还原）。"""
    css = COMMENT_RE.sub("", ADMIN_CSS)
    out = []
    for chunk in re.split(r"[{}]", css):
        for part in chunk.split(";"):
            text = part.strip()
            if ":" in text and not text.startswith("@"):
                out.append(text)
    return out


class NoColorLiteralsTests(unittest.TestCase):
    def test_admin_css_has_no_literal_colors(self):
        offenders = []
        for decl in declarations():
            for label, pattern in PATTERNS.items():
                if pattern.search(decl):
                    offenders.append(f"[{label}] {decl[:110]}")
        self.assertEqual(offenders, [], "admin.css 仍有色值未走令牌：\n" + "\n".join(offenders))

    def test_no_token_fallback_values(self):
        hits, sloppy_data = [], []
        for match in FALLBACK_RE.finditer(COMMENT_RE.sub("", ADMIN_CSS)):
            name, fallback = match.group(1), match.group(2).strip()
            if name in DATA_VARS:
                if not NON_COLOR_FALLBACK.match(fallback):
                    sloppy_data.append(match.group(0))
                continue
            hits.append(match.group(0))
        self.assertEqual(hits, [], f"var(--x, 回退值) 会掩盖令牌缺失：{hits}")
        self.assertEqual(sloppy_data, [], f"数据变量的兜底也只能是尺寸或令牌：{sloppy_data}")

    def test_data_var_exemption_does_not_open_a_hole(self):
        for bad in ("#fff", "var(--text,#e7edf9)", "rgba(0,0,0,.4)"):
            self.assertFalse(NON_COLOR_FALLBACK.match(bad), f"{bad} 不该被当成合法兜底")
        for good in ("0%", "2px", "var(--primary)"):
            self.assertTrue(NON_COLOR_FALLBACK.match(good), f"{good} 应是合法兜底")
        self.assertNotIn("--accent", DATA_VARS, "令牌一律不在豁免名单里")


class MappingTests(unittest.TestCase):
    """逐条钉住 M23 的映射结果，防止「顺手改回 rgba」。"""

    def test_body_glow_follows_brand_tokens(self):
        self.assertIn("color-mix(in srgb,var(--accent) 14%,transparent)", ADMIN_CSS)
        self.assertIn("color-mix(in srgb,var(--chart-2) 9%,transparent)", ADMIN_CSS)
        self.assertIn("color-mix(in srgb,var(--chart-6) 10%,transparent)", ADMIN_CSS)
        # 浅色档必须更淡（14→7、9→5、10→5），但同样只引用令牌
        light = re.search(r'\[data-theme="light"\] body \{[^}]*\}', ADMIN_CSS).group(0)
        for token in ("var(--accent) 7%", "var(--chart-2) 5%", "var(--chart-6) 5%"):
            self.assertIn(token, light)

    def test_switch_knob_uses_text_main(self):
        self.assertIn(".switch i::after {", ADMIN_CSS)
        self.assertTrue(any("background:var(--text-main)" in d and "box-shadow:var(--shadow-1)" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS) if sel == ".switch i::after"),
                        ".switch i::after 的底色/投影声明缺失")

    def test_shadows_use_the_three_step_scale(self):
        for selector in (".export-card:hover", ".junk-card", ".rule-row", ".picker-panel",
                         ".junk-lightbox img"):
            rule = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", ADMIN_CSS)
            self.assertIsNotNone(rule, f"找不到 {selector}")
            self.assertIn("var(--shadow-", rule.group(1), f"{selector} 的阴影必须走三级阴影令牌")

    def test_junk_lightbox_is_themed(self):
        """灯箱以前是「深色字面量孤岛」，浅色主题下白图标压浅底根本看不见。"""
        # Phase 3 §5.2：多行格式化后改结构化断言（口径不变）
        self.assertTrue(rules_of(".junk-lightbox", ADMIN_CSS), ".junk-lightbox 规则缺失")
        self.assertTrue(any("background:color-mix(in srgb,var(--bg-base) 92%,transparent)" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS) if sel == ".junk-lightbox"))
        self.assertTrue(any("border:1px solid var(--border-strong)" in d
                            and "background:var(--bg-raised)" in d and "color:var(--text-main)" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS)
                            if sel.startswith(".junk-lightbox") and "border-strong" in chr(59).join(d)))
        self.assertTrue(any("color:var(--text-sub)" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS) if sel == ".junk-lightbox .jl-cap"))

    def test_detection_review_button_has_no_dark_fallback(self):
        self.assertEqual(
            [["color:var(--text)", "background:var(--primary-soft)"]],
            rules_of(".detection-actions .detection-review", ADMIN_CSS))


if __name__ == "__main__":
    unittest.main()
