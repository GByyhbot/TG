"""全局规则单一来源护栏（frontend.md M22）。

`:focus-visible`、`.sr-only`、`[hidden]{display:none!important}`、`prefers-reduced-motion`
这四类「整站级」声明曾在 tokens.css / ui.css / admin.css / login_html.py 各写一份。
重复定义本身看不出问题，但它让「改一处」变成「改四处」——漏掉的那份会静默胜出
（admin.css 在 ui.css 之后加载，同类名规则特异性相同，后写的赢）。

本护栏只统计**全局形态**的规则：选择器去掉首尾空白后必须恰好等于令牌本身，
所以 `.empty-filter[hidden]`、`.junk-page [hidden]` 这类作用域写法不受约束。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"
APP_DIR = ROOT / "app"

# 全局选择器 -> 唯一允许定义它的文件（相对仓库根，POSIX 分隔符）
GLOBAL_SELECTORS = {
    "[hidden]": "frontend/src/styles/ui.css",
    ":focus-visible": "frontend/src/styles/tokens.css",
    ".sr-only": "frontend/src/styles/tokens.css",
}

STYLE_RE = re.compile(r"<style[^>]*>(.*?)</style>", re.S | re.I)


def _css_sources():
    """返回 `[(相对路径, CSS 文本)]`：三份样式表 + 模板/静态页里的每个 `<style>` 块。

    .py 模板是 f-string，JS/CSS 里的字面花括号写成 `{{ }}`——统计前先还原，
    否则 `@media(...)` 的块体配对会被成对花括号带偏。
    """
    sources = []
    # 批次 2：控制台 / 登录页样式表已迁入 frontend/src/styles（Vite 产物），
    # app/static 下只剩两枚脚本；样式扫描口径改为「前端样式表 + app 的 .py 模板」。
    for css in sorted((ROOT / "frontend" / "src" / "styles").glob("*.css")):
        sources.append((css.relative_to(ROOT).as_posix(), css.read_text(encoding="utf-8")))
    for py in sorted(APP_DIR.glob("*.py")):
        text = py.read_text(encoding="utf-8")
        for block in STYLE_RE.findall(text):
            sources.append((py.relative_to(ROOT).as_posix(), block))
    for html in sorted(STATIC_DIR.glob("*.html")):
        text = html.read_text(encoding="utf-8")
        for block in STYLE_RE.findall(text):
            sources.append((html.relative_to(ROOT).as_posix(), block))
    return sources


COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


def _normalize(css):
    """还原 f-string 的双花括号，并去掉注释——注释会粘在选择器段里，
    让 `/* … */\n[hidden] {` 这种写法认不出全局选择器。"""
    return COMMENT_RE.sub("", css.replace("{{", "{").replace("}}", "}"))


def _rule_selectors(css):
    """粗粒度取每条规则的「选择器段」：`{` 之前、上一个 `}` 之后的内容。"""
    return [m.group(1).strip() for m in re.finditer(r"([^{}]+)\{", _normalize(css))]


def _global_hits(selector):
    """该选择器里出现了哪些全局令牌（恰好等于令牌本身才算）。"""
    parts = [p.strip() for p in selector.split(",")]
    return {token for token in GLOBAL_SELECTORS if token in parts}


class GlobalRuleSingleSourceTests(unittest.TestCase):
    def setUp(self):
        self.sources = _css_sources()
        self.assertTrue(self.sources, "没扫到任何样式来源")

    def _collect(self):
        hits = {}
        for name, css in self.sources:
            for selector in _rule_selectors(css):
                for token in _global_hits(selector):
                    hits.setdefault(token, []).append(name)
        return hits

    def test_each_global_rule_is_defined_exactly_once(self):
        hits = self._collect()
        for token, expected_file in GLOBAL_SELECTORS.items():
            found = hits.get(token, [])
            self.assertEqual(found, [expected_file],
                             f"{token} 必须只在 {expected_file} 定义一次，实际：{found}")

    def test_reduced_motion_media_block_is_defined_exactly_once(self):
        blocks = []
        for name, css in self.sources:
            blocks += [name] * len(re.findall(r"@media[^{}]*prefers-reduced-motion", _normalize(css)))
        self.assertEqual(blocks, ["frontend/src/styles/tokens.css"],
                         f"prefers-reduced-motion 只允许 tokens.css 一份，实际：{blocks}")

    def test_scoped_hidden_rules_stay_allowed(self):
        """`[hidden]` 的显隐机制收敛到一份全局，但作用域写法（`.x[hidden]`）本来就不算重复。"""
        scoped = [
            (name, selector)
            for name, css in self.sources
            for selector in _rule_selectors(css)
            if "[hidden]" in selector and not _global_hits(selector)
        ]
        self.assertTrue(scoped, "admin.css/gallery_html 的 .x[hidden] 作用域规则应仍然存在")
        self.assertTrue(any(name.endswith("admin.css") for name, _ in scoped),
                        "回收站/灯箱的 .x[hidden] 作用域规则不该被一并删掉")


class DeletedCopiesTests(unittest.TestCase):
    """M22 删掉的四处副本，防止下一次「顺手补一份」把它们写回来。"""

    def test_admin_css_has_no_copied_globals(self):
        css = (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding="utf-8")
        selectors = _rule_selectors(css)
        for token in (".sr-only", ":focus-visible", "[hidden]"):
            self.assertNotIn(token, selectors, f"admin.css 里又出现了全局 {token} 规则")
        self.assertNotIn("prefers-reduced-motion", css, "reduced-motion 归 tokens.css 一份")

    def test_login_page_has_no_copied_hidden(self):
        """登录页（旧 login_html.py → 现 AdminLogin.vue / TgLogin.vue）不得复制全局 [hidden] 规则。"""
        for name in ("AdminLogin.vue", "TgLogin.vue"):
            text = (ROOT / "frontend" / "src" / "pages" / name).read_text(encoding="utf-8")
            self.assertNotIn("[hidden]{display:none!important}", text, f"{name} 又抄了一份全局 [hidden]")


if __name__ == "__main__":
    unittest.main()
