"""innerHTML 护栏（frontend.md M13）。

规则：`.innerHTML =` 的右侧只允许静态字符串（可多段拼接）。一旦出现「+ 变量」或
模板字符串插值，就等于把未转义的数据当 HTML 解析——历史事故是图库加载失败消息
`d.detail` 直出（同文件另一处却手工做了 `<` 转义，口径不一致）。
动态文案请改 `textContent` / `replaceChildren(节点)`。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "app"

SOURCES = [
    ROOT / "static" / "gallery.js",
    ROOT / "static" / "portal.js",
    ROOT / "static" / "tg-login.js",
    ROOT / "admin.py",
    ROOT / "admin_web.py",
    ROOT / "webapi.py",
    ROOT / "static" / "admin.js",
    ROOT / "static" / "similar.js",
    ROOT / "static" / "ui-dialog.js",
    ROOT / "static" / "ui-theme.js",
    ROOT / "static" / "admin-tabs.js",
    ROOT / "static" / "ui-http.js",
    # M11：这三页的 JS 从 admin.py 的 f-string 搬进静态文件，护栏跟着搬，不降标准。
    ROOT / "static" / "admin-stats.js",
    ROOT / "static" / "admin-junk.js",
    ROOT / "static" / "admin-ai.js",
    ROOT / "static" / "similar.html",
    ROOT / "static" / "trash.html",
]

ASSIGN = re.compile(r"\.innerHTML\s*(\+?=)")
# 拼接右侧紧跟标识符/括号 => 动态值；模板串里的 ${} 同理；直接赋变量也算
DYNAMIC = re.compile(r"\+\s*(?![\"'`])(?:[A-Za-z_$][\w.$]*|\()")
TEMPLATE_INTERP = re.compile(r"`[^`\n]*\$\{")
BARE_VAR = re.compile(r"^\s*[A-Za-z_$][\w.$]*\s*;?\s*$")
# 统计页 SVG 图表必须整段拼 HTML（createElementNS 成本过高），逐处标注并经 esc() 兜底
EXEMPT = "innerhtml:trusted-svg"


def _statement(lines, start_idx, start_col):
    """从 .innerHTML 赋值处取到语句结束（行尾以 + 结尾视为续行）。"""
    text = lines[start_idx][start_col:]
    idx = start_idx
    while text.rstrip().endswith("+") and idx + 1 < len(lines):
        idx += 1
        text += " " + lines[idx].strip()
    end = text.find(";")
    return text if end == -1 else text[:end]


def dynamic_innerhtml_lines(src):
    lines = src.splitlines()
    hits = []
    for i, line in enumerate(lines):
        if EXEMPT in line:
            continue
        for m in ASSIGN.finditer(line):
            stmt = _statement(lines, i, m.end())
            if (m.group(1) == "+=" or DYNAMIC.search(stmt)
                    or TEMPLATE_INTERP.search(stmt) or BARE_VAR.match(stmt)):
                hits.append((i + 1, line.strip()[:90]))
    return hits


class InnerHtmlConcatTests(unittest.TestCase):
    def test_no_dynamic_innerhtml_concat(self):
        offenders = []
        for path in SOURCES:
            if not path.exists():
                continue
            for line_no, snippet in dynamic_innerhtml_lines(path.read_text(encoding="utf-8")):
                offenders.append(f"{path.name}:{line_no} {snippet}")
        self.assertEqual([], offenders, "innerHTML 右侧出现动态拼接：\n" + "\n".join(offenders))

    def test_guard_detects_concat_when_reintroduced(self):
        sample = (
            "function f(){\n"
            "  el.innerHTML = '<p>加载失败: ' + msg + '</p>';\n"
            "}\n"
        )
        self.assertEqual([2], [n for n, _ in dynamic_innerhtml_lines(sample)])

    def test_guard_allows_static_concat_and_multiline_templates(self):
        sample = (
            "function f(){\n"
            "  el.innerHTML = '<div>' + '<span>静态</span>' + '</div>';\n"
            "  other.innerHTML = '<a class=\"x\">' +\n"
            "    '<b>y</b>';\n"
            "  third.innerHTML = '';\n"
            "}\n"
        )
        self.assertEqual([], dynamic_innerhtml_lines(sample))

    def test_guard_detects_template_interpolation_and_append(self):
        sample = (
            "el.innerHTML = `<p>${name}</p>`;\n"
            "el.innerHTML += '<b>追加</b>';\n"
        )
        self.assertEqual([1, 2], [n for n, _ in dynamic_innerhtml_lines(sample)])

    def test_guard_detects_plain_concat_in_python_source(self):
        src = (ROOT / "static" / "gallery.js").read_text(encoding="utf-8")
        self.assertNotIn("grid.innerHTML='<p class=\"grid-empty\">加载失败: '", src)
        self.assertIn("function gridEmpty(msg)", src)

    def test_guard_detects_bare_variable_assignment(self):
        sample = "box.innerHTML = payload;\n"
        self.assertEqual([1], [n for n, _ in dynamic_innerhtml_lines(sample)])

    def test_exemption_list_stays_small(self):
        marked = []
        for path in SOURCES:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            marked += [(path.name, line.strip()) for line in text.splitlines() if EXEMPT in line]
        self.assertEqual(2, len(marked), "统计页 SVG 图表是唯一的 innerHTML 拼接豁免点，新增需单独评审")
        for name, line in marked:
            self.assertEqual("admin-stats.js", name)
            self.assertIn(".innerHTML", line)


if __name__ == "__main__":
    unittest.main()
