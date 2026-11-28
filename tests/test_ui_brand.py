# -*- coding: utf-8 -*-
"""品牌一致性护栏（批次 2 · M31）。

靛夜改版（2026-11-21）之后，PWA manifest 仍写着改版前的近黑底 #0b0d12，
图标仍是「黑底 + 金色 TG」，与全站 --bg-base #0e1024 及靛→紫→青品牌渐变
并存两套品牌色；theme-color 只有图库/门户声明，控制台与登录页在手机上
由系统默认着色。约定：品牌色只有一个来源——tokens.css。
1) 每页声明深浅双值 theme-color，取值等于 --bg-base 的深色/浅色；
2) 每页 link 品牌图标，manifest 的 theme_color/background_color 用深色 --bg-base；
3) 图标以 --grad 的三个色标作底、文字用 --btn-primary-text，禁止回流金/黑配色。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class _PageText:
    """拆分后的 admin 渲染源（admin.py + views/*.py）按单一页面口径断言。"""
    def __init__(self, name, paths):
        self._name = name
        self._text = chr(10).join(p.read_text(encoding="utf-8-sig") for p in paths)
    @property
    def name(self):
        return self._name
    def read_text(self, *args, **kwargs):
        return self._text

_ADMIN_VIEWS = [ROOT / 'app' / 'admin.py', *sorted(p for p in (ROOT / 'app' / 'views').glob('*.py') if p.name != '__init__.py')]
PAGES = [
    _PageText('admin.py+views', _ADMIN_VIEWS),
    ROOT / 'app' / 'admin_web.py',
    ROOT / 'app' / 'gallery_html.py',
    ROOT / 'app' / 'index_html.py',
    ROOT / 'app' / 'login_html.py',
    ROOT / 'app' / 'static' / 'similar.html',
    ROOT / 'app' / 'static' / 'trash.html',
]

LEGACY_BRAND_COLORS = ('#0b0d12', '#f1c453', '#FFD966')


def _tokens():
    return (ROOT / 'app' / 'static' / 'tokens.css').read_text(encoding='utf-8')


def _token_value(pattern):
    m = re.search(pattern, _tokens(), re.S)
    assert m, pattern
    return m


class BrandTokenSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dark_base = _token_value(r':root\s*\{.*?--bg-base:\s*(#[0-9a-fA-F]{6})').group(1)
        cls.light_base = _token_value(
            r'\[data-theme="light"\]\s*\{.*?--bg-base:\s*(#[0-9a-fA-F]{6})').group(1)
        grad = _token_value(r'--grad:\s*linear-gradient\(([^)]*)\)').group(1)
        cls.stops = re.findall(r'#[0-9a-fA-F]{6}', grad)
        cls.btn_text = _token_value(r'--btn-primary-text:\s*(#[0-9a-fA-F]{6})').group(1)

    def test_theme_color_pairs_match_bg_base(self):
        for path in PAGES:
            text = path.read_text(encoding='utf-8-sig')
            for scheme, value in (('dark', self.dark_base), ('light', self.light_base)):
                want = (f'<meta name="theme-color" media="(prefers-color-scheme: {scheme})" '
                        f'content="{value}">')
                self.assertIn(want, text, f'{path.name} 缺少 {scheme} 档 theme-color 或色值不随令牌')

    def test_every_page_links_brand_icon(self):
        for path in PAGES:
            self.assertIn('<link rel="icon" href="/icon.svg"',
                          path.read_text(encoding='utf-8-sig'), f'{path.name} 未挂品牌图标')

    def test_manifest_colors_follow_tokens(self):
        from app import webapi
        self.assertEqual(len(self.dark_base), 7)
        self.assertEqual(webapi.MANIFEST_JSON['theme_color'].lower(), self.dark_base.lower())
        self.assertEqual(webapi.MANIFEST_JSON['background_color'].lower(), self.dark_base.lower())

    def test_icon_uses_brand_gradient_only(self):
        from app import webapi
        svg = webapi.PWA_ICON_SVG
        for color in LEGACY_BRAND_COLORS:
            self.assertNotIn(color.lower(), svg.lower(), f'图标仍有改版前配色 {color}')
        for stop in self.stops:
            self.assertIn(f'stop-color="{stop}"', svg, f'图标缺少品牌色标 {stop}')
        self.assertIn(f'fill="{self.btn_text}"', svg)
        self.assertIn('url(#g)', svg)


if __name__ == '__main__':
    unittest.main()
