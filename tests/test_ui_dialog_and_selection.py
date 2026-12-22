# -*- coding: utf-8 -*-
"""操作坞/统一弹窗/图库选择模式护栏（2026-11-22 批）。

属性：结构护栏（非浏览器行为测试）；断言源码/模板契约，不证明交互实际可用。

1) 全站页面脚本不得出现原生 confirm/alert/prompt（ui-dialog.js 组件自身除外，
   且组件内部也不许调用原生弹窗）；
2) 统一弹窗组件契约：uiAlert/uiConfirm/uiPrompt 全局接口存在；
3) 图库选择模式契约：关键控件、接线与删除确认新接口在位（防再丢）。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 参与扫描的「页面脚本」来源：静态 JS/HTML + 内联脚本的 Python 源 + 前端工程源码
# （门户 / 图库已 Vue 化，原 gallery.js / portal.js / *_html.py 换成 frontend/src）
DIALOG_SOURCES = [
    ROOT / 'app' / 'static' / 'ui-theme.js',
    ROOT / 'app' / 'admin_web.py',
    ROOT / 'app' / 'admin.py',
    *sorted(p for p in (ROOT / 'frontend' / 'src').rglob('*') if p.suffix in ('.ts', '.vue')),
]
# 批次 2：ui-dialog.js 已下线，统一确认弹窗改为 Vue 组件 UiConfirm.vue + composables/useConfirm.ts
UI_CONFIRM = ROOT / 'frontend' / 'src' / 'components' / 'ui' / 'UiConfirm.vue'
USE_CONFIRM = ROOT / 'frontend' / 'src' / 'composables' / 'useConfirm.ts'
NATIVE_RE = re.compile(r'(?<![.\w])(confirm|alert|prompt)\s*\(')


class NativeDialogFreeTests(unittest.TestCase):
    def test_page_scripts_have_no_native_dialogs(self):
        violations = []
        for path in DIALOG_SOURCES:
            text = path.read_text(encoding='utf-8-sig')
            for m in NATIVE_RE.finditer(text):
                line = text[:m.start()].count(chr(10)) + 1
                violations.append(f'{path.name}:{line} {m.group(1)}(')
        self.assertEqual(violations, [])

    def test_dialog_component_has_no_native_dialogs(self):
        text = UI_CONFIRM.read_text(encoding='utf-8')
        self.assertEqual(NATIVE_RE.findall(text), [])

    def test_dialog_component_exposes_promise_api(self):
        text = USE_CONFIRM.read_text(encoding='utf-8') + UI_CONFIRM.read_text(encoding='utf-8')
        for api in ('export function confirmDialog', 'export function confirmDanger', 'settleConfirm'):
            self.assertIn(api, text, f'确认弹窗接口缺失 {api}')
class GallerySelectionContractTests(unittest.TestCase):
    """选择模式防再丢：关键控件/接线/删除确认新接口。"""

    def setUp(self):
        # 批次 1 Vue 化：DOM 契约在 SelBar.vue、接线在 store.ts / ImageGrid.vue、样式在 gallery.css
        src = ROOT / 'frontend' / 'src'
        self.gallery = (
            (src / 'components' / 'gallery' / 'SelBar.vue').read_text(encoding='utf-8')
            + (src / 'components' / 'gallery' / 'ImageGrid.vue').read_text(encoding='utf-8')
            + (src / 'gallery' / 'store.ts').read_text(encoding='utf-8')
            + (src / 'styles' / 'gallery.css').read_text(encoding='utf-8')
        )

    def test_selection_dom_controls_present(self):
        for token in ('id="selToggle"', 'id="selDelete"', 'id="selActions"', 'id="selBar"',
                      'id="selTag"', 'id="selDelTag"', 'id="selCancel"', 'id="selCount"'):
            self.assertIn(token, self.gallery, f'缺少选择模式控件 {token}')

    def test_selection_js_wiring_present(self):
        for token in ('function setSelMode', 'function toggleSel', 'const selCountText = computed',
                      '@click="store.deleteSelected()"', 'function onPointerDown', 'batchFavorite'):
            self.assertIn(token, self.gallery, f'缺少选择模式接线 {token}')

    def test_delete_confirm_uses_the_danger_dialog(self):
        self.assertIn('await confirmDialog(', self.gallery)
        self.assertIn('{ danger: true }', self.gallery)

    def test_backend_batch_delete_route_present(self):
        webapi = (ROOT / 'app' / 'webapi.py').read_text(encoding='utf-8')
        for token in ('"/api/gallery/delete"', '"/api/gallery/tags"', '"/api/gallery/favorite"'):
            self.assertIn(token, webapi, f'后端接口缺失 {token}')

    def test_mobile_selection_bottom_padding_restored(self):
        self.assertIn('@media(max-width:640px){body.sel-mode .shell{padding-bottom:216px}}', self.gallery)


class SimilarDockCompactTests(unittest.TestCase):
    """操作坞瘦身契约（Vue 版）：紧凑横条（radius-lg 令牌、idle 弱化）。"""

    def setUp(self):
        src = ROOT / 'frontend' / 'src'
        self.html = (
            (src / 'pages' / 'admin' / 'SimilarPage.vue').read_text(encoding='utf-8')
            + (src / 'styles' / 'review.css').read_text(encoding='utf-8')
        )
        self.js = self.html

    def test_dock_uses_lg_radius_token_not_pill(self):
        dock_css = self.html.split('.sim-actionbar {', 1)[1].split('}', 1)[0]
        self.assertIn('border-radius:var(--radius-lg)', dock_css)
        self.assertNotIn('radius-pill', dock_css)

    def test_dock_idle_dim_and_pointer_pass(self):
        self.assertIn('.sim-actionbar.idle { opacity:.55; pointer-events:none; }', self.html)

    def test_progress_texts_compact(self):
        page = (ROOT / 'frontend' / 'src' / 'pages' / 'admin' / 'SimilarPage.vue').read_text(encoding='utf-8')
        self.assertIn('const activeText = computed', page)
        self.assertIn('未选中候选组', page)
        self.assertIn(':class="{ idle: activeIdx < 0 }"', page)

    def test_full_explanation_moved_to_title(self):
        page = (ROOT / 'frontend' / 'src' / 'pages' / 'admin' / 'SimilarPage.vue').read_text(encoding='utf-8')
        self.assertIn('title="悬停或点按候选卡片选择当前组', page)
        self.assertNotIn('未选中候选组（悬停/点按候选后可用', page)

    def test_main_padding_bottom_tightened(self):
        self.assertIn('padding-bottom: 98px;', self.html)
        self.assertNotIn('padding-bottom: 112px;', self.html)

    def test_dialog_component_loaded_on_every_console_shell(self):
        """批次 2：控制台壳（AdminLayout.vue）挂载 UiConfirm；页面用 confirmDialog/confirmDanger。"""
        layout = (ROOT / 'frontend' / 'src' / 'layouts' / 'AdminLayout.vue').read_text(encoding='utf-8')
        self.assertIn('<UiConfirm />', layout)
        self.assertIn("import UiConfirm from '../components/ui/UiConfirm.vue'", layout)
        # 有确认调用的页面必须走 useConfirm（SimilarPage 的决策可逆、不弹确认，故不在列）
        for name in ('TrashPage.vue', 'CategoriesPage.vue', 'DashboardPage.vue',
                     'JunkPage.vue', 'AiClassifyPage.vue'):
            page = (ROOT / 'frontend' / 'src' / 'pages' / 'admin' / name).read_text(encoding='utf-8')
            self.assertIn('useConfirm', page, f'{name} 没有走统一确认弹窗')

    def test_public_pages_confirm_through_the_vue_component(self):
        gallery = (ROOT / 'frontend' / 'src' / 'pages' / 'GalleryPage.vue').read_text(encoding='utf-8')
        self.assertIn("import UiConfirm from '../components/ui/UiConfirm.vue'", gallery)
        self.assertIn('<UiConfirm />', gallery)
        confirm = (ROOT / 'frontend' / 'src' / 'components' / 'ui' / 'UiConfirm.vue').read_text(encoding='utf-8')
        self.assertIn('role="dialog"', confirm)
        self.assertIn('aria-modal="true"', confirm)

    def test_legacy_dialog_script_is_gone(self):
        """旧 ui-dialog.js / ui-http.js 已随控制台 Vue 化下线（组件化后不需要独立脚本）。"""
        for name in ('ui-dialog.js', 'ui-http.js'):
            self.assertFalse((ROOT / 'app' / 'static' / name).exists(), f'app/static/{name} 还在')




class SimilarCurrentGroupFeedbackTests(unittest.TestCase):
    """L5/L6：「当前候选组」必须在页面上看得见，且刷新不得并发重入（Vue 版）。"""

    def setUp(self):
        src = ROOT / 'frontend' / 'src'
        self.page = (src / 'pages' / 'admin' / 'SimilarPage.vue').read_text(encoding='utf-8')
        self.css = (src / 'styles' / 'review.css').read_text(encoding='utf-8')

    def test_set_hover_marks_the_card_and_clears_siblings(self):
        self.assertIn('function setHover(item: SimilarItem)', self.page)
        self.assertIn('hoverId.value = idOf(item)', self.page)
        self.assertIn('is-active', self.page, '当前组应挂 is-active 类')

    def test_is_active_has_a_visible_style(self):
        rule = self.css.split('article.sim-item.is-active {', 1)[1].split('}', 1)[0]
        self.assertIn('var(--accent', rule)

    def test_progress_line_is_announced(self):
        self.assertIn('id="sim-progress" aria-live="polite"', self.page)

    def test_reload_is_guarded_and_disabled_while_running(self):
        self.assertIn('if (busy.value) return', self.page)
        self.assertIn(':disabled="loading || busy"', self.page)
        self.assertIn('busy.value = false', self.page)


class MobileInspectionGuardTests(unittest.TestCase):
    """批四巡检销账守卫：图库 header 选择器污染、推理卡回退行可见性。"""

    def test_gallery_header_selector_scoped_to_sticky(self):
        """裸 header{} 会把 ui-topbar 污染成卡片盒（390 档 8px 横向溢出来源）。"""
        import re as _re
        # 批次 1：样式在 frontend/src/styles/gallery.css
        gallery = (ROOT / 'frontend' / 'src' / 'styles' / 'gallery.css').read_text(encoding='utf-8')
        self.assertIn('.gallery-sticky header{display:flex', gallery)
        # 不得存在未加 .gallery-sticky 前缀的 header{ 规则
        self.assertEqual(_re.findall(r'(?<!sticky )header\{', gallery), [])

    def test_inference_card_fallback_wraps_not_ellipsized(self):
        admin_css = (ROOT / "frontend" / "src" / "styles" / "admin.css").read_text(encoding='utf-8')
        self.assertIn('.cards article[data-metric="inference_backend"] small', admin_css)
        self.assertIn('-webkit-line-clamp:2', admin_css)

    def test_inference_card_short_text_and_title(self):
        page = (ROOT / 'frontend' / 'src' / 'pages' / 'admin' / 'DashboardPage.vue').read_text(encoding='utf-8')
        self.assertIn('GPU 回退 ${fbCount} 次 · CLIP·NudeNet · OCR：CPU', page)
        self.assertIn(':title="inference.title"', page)


if __name__ == '__main__':
    unittest.main()
