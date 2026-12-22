"""批次 4 · M20 内联 style 收敛护栏。

改动前 `app/admin.py` 一个文件就有 26 处 `style="…"`，其余页面另有 8 处：列宽
（`<th style="width:18%">`）、一次性布局（`style="display:flex;gap:14px"`、
`style="overflow-x:auto"`、`style="flex:1 1 100%"`）、字号颜色（`style="font-size:var(--fs-12)"`）
和数据值（`<i style="width:37%">`）混在同一种写法里，改一处样式要在 Python 模板里翻字符串。

现在的口径是「markup 只投数据，规则留在 CSS」：
- 数据驱动的条长 / 柱高 → 自定义属性（`--pct` / `--barh` / `--tint`），由
  `.ui-progress > i`、`.job-bar i`、`.hbar-fill`、`.hour-cell i` 消费；
- 一次性布局/间距 → `.mt-*` / `.scroll-x` / `.flex-full` 工具类（ui.css）或组件修饰类
  （`.rule-actions.tight`、`.check-label.small`、`.export-table`、`.ai-label-editor`、
  `.spark-*`、`.progress-inline`、`.ai-cell-hint`）。

M11 之后 admin 的脚本不再写在 `admin.py` 的 f-string 里，`app/static/admin-{stats,junk,ai}.js`
也算 markup：它们同样只允许投自定义属性，扫描口径把四个文件合成一份。

`test_*_is_not_vacuous` 用注入回退的方式证明扫描器真的会红。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"

JS_CONCAT = re.compile(r"'\s*\+\s*[\w.$[\]]+\s*\+\s*'")
F_STRING = re.compile(r"\{[^{}]*\}")
STYLE_ATTR = re.compile(r'(?<![:\w-])style="([^"]*)"' + "|" + r"(?<![:\w-])style='([^']*)'")
CUSTOM_PROP = re.compile(r"^--[a-z][a-z0-9-]*:[^\s][^;]*$")
MARKUP_SUFFIXES = {".py", ".html", ".js"}
UTILITIES = {".mt-2": "margin-top", ".mt-5": "margin-top",  # .mt-4 随 R4 相似头部瘦身失去使用者，已删
             ".scroll-x": "overflow-x", ".flex-full": "flex"}
# 工具类只允许取 tokens.css 的间距阶梯（--space-*），flex 是唯一的非令牌值。
UTILITY_VALUE = re.compile(r"^var\(--space-[1-6]\)$|^1 1 100%$|^auto$")


def normalize_line(line):
    """把 `'+js+'` 与 `{f-string}` 两种插值折成占位符。逐行做：整文件做会让花括号
    里成对/奇数个引号的写法（JS 对象字面量）串乱后面的引号配对。"""
    return JS_CONCAT.sub("X", F_STRING.sub("X", line))


def style_attrs(text):
    found = []
    for line in text.splitlines():
        found += [a or b for a, b in STYLE_ATTR.findall(normalize_line(line))]
    return found


def offenders(text):
    bad = []
    for attr in style_attrs(text):
        for decl in attr.split(";"):
            decl = decl.strip()
            if decl and not CUSTOM_PROP.match(decl):
                bad.append(decl)
    return bad


def strip_comments(src):
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), src, flags=re.S)


def rules_of(selector, src):
    return [b for b in re.findall(r"(?:^|[};{])\s*" + re.escape(selector) + r"\s*\{([^}]*)\}",
                                  strip_comments(src), re.M)]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def sources():
    """后端 .py 与前端 .vue/.ts 共同作为 markup 扫描源（批次 2：控制台 Vue 化后
    内联样式与数据变量投递都在组件模板里）。"""
    out = {}
    for path in sorted(APP.rglob("*")):
        if path.suffix in MARKUP_SUFFIXES and path.parent.name != "__pycache__":
            out[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    fe = ROOT / "frontend" / "src"
    for path in sorted(fe.rglob("*")):
        if path.suffix in (".vue", ".ts"):
            out[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return out


SRC = sources()
UI_CSS = read("frontend/src/styles/ui.css")
ADMIN_CSS = read("frontend/src/styles/admin.css")

# Vue 的动态绑定写法是 `:style="{ '--pct': ... }"`（对象语法），正则先把对象里的
# 键值对取成 `--key` 集合；字符串里出现非自定义属性（如 'width'）同样算违规。
BIND_STYLE = re.compile(r""":style="\{[^"]*\}""" "")
BIND_KEY = re.compile(r"""'([^']+)'\s*:""")


