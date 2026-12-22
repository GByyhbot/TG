# -*- coding: utf-8 -*-
"""圆角令牌护栏（2026-11-21 对齐与圆角打磨批）。

属性：结构护栏（非浏览器行为测试）；只验证源码圆角写法，不验证视觉结果。

约定：全站 border-radius 只许引用 tokens.css 既有圆角令牌
（--radius-sm/md/lg/pill 及其别名），圆形元素用 50%，
条形图等"底边贴边"场景允许单角 0；不许出现新造 px 数值。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SOURCES = [
    ROOT / "frontend" / "src" / "styles" / "admin.css",
    ROOT / "frontend" / "src" / "styles" / "ui.css",
    ROOT / "frontend" / "src" / "styles" / "tokens.css",
    # 门户 / 图库已 Vue 化（批次 1）：样式在 frontend/src/styles
    ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css',
    ROOT / 'frontend' / 'src' / 'styles' / 'portal.css',
    ROOT / 'app' / 'admin_web.py',
]

ALLOWED_COMPONENTS = {'0', '50%'}


class UiRadiusTokenTests(unittest.TestCase):
    def test_all_border_radius_use_tokens(self):
        violations = []
        for path in SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for value in re.findall(r'border-radius:([^;}"\'\\]+)', text):
                components = [c.strip() for c in value.split() if c.strip()]
                for comp in components:
                    if comp.startswith('var(--radius'):
                        continue
                    if comp in ALLOWED_COMPONENTS:
                        continue
                    violations.append(f'{path.name}: border-radius:{value}')
        self.assertEqual(violations, [])

    def test_radius_tokens_exist(self):
        tokens = (ROOT / "frontend" / "src" / "styles" / "tokens.css").read_text(encoding='utf-8')
        for name in ('--radius-sm', '--radius-md', '--radius-lg', '--radius-pill'):
            self.assertIn(f'{name}:', tokens)


if __name__ == '__main__':
    unittest.main()
