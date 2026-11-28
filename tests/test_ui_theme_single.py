# -*- coding: utf-8 -*-
"""主题切换单一来源护栏（批次 2 · M10）。

历史上「读存档或系统偏好 → 写 data-theme → 换图标 → 回写 localStorage」
散在 7 份实现（admin.py / admin_web.py / gallery / index / login /
similar / trash），按钮 id 还并存 theme-toggle 与 themeToggle 两套，
改一次主题行为要动 7 个地方，且各页对 prefers-color-scheme 的跟随程度不一。
约定：
1) `tg-theme` 的读写只允许出现在 app/static/ui-theme.js；
2) 带主题按钮的页面必须引入 ui-theme.js，且位置在样式表之前（首帧不闪色）；
3) 页面不得再自行写 data-theme、调 matchMedia 或给按钮绑切换；
4) ui-theme.js 有静态路由并参与内容 hash 版本化；
5) 原 admin-theme.js 的 AI 子页签逻辑迁到 admin-tabs.js，主题部分删除。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

UI_THEME = ROOT / 'app' / 'static' / 'ui-theme.js'
ADMIN_TABS = ROOT / 'app' / 'static' / 'admin-tabs.js'

# 全部带主题按钮的页面来源（Python 模板 + 静态 HTML）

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

SCANNED_SUFFIXES = ('.py', '.html', '.js')


def _read(path):
    return path.read_text(encoding='utf-8-sig')


def _page_scripts():
    """扫描范围内的页面/脚本文件（排除 ui-theme.js 自身与缓存目录）。"""
    for path in sorted((ROOT / 'app').rglob('*')):
        if not path.is_file() or path.suffix not in SCANNED_SUFFIXES:
            continue
        if '__pycache__' in path.parts or path == UI_THEME:
            continue
        yield path


class UiThemeSingleSourceTests(unittest.TestCase):
    def test_tg_theme_key_only_in_ui_theme(self):
        hits = [f'{p.relative_to(ROOT)}:{_read(p)[:m.start()].count(chr(10)) + 1}'
                for p in _page_scripts() for m in re.finditer(r'tg-theme', _read(p))]
        self.assertEqual(hits, [], 'tg-theme 只允许出现在 ui-theme.js')

    def test_pages_load_ui_theme_before_styles(self):
        """每个页面 head 里 ui-theme.js 都在令牌表之前：首帧即目标主题，不闪深色。"""
        for path in PAGES:
            text = _read(path)
            tags = [m.start() for m in re.finditer(r'<script src="/ui-theme\.js', text)]
            self.assertTrue(tags, f'{path.name} 未引入 ui-theme.js')
            for at in tags:
                window = text[at:at + 500]
                self.assertIn('tokens.css', window, f'{path.name} ui-theme.js 后应紧跟样式表')
                self.assertNotIn('</head>', window.split('tokens.css')[0],
                                 f'{path.name} ui-theme.js 不在 head 内，首帧可能闪色')

    def test_pages_no_longer_touch_theme_themselves(self):
        forbidden = [
            (r'dataset\.theme\s*=', '页面自行写 data-theme'),
            (r'matchMedia\(', '页面自行判定 prefers-color-scheme'),
            (r'getElementById\([\'"]theme[-]?[Tt]oggle[\'"]\)', '页面自行接管主题按钮'),
        ]
        violations = []
        for path in PAGES:
            text = _read(path)
            for pattern, why in forbidden:
                for m in re.finditer(pattern, text):
                    violations.append(f'{path.name}:{text[:m.start()].count(chr(10)) + 1} {why}')
        self.assertEqual(violations, [])

    def test_ui_theme_handles_both_ids_and_states(self):
        text = _read(UI_THEME)
        for needle in ("getElementById('theme-toggle')", "getElementById('themeToggle')",
                       "localStorage.setItem(KEY", "aria-pressed", "prefers-color-scheme"):
            self.assertIn(needle, text, f'ui-theme.js 缺少 {needle}')

    def test_ui_theme_is_served_and_versioned(self):
        from app import static_rev
        self.assertIn('ui-theme.js', static_rev._ASSETS)
        routes = _read(ROOT / 'app' / 'webapi.py')
        self.assertIn("@web_app.get('/ui-theme.js'", routes)
        rendered = static_rev.apply('<script src="/ui-theme.js"></script>')
        self.assertIn(f'<script src="/ui-theme.js?v={static_rev.rev("ui-theme.js")}"></script>', rendered)

    def test_admin_theme_js_replaced_by_admin_tabs(self):
        self.assertFalse((ROOT / 'app' / 'static' / 'admin-theme.js').exists())
        self.assertFalse((ROOT / 'app' / 'webapi.py').read_text(encoding='utf-8').count('admin-theme.js'))
        text = _read(ADMIN_TABS)
        self.assertIn('.ai-tabs', text)
        self.assertNotIn('tg-theme', text)
        shell = _read(ROOT / 'app' / 'admin.py') + _read(ROOT / 'app' / 'views' / 'shell.py')
        self.assertIn('<script src="/admin-tabs.js?v={ADMIN_TABS_JS_VERSION}"></script>', shell)


if __name__ == '__main__':
    unittest.main()