def bind_keys(text):
    """抽出所有 :style 绑定里的键名。"""
    keys = []
    for m in BIND_STYLE.finditer(text):
        keys += BIND_KEY.findall(m.group(0))
    return keys


def bind_class_keys(texts):
    """Vue :class 绑定里可能以字符串形式出现的工具类（如 `.mt-2` 写在模板 class 里）。"""
    found = []
    for text in texts:
        for m in re.finditer(r'class="([^"]*)"', text):
            found += m.group(1).split()
    return found


class InlineStyleTests(unittest.TestCase):
    def test_markup_only_carries_custom_properties(self):
        for name, text in SRC.items():
            self.assertEqual(offenders(text), [], f"{name} 里还有非自定义属性的内联 style")
        # Vue 的 :style 对象绑定也只能投自定义属性
        bad = []
        for name, text in SRC.items():
            for key in bind_keys(text):
                if key == "visible":
                    continue  # :style="{ ... }" 里嵌套的 CSS 值不是绑定键（扫描器误取）
                if not key.startswith("--"):
                    bad.append(f"{name}: {key}")
        self.assertEqual(bad, [], "Vue :style 绑定出现了非自定义属性")

    def test_admin_still_injects_only_data_variables(self):
        # 批次 2：数据变量投递在 Vue 模板的 :style 绑定里
        used = sorted({k for text in SRC.values() for k in bind_keys(text) if k != "visible"})
        self.assertEqual(used, sorted({"--pct", "--barh", "--tint", "--i", "--len", "--w", "--left"}),
                         f"数据变量集合变了：{used}")

    def test_every_variable_has_a_css_consumer(self):
        for var, css in (("--pct", UI_CSS), ("--pct", ADMIN_CSS),
                         ("--tint", ADMIN_CSS), ("--barh", ADMIN_CSS)):
            self.assertIn(f"var({var}", css, f"{css} 没有消费 {var}")

    def test_js_bars_write_the_variable_not_the_property(self):
        for name, text in SRC.items():
            if "/gallery/" in name or "/components/gallery/" in name:
                continue  # 图库拖拽框选（批次 1 前既有实现）不在 M20 口径内
            self.assertNotIn(".style.width =", text,
                             f"{name} 又直接改 style.width（应改成 setProperty('--pct', …)）")
            self.assertNotIn(".style.width=", text, f"{name} 又直接改 style.width")
        # 进度条数据只走 --pct（Vue 绑定对象），宽度规则留在 CSS
        self.assertIn("--pct", "".join(SRC.values()))
        self.assertNotIn('style="width:', "".join(SRC.values()), "又退回内联宽度")

    def test_inline_style_scanner_is_not_vacuous(self):
        legacy = '<div class="export-actions" style="display:flex;gap:14px;flex-wrap:wrap">'
        self.assertEqual(offenders(legacy), ["display:flex", "gap:14px", "flex-wrap:wrap"],
                         "被回退的内联样式本该被抓到")
        self.assertEqual(offenders('<i style="--pct:{res_pct}%"></i>'), [],
                         "纯自定义属性不该算违规")
        self.assertEqual(offenders("<i style=\"--barh:'+n+'px\"></i>"), [],
                         "JS 拼接的自定义属性不该算违规")


