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

from app.junk_detect import LOG_LIMIT, junk_log_lines, junk_log_view

ROOT = Path(__file__).resolve().parent.parent
ADMIN_PY = (ROOT / "app" / "admin.py").read_text(encoding="utf-8")
ADMIN_WEB_PY = (ROOT / "app" / "admin_web.py").read_text(encoding="utf-8")
ADMIN_CSS = (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding="utf-8")
# 批次 2：垃圾图页 Vue 化（admin-junk.js → JunkPage.vue），截断提示在模板里。
JUNK_PAGE = (ROOT / "frontend" / "src" / "pages" / "admin" / "JunkPage.vue").read_text(encoding="utf-8")


class LogLimitSingleSourceTests(unittest.TestCase):
    def test_constant_is_thirty(self):
        self.assertEqual(LOG_LIMIT, 30)

    def test_no_hardcoded_slice_left(self):
        # 截断长度只在一个地方定义：app/junk_detect.py::LOG_LIMIT（admin_web 引用它）
        for label, src in (("app/admin.py", ADMIN_PY), ("app/admin_web.py", ADMIN_WEB_PY)):
            self.assertNotIn("[:30]", src, f"{label} 又手写了一遍截断长度")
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
        """JunkPage.vue 的日志提示按 log_total / logLines 动态渲染；d.t 参数由接口给总条数。"""
        self.assertIn("仅显示最近 ${logLimit} 条（共 ${logTotal} 条）", JUNK_PAGE)
        self.assertIn("v-for=\"(line, i) in logLines\"", JUNK_PAGE)
        self.assertIn("id=\"junk-log-note\"", JUNK_PAGE)
        self.assertIn("logTotal > logLines.length", JUNK_PAGE)

    def test_quiet_when_nothing_is_hidden(self):
        # 模板三元表达式在无截断时返回空串
        self.assertIn("logTotal > logLines.length ? ", JUNK_PAGE)
        self.assertIn("d.log_total", JUNK_PAGE)

    def test_total_defaults_to_the_rows_we_have(self):
        self.assertIn("(d.log || []).length", JUNK_PAGE)

    def test_polling_updates_the_same_note(self):
        # 轮询接口（/admin/junk/list）返回 log / log_limit / log_total，前端同一响应更新
        self.assertIn('"log_limit": _junk.LOG_LIMIT', ADMIN_WEB_PY)
        self.assertIn('"log_total": log_total', ADMIN_WEB_PY)
        self.assertIn("log_limit", JUNK_PAGE)
        self.assertIn("log_total", JUNK_PAGE)
        self.assertIn("applyPayload", JUNK_PAGE)

    def test_note_style_is_tokenized_and_collapses_when_empty(self):
        rule = chr(59).join(rules_of(".log-note", ADMIN_CSS)[0])
        self.assertIn("var(--text-weak)", rule)
        self.assertIn("var(--fs-12)", rule)
        self.assertTrue(any("display:none" in d
                            for ctx, sel, d in iter_rules(ADMIN_CSS) if sel == ".log-note:empty"),
                        ".log-note:empty 折叠规则缺失")


if __name__ == "__main__":
    unittest.main()
