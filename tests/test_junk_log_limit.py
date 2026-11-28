# -*- coding: utf-8 -*-
"""删除日志截断口径（frontend.md L7）。

以前是三处各写各的：首屏 `log_lines[:30]`、轮询接口 `"log": junk_log[:30]`、
`junk_log_lines()` 默认又读 50 行。数字互不知情，页面从 30 行「长」成 50 行也没人
解释，读屏用户更是听不到「其实还有多少条」。现在只剩一个常量
`junk_detect.LOG_LIMIT`，并且只要发生了截断，页面就必须写明「共 N 条」。
"""

import sys
import unittest

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from _css import iter_rules, rules_of
from pathlib import Path

from app.admin import render_junk_page
from app.junk_detect import LOG_LIMIT, junk_log_lines, junk_log_view

ROOT = Path(__file__).resolve().parent.parent
# Phase 3 视图层拆分：合并 admin.py 与 views/ 渲染源
ADMIN_PY = chr(10).join(p.read_text(encoding="utf-8") for p in
                      [(ROOT / "app" / "admin.py"), *sorted((ROOT / "app" / "views").glob("*.py"))])
ADMIN_WEB_PY = (ROOT / "app" / "admin_web.py").read_text(encoding="utf-8")
ADMIN_CSS = (ROOT / "app" / "static" / "admin.css").read_text(encoding="utf-8")
# M11：轮询文案的 JS 从 admin.py 的 f-string 外移成静态文件。
ADMIN_JUNK_JS = (ROOT / "app" / "static" / "admin-junk.js").read_text(encoding="utf-8")


def _log_body(page):
    return page.split('id="junk-log-body"', 1)[1].split("</tbody>", 1)[0]


class LogLimitSingleSourceTests(unittest.TestCase):
    def test_constant_is_thirty(self):
        self.assertEqual(LOG_LIMIT, 30)

    def test_no_hardcoded_slice_left(self):
        for label, src in (("app/admin.py", ADMIN_PY), ("app/admin_web.py", ADMIN_WEB_PY)):
            self.assertNotIn("[:30]", src, f"{label} 又手写了一遍截断长度")
        self.assertIn("[:LOG_LIMIT]", ADMIN_PY)
        self.assertIn("_junk.LOG_LIMIT", ADMIN_WEB_PY)

    def test_view_reports_the_hidden_rows(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "junk_deleted.log"
            path.write_text("".join(f"第 {i} 条\n" for i in range(1, 46)), encoding="utf-8")
            lines, total = junk_log_view(str(d))
            self.assertEqual(total, 45)
            self.assertEqual(len(lines), LOG_LIMIT)
            self.assertEqual(lines[0], "第 45 条", "日志应按倒序（最新在前）截断")
            self.assertEqual(junk_log_lines(str(d)), lines, "两个入口口径不一致")

    def test_missing_log_file_is_not_an_error(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(junk_log_view(str(d)), ([], 0))


class TruncationIsVisibleTests(unittest.TestCase):
    def test_first_screen_says_how_many_are_hidden(self):
        page = render_junk_page("csrf", junk_log=[f"L{i}" for i in range(LOG_LIMIT)],
                                junk_log_total=45)
        self.assertIn(f"仅显示最近 {LOG_LIMIT} 条（共 45 条）", page)
        self.assertEqual(_log_body(page).count("<tr>"), LOG_LIMIT)

    def test_quiet_when_nothing_is_hidden(self):
        page = render_junk_page("csrf", junk_log=["a", "b"], junk_log_total=2)
        self.assertIn('id="junk-log-note"></p>', page)

    def test_total_defaults_to_the_rows_we_have(self):
        page = render_junk_page("csrf", junk_log=["a", "b", "c"])
        self.assertIn('id="junk-log-note"></p>', page)

    def test_polling_updates_the_same_note(self):
        render_junk_page("csrf")
        self.assertIn("var logNote = document.getElementById('junk-log-note');", ADMIN_JUNK_JS)
        self.assertIn("logNote.textContent = total > shown.length", ADMIN_JUNK_JS)
        self.assertIn('"log_limit": _junk.LOG_LIMIT', ADMIN_WEB_PY)
        self.assertIn('"log_total": log_total', ADMIN_WEB_PY)

    def test_note_style_is_tokenized_and_collapses_when_empty(self):
        # Phase 3 §5.2：多行格式化后按结构取 .log-note 声明
        rule = chr(59).join(rules_of(".log-note", ADMIN_CSS)[0])
        self.assertIn("var(--text-weak)", rule)
        self.assertIn("var(--fs-12)", rule)
        self.assertTrue(any("display:none" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS) if sel == ".log-note:empty"),
                        ".log-note:empty 折叠规则缺失")


if __name__ == "__main__":
    unittest.main()