class UtilityClassTests(unittest.TestCase):
    def test_utilities_are_defined_once_in_ui_css(self):
        for sel in UTILITIES:
            self.assertEqual(len(rules_of(sel, UI_CSS)), 1, f"ui.css 里 {sel} 写了多遍")
            self.assertEqual(rules_of(sel, ADMIN_CSS), [],
                             f"admin.css 不该重定义工具类 {sel}")
            body = rules_of(sel, UI_CSS)[0].strip().rstrip(";")
            prop, _, value = body.partition(":")
            self.assertEqual(prop.strip(), UTILITIES[sel], f"{sel} 声明的属性变了：{body}")
            self.assertTrue(UTILITY_VALUE.match(value.strip()),
                            f"{sel} 的值 {value.strip()!r} 不在令牌阶梯里")

    def test_utilities_have_real_users(self):
        attrs = " ".join(" ".join(re.findall(r'class="([^"]*)"', text)) for text in SRC.values())
        attrs += " " + " ".join(bind_class_keys(SRC.values()))
        for sel in UTILITIES:
            self.assertIn(sel[1:], attrs.split(), f"{sel} 定义了却没人用（要么用要么删）")
        for unused in (".mt-1", ".mt-3", ".mt-6"):
            self.assertEqual(rules_of(unused, UI_CSS), [],
                             f"{unused} 没有使用者，不该留在阶梯里")

    def test_off_scale_inline_margins_are_gone(self):
        for name, text in SRC.items():
            for attr in style_attrs(text):
                self.assertNotIn("margin", attr, f"{name} 又用内联 margin 调间距：{attr}")

    def test_utility_scanner_is_not_vacuous(self):
        self.assertEqual(offenders('<div class="sim-tools" style="margin-top:16px">'),
                         ["margin-top:16px"], "被回退成内联间距本该被抓到")
        self.assertEqual(rules_of(".mt-2", ".mt-9{margin-top:9px}.mt-2{margin-top:var(--space-2)}"),
                         ["margin-top:var(--space-2)"], "选择器扫描串了名字")
        self.assertTrue(UTILITY_VALUE.match("var(--space-4)"))
        self.assertFalse(UTILITY_VALUE.match("7px"), "自由像素必须判失败")


class TableWidthTests(unittest.TestCase):
    def test_export_table_widths_live_in_css(self):
        self.assertIn('<table class="export-table">', SRC["frontend/src/pages/admin/ExportPage.vue"])
        self.assertIn("table-layout:fixed", rules_of(".export-table", ADMIN_CSS)[0])
        for n, width in ((1, "45%"), (2, "25%"), (3, "30%")):
            body = rules_of(f".export-table th:nth-child({n})", ADMIN_CSS)
            self.assertEqual([b.strip().rstrip(chr(59)) for b in body], [f"width:{width}"])

    def test_label_editor_widths_do_not_leak_to_the_evaluation_table(self):
        self.assertIn('<table class="ai-label-table ai-label-editor">', SRC["frontend/src/pages/admin/AiClassifyPage.vue"])
        for n, width in ((1, "18%"), (2, "52%"), (3, "14%"), (4, "16%")):
            self.assertEqual([b.strip().rstrip(chr(59)) for b in rules_of(f".ai-label-editor th:nth-child({n})", ADMIN_CSS)],
                             [f"width:{width}"])
        self.assertEqual(rules_of(".ai-label-table th:nth-child(1)", ADMIN_CSS), [],
                         "列宽写成 .ai-label-table 会污染 7 列的评估表")
        self.assertIn('<table class="ai-label-table">', SRC["frontend/src/pages/admin/AiClassifyPage.vue"])

    def test_numeric_export_cells_align_from_css(self):
        body = rules_of(".export-table th:nth-child(n+2),.export-table td:nth-child(n+2)", ADMIN_CSS)
        self.assertEqual(len(body), 1)
        self.assertIn("text-align:right", body[0])
        self.assertIn("font-variant-numeric:tabular-nums", body[0])
        self.assertNotIn('style="text-align:right"', SRC["frontend/src/pages/admin/ExportPage.vue"])


if __name__ == "__main__":
    unittest.main()
