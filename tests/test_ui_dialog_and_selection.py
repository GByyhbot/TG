# -*- coding: utf-8 -*-
"""操作坞/统一弹窗/图库选择模式护栏（2026-11-22 批）。

1) 全站页面脚本不得出现原生 confirm/alert/prompt（ui-dialog.js 组件自身除外，
   且组件内部也不许调用原生弹窗）；
2) 统一弹窗组件契约：uiAlert/uiConfirm/uiPrompt 全局接口存在；
3) 图库选择模式契约：关键控件、接线与删除确认新接口在位（防再丢）。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 参与扫描的「页面脚本」来源：静态 JS/HTML + 内联脚本的 Python 源
DIALOG_SOURCES = [
    ROOT / 'app' / 'static' / 'similar.js',
    ROOT / 'app' / 'static' / 'admin.js',
    ROOT / 'app' / 'static' / 'admin-theme.js',
    ROOT / 'app' / 'static' / 'similar.html',
    ROOT / 'app' / 'static' / 'trash.html',
    ROOT / 'app' / 'gallery_html.py',
    ROOT / 'app' / 'index_html.py',
    ROOT / 'app' / 'login_html.py',
    ROOT / 'app' / 'admin_web.py',
    ROOT / 'app' / 'admin.py',
]
DIALOG_COMPONENT = ROOT / 'app' / 'static' / 'ui-dialog.js'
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
        text = DIALOG_COMPONENT.read_text(encoding='utf-8')
        self.assertEqual(NATIVE_RE.findall(text), [])

    def test_dialog_component_exposes_promise_api(self):
        text = DIALOG_COMPONENT.read_text(encoding='utf-8')
        for api in ('window.uiAlert', 'window.uiConfirm', 'window.uiPrompt',
                    'window.uiConfirmSubmit', 'window.uiConfirmClick'):
            self.assertIn(api, text)


class GallerySelectionContractTests(unittest.TestCase):
    """选择模式防再丢：关键控件/接线/删除确认新接口。"""

    def setUp(self):
        self.gallery = (ROOT / 'app' / 'gallery_html.py').read_text(encoding='utf-8')

    def test_selection_dom_controls_present(self):
        for token in ('id="selToggle"', 'id="selDelete"', 'id="selActions"', 'id="selBar"',
                      'id="selTag"', 'id="selDelTag"', 'id="selCancel"', 'id="selCount"'):
            self.assertIn(token, self.gallery, f'缺少选择模式控件 {token}')

    def test_selection_js_wiring_present(self):
        for token in ('function setSelMode', 'function toggleSel', 'function updateSelCount',
                      "if(selDelete)selDelete.addEventListener", 'function gridPDown', 'batchFavorite'):
            self.assertIn(token, self.gallery, f'缺少选择模式接线 {token}')

    def test_delete_confirm_uses_ui_dialog(self):
        self.assertIn('await uiConfirm', self.gallery)
        self.assertIn('{danger:true}', self.gallery)

    def test_backend_batch_delete_route_present(self):
        webapi = (ROOT / 'app' / 'webapi.py').read_text(encoding='utf-8')
        for token in ('"/api/gallery/delete"', '"/api/gallery/tags"', '"/api/gallery/favorite"'):
            self.assertIn(token, webapi, f'后端接口缺失 {token}')

    def test_mobile_selection_bottom_padding_restored(self):
        self.assertIn('@media(max-width:640px){body.sel-mode .shell{padding-bottom:216px}}', self.gallery)


class SimilarDockCompactTests(unittest.TestCase):
    """操作坞瘦身契约：紧凑横条（radius-lg 令牌、≤60px 组件高、idle 弱化）。"""

    def setUp(self):
        self.html = (ROOT / 'app' / 'static' / 'similar.html').read_text(encoding='utf-8')
        self.js = (ROOT / 'app' / 'static' / 'similar.js').read_text(encoding='utf-8')

    def test_dock_uses_lg_radius_token_not_pill(self):
        dock_css = self.html.split('.sim-actionbar {', 1)[1].split('}', 1)[0]
        self.assertIn('border-radius:var(--radius-lg)', dock_css)
        self.assertNotIn('radius-pill', dock_css)

    def test_dock_idle_dim_and_pointer_pass(self):
        self.assertIn('.sim-actionbar.idle { opacity:.55; pointer-events:none; }', self.html)

    def test_progress_texts_compact(self):
        self.assertIn("el('sim-active').textContent=active?`第 ${idx+1} / ${list.length} 组`:'未选中候选组 · ←/→ 切换'", self.js)
        self.assertIn("dock.classList.toggle('idle',!active)", self.js)

    def test_full_explanation_moved_to_title(self):
        self.assertIn('title="悬停或点按候选卡片选择当前组', self.html)
        self.assertNotIn('未选中候选组（悬停/点按候选后可用', self.html)

    def test_main_padding_bottom_tightened(self):
        self.assertIn('padding-bottom: 98px;', self.html)
        self.assertNotIn('padding-bottom: 112px;', self.html)

    def test_dialog_script_loaded_on_pages_with_call_sites(self):
        for name in ('similar.html', 'trash.html'):
            page = (ROOT / 'app' / 'static' / name).read_text(encoding='utf-8')
            self.assertIn('<script src="/ui-dialog.js"></script>', page)
        for src in ('app/gallery_html.py', 'app/index_html.py', 'app/admin.py'):
            text = (ROOT / src).read_text(encoding='utf-8')
            self.assertIn('<script src="/ui-dialog.js"></script>', text)




class MobileInspectionGuardTests(unittest.TestCase):
    """批四巡检销账守卫：图库 header 选择器污染、推理卡回退行可见性。"""

    def test_gallery_header_selector_scoped_to_sticky(self):
        """裸 header{} 会把 ui-topbar 污染成卡片盒（390 档 8px 横向溢出来源）。"""
        import re as _re
        gallery = (ROOT / 'app' / 'gallery_html.py').read_text(encoding='utf-8')
        self.assertIn('.gallery-sticky header{display:flex', gallery)
        # 不得存在未加 .gallery-sticky 前缀的 header{ 规则
        self.assertEqual(_re.findall(r'(?<!sticky )header\{', gallery), [])

    def test_inference_card_fallback_wraps_not_ellipsized(self):
        admin_css = (ROOT / 'app' / 'static' / 'admin.css').read_text(encoding='utf-8')
        self.assertIn('.cards article[data-metric="inference_backend"] small', admin_css)
        self.assertIn('-webkit-line-clamp:2', admin_css)

    def test_inference_card_short_text_and_title(self):
        admin = (ROOT / 'app' / 'admin.py').read_text(encoding='utf-8-sig')
        self.assertIn("'GPU 回退 %d 次 · CLIP·NudeNet · OCR：CPU' % _fb", admin)
        self.assertIn('<small title="{inference_title}">', admin)


if __name__ == '__main__':
    unittest.main()
