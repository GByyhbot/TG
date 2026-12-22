# -*- coding: utf-8 -*-
"""字号令牌护栏（批次 2 · M8）。

约定：`font-size` / `font` 简写里的字号一律引用 tokens.css 的 --fs-* 令牌，
禁止再出现 px / rem 字面量；`clamp()` 的 rem 停靠点同样换成令牌（clamp 允许 var()）。
历史上并存 9/10/11/12/12.5/13/13.5/14/15/16/17/18/23/24/27 + .66rem/.68rem/.7em/.8rem…
共 11 档与三套单位，其中 9px（admin.css 时段格）与 .66rem（图库卡片标签 ≈10.6px）
低于可读下限；三个「页标题」分别 23/24/27px。
映射：9/10→11、12.5→12、13.5/15→14、17→18、23→24、27→28、rem 就近归档。
相对单位 `em` 仅在「随文缩放」处允许（当前为零，出现即需先在此说明理由）。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SOURCES = [
    ROOT / "frontend" / "src" / "styles" / "ui.css",
    ROOT / "frontend" / "src" / "styles" / "admin.css",
    ROOT / "frontend" / "src" / "styles" / "auth.css",
    ROOT / "frontend" / "src" / "styles" / "review.css",
    ROOT / 'app' / 'admin.py',
    ROOT / 'app' / 'admin_web.py',
    # 门户 / 图库已 Vue 化（批次 1）：样式表与组件源码（组件里若出现内联 font-size 同样受管）
    ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'portal.css',
    *sorted(p for p in (ROOT / 'frontend' / 'src').rglob('*') if p.suffix in ('.ts', '.vue')),
]

FONT_SIZE_RE = re.compile(r'(?<!-)\bfont-size\s*:\s*([^;{}]+)')
FONT_SHORTHAND_RE = re.compile(r'(?<![-\w])font\s*:\s*([^;{}]+)')
ABSOLUTE_RE = re.compile(r'\d*\.?\d+(px|rem)')
TOKEN_NAME_RE = re.compile(r'var\((--fs-\d+)\)')
TOKEN_DEF_RE = re.compile(r'^\s*(--fs-\d+)\s*:', re.M)


class UiFontTokenTests(unittest.TestCase):
    def test_no_absolute_font_sizes(self):
        violations = []
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for rx in (FONT_SIZE_RE, FONT_SHORTHAND_RE):
                for m in rx.finditer(text):
                    value = m.group(1).strip()
                    if ABSOLUTE_RE.search(value):
                        line = text[:m.start()].count('\n') + 1
                        violations.append(f'{path.name}:{line} {value[:48]}')
        self.assertEqual(violations, [])

    def test_relative_em_allowed_only_where_reviewed(self):
        """em 只用于内联 code 一类随文缩放；当前全站为零，出现即需复核。"""
        hits = []
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in FONT_SIZE_RE.finditer(text):
                if re.search(r'\d*\.?\d+em\b', m.group(1)) and 'clamp(' not in m.group(1):
                    hits.append(f'{path.name}:{text[:m.start()].count(chr(10)) + 1}')
        self.assertEqual(hits, [])

    def test_referenced_tokens_are_defined(self):
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        defined = set(TOKEN_DEF_RE.findall(tokens))
        self.assertTrue(defined)
        missing = []
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in FONT_SIZE_RE.finditer(text):
                for name in TOKEN_NAME_RE.findall(m.group(1)):
                    if name not in defined:
                        missing.append(f'{path.name} -> {name}')
        self.assertEqual(missing, [])

    def test_sub_readable_sizes_gone(self):
        """9/10px 与 .66/.68rem 档已并入 --fs-11，不得回流。"""
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        for name in ('--fs-11', '--fs-18', '--fs-28'):
            self.assertIn(f'{name}:', tokens)
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in FONT_SIZE_RE.finditer(text):
                self.assertNotRegex(m.group(1), r'(^|[^\d])(9|10)px', f'{path.name} 仍有 9/10px')

    def test_page_titles_share_one_size(self):
        """三个「页标题」历史上 23/24/27 并存，现统一 --fs-24。"""
        pairs = [
            ('frontend/src/styles/admin.css', r'h2 \{[^}]*font-size:\s*var\(--fs-24\)'),
            ('frontend/src/styles/review.css', r'\.sim-title\s*\{[^}]*font-size:\s*var\(--fs-24\)'),
            ('frontend/src/styles/review.css', r'\.trash-title\s*\{[^}]*font-size:\s*var\(--fs-24\)'),
        ]
        for rel, pattern in pairs:
            text = (ROOT / rel).read_text(encoding='utf-8')
            self.assertRegex(text, pattern, f'{rel} 页标题未走 --fs-24')
        self.assertNotIn('font-size:27px', (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
