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

# 批次 2：控制台 9 页 + 登录页已 Vue 化，全部页面（含控制台）的 <head> 契约都落在
# Vite 入口 HTML（产物逐字继承）。旧的 admin.py/views/login_html.py/similar.html/trash.html
# 与 static 下的 admin-tabs.js 均已下线。
PAGES = []
FRONTEND_ENTRIES = [
    ROOT / 'frontend' / 'portal.html',
    ROOT / 'frontend' / 'gallery.html',
    ROOT / 'frontend' / 'admin.html',
    ROOT / 'frontend' / 'tg-login.html',
]
FRONTEND_SOURCES = sorted(p for p in (ROOT / 'frontend' / 'src').rglob('*')
                          if p.suffix in ('.ts', '.vue'))

SCANNED_SUFFIXES = ('.py', '.html', '.js', '.ts', '.vue')


def _read(path):
    return path.read_text(encoding='utf-8-sig')


def _page_scripts():
    """扫描范围内的页面/脚本文件（排除 ui-theme.js 自身与缓存目录）。

    frontend/ 也在扫描范围内：公开页同样不许自己读写 tg-theme。
    """
    for root in (ROOT / 'app', ROOT / 'frontend' / 'src'):
        for path in sorted(root.rglob('*')):
            if not path.is_file() or path.suffix not in SCANNED_SUFFIXES:
                continue
            if '__pycache__' in path.parts or 'node_modules' in path.parts or path == UI_THEME:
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

    def test_public_entries_load_ui_theme_in_head_before_the_module_script(self):
        """门户 / 图库：ui-theme.js 必须在 head 里、且早于任何模块脚本与样式表。"""
        for path in FRONTEND_ENTRIES:
            text = _read(path)
            head = text[:text.index('</head>')]
            self.assertIn('<script src="/ui-theme.js"></script>', head, f'{path.name} 未引入 ui-theme.js')
            theme_at = head.index('<script src="/ui-theme.js">')
            for marker in ('<script type="module"', '<link rel="stylesheet"'):
                if marker in head:
                    self.assertLess(theme_at, head.index(marker),
                                    f'{path.name} 的 ui-theme.js 晚于 {marker}，首帧可能闪色')

    def test_pages_no_longer_touch_theme_themselves(self):
        forbidden = [
            (r'dataset\.theme\s*=', '页面自行写 data-theme'),
            (r'matchMedia\(', '页面自行判定 prefers-color-scheme'),
            (r'getElementById\([\'"]theme[-]?[Tt]oggle[\'"]\)', '页面自行接管主题按钮'),
        ]
        violations = []
        for path in [*PAGES, *FRONTEND_ENTRIES, *FRONTEND_SOURCES]:
            text = _read(path)
            # 无障碍动效降级不读主题（prefers-reduced-motion: reduce），不算「自行判定主题」
            text = re.sub(r"matchMedia\(\s*['\"]\(prefers-reduced-motion[^)]*\)", "media(", text)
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

    def test_admin_theme_js_and_admin_tabs_are_gone(self):
        """旧 admin-theme.js / admin-tabs.js 已随控制台 Vue 化下线（AI 子页签改在 AiClassifyPage.vue）。"""
        for name in ('admin-theme.js', 'admin-tabs.js'):
            self.assertFalse((ROOT / 'app' / 'static' / name).exists(), f'app/static/{name} 还在')
        self.assertNotIn('admin-theme.js', _read(ROOT / 'app' / 'webapi.py'))
        page = _read(ROOT / 'frontend' / 'src' / 'pages' / 'admin' / 'AiClassifyPage.vue')
        self.assertIn('ai-tab', page, 'AI 分类页的子页签丢了')
        self.assertNotIn('tg-theme', page)


if __name__ == '__main__':
    unittest.main()
