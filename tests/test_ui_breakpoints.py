# -*- coding: utf-8 -*-
"""断点护栏（批次 2 · M9）。

约定：全站 `@media (max-width: …)` 只许三档 —— 640 / 760 / 1100。
历史上并存 11 档（520/560/600/640/660/719/720/760/800/860/900/1100），
719 与 720 只差 1px、600/640/660 三个「窄屏」阈值互不知晓，
维护者无法判断手机档是哪一档。媒体查询条件里不能用 var()，
故只能统一字面数值；壳层高度等几何量走 tokens.css 的
`--shell-topbar-h/--shell-subtabs-h`（可在媒体查询内重定义）。
"""
import re
import sys
import unittest

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from _css import iter_rules
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SOURCES = [
    ROOT / "frontend" / "src" / "styles" / "tokens.css",
    ROOT / "frontend" / "src" / "styles" / "ui.css",
    ROOT / "frontend" / "src" / "styles" / "admin.css",
    # 门户 / 图库已 Vue 化（批次 1）：样式在 frontend/src/styles（第一批禁止 <style> 块，
    # 所以组件源码里不会有 @media；断点口径只看这四份样式表）
    ROOT / 'frontend' / 'src' / 'styles' / 'tokens.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'ui.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'portal.css',
    ROOT / 'app' / 'admin.py',
    ROOT / 'app' / 'admin_web.py',
]

ALLOWED = {'640', '760', '1100'}
MEDIA_RE = re.compile(r'@media([^{]*)\{')


class UiBreakpointTests(unittest.TestCase):
    def _iter_conditions(self):
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in MEDIA_RE.finditer(text):
                yield path, text[:m.start()].count('\n') + 1, m.group(1)

    def test_only_three_width_tiers(self):
        violations = []
        for path, line, cond in self._iter_conditions():
            for mm in re.finditer(r'\(\s*(max-width|min-width)\s*:\s*(\d+)px\s*\)', cond):
                kind, value = mm.group(1), mm.group(2)
                if kind == 'min-width':
                    violations.append(f'{path.name}:{line} 出现 min-width 栅格档')
                elif value not in ALLOWED:
                    violations.append(f'{path.name}:{line} max-width:{value}px')
        self.assertEqual(violations, [])

    def test_ui_css_comment_matches_tiers(self):
        """ui.css 头部曾声称 1100/760/520 而文件内只有 760。"""
        head = (ROOT / "frontend" / "src" / "styles" / "ui.css").read_text(encoding='utf-8')[:800]
        self.assertIn('640 / 760 / 1100', head)
        self.assertNotIn('1100 / 760 / 520', head)

    def test_shell_geometry_tokens_exist(self):
        """吸顶偏移一律由壳层高度变量推导，不得再写 72px/8px 这类旧壳层估算。"""
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        for name in ('--shell-topbar-h', '--shell-subtabs-h', '--shell-h'):
            self.assertIn(f'{name}:', tokens)
        self.assertIn('@media (max-width: 760px)', tokens)
        admin = (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding='utf-8')
        self.assertNotIn('scroll-margin-top:72px', admin)
        # Phase 3 §5.2：结构化断言（多行格式化后不再匹配单行字面量）
        self.assertTrue(any('position:sticky' in d and any(x.startswith('top:calc(var(--shell-h)') for x in d)
                            for ctx, sel, d in iter_rules(admin) if sel == '.toolbar'),
                            '.toolbar 吸顶偏移未走壳层高度变量')


if __name__ == '__main__':
    unittest.main()
