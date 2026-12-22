# -*- coding: utf-8 -*-
"""层级（z-index）护栏（批次 2 · M24）。

约定：任何 z-index 只许引用 tokens.css 的 --z-* 令牌，禁止裸数字。
历史上四处数字已造成实际缺陷：`.tag-modal` 80 < `.sel-bar` 90
（短屏选择模式下「添加标签」弹窗被操作栏压住）、admin.css 的
`.skip-link` 20 低于顶栏 60、`.toolbar` 5 低于页签 50。
完整层级表见 tokens.css `--z-*` 注释与 ui.css 顶部说明。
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
    # 门户 / 图库已 Vue 化（批次 1）：样式与组件源码（组件里若写内联 z-index 同样受管）
    ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'portal.css',
    *sorted(p for p in (ROOT / 'frontend' / 'src').rglob('*') if p.suffix in ('.ts', '.vue')),
    ROOT / 'app' / 'admin.py',
    ROOT / 'app' / 'admin_web.py',
]

Z_DECL_RE = re.compile(r'(?<!-)\bz-index\s*:\s*([^;}]+)')
TOKEN_RE = re.compile(r'^var\(--z-[a-z-]+\)$')
TOKEN_NAME_RE = re.compile(r'var\((--z-[a-z-]+)\)')
TOKEN_DEF_RE = re.compile(r'^\s*(--z-[a-z-]+)\s*:', re.M)


class UiZIndexTests(unittest.TestCase):
    def test_no_bare_z_index_numbers(self):
        violations = []
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in Z_DECL_RE.finditer(text):
                value = m.group(1).strip()
                if not TOKEN_RE.match(value):
                    line = text[:m.start()].count('\n') + 1
                    violations.append(f'{path.name}:{line} z-index:{value}')
        self.assertEqual(violations, [])

    def test_referenced_tokens_are_defined(self):
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        defined = set(TOKEN_DEF_RE.findall(tokens))
        self.assertTrue(defined, 'tokens.css 未定义任何 --z-* 令牌')
        missing = []
        for path in SOURCES + [ROOT / "frontend" / "src" / "styles" / "tokens.css"]:
            text = path.read_text(encoding='utf-8-sig')
            for name in TOKEN_NAME_RE.findall(text):
                if name not in defined:
                    missing.append(f'{path.name} -> {name}')
        self.assertEqual(missing, [])

    def test_known_inversion_fixed(self):
        """标签弹窗必须高于选择栏（历史 80 < 90）。"""
        gallery = (ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css').read_text(encoding='utf-8')
        modal = Z_DECL_RE.search(gallery[gallery.index('.tag-modal{'):]).group(1).strip()
        dock = Z_DECL_RE.search(gallery[gallery.index('.sel-bar{'):]).group(1).strip()
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')

        def value_of(expr):
            name = TOKEN_NAME_RE.search(expr).group(1)
            return int(re.search(rf'{name}\s*:\s*(\d+)', tokens).group(1))

        self.assertGreater(value_of(modal), value_of(dock),
                           '.tag-modal 仍低于 .sel-bar，短屏弹窗会被操作栏盖住')

    def test_layer_table_documented(self):
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        self.assertIn('test_ui_zindex.py', tokens)
        ui = (ROOT / "frontend" / "src" / "styles" / "ui.css").read_text(encoding='utf-8')
        self.assertIn('z-index 基准', ui)


if __name__ == '__main__':
    unittest.main()
