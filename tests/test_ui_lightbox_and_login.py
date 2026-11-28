"""灯箱与登录页的动态无障碍语义（frontend.md M26 / M25）。

钉死：灯箱打开时必须把「第几张 / 尺寸」写进 alt 与 aria-label，关闭时清空；
登录页页签有 tablist/tab/tabpanel 语义与键盘切换，状态消息是 aria-live 区域。
"""

import re
import unittest
from pathlib import Path

from app.admin import render_junk_page
from app.login_html import LOGIN_HTML

# Phase 2 资产外移：JS 契约改读 static/ 下的对应文件
_STATIC = Path(__file__).resolve().parent.parent / 'app' / 'static'
GALLERY_JS = (_STATIC / 'gallery.js').read_text(encoding='utf-8')
TG_LOGIN_JS = (_STATIC / 'tg-login.js').read_text(encoding='utf-8')


class GalleryLightboxA11yTests(unittest.TestCase):
    def test_open_sets_dynamic_alt_and_dialog_label(self):
        src = re.search(r"function openLightbox\(idx\)\{(.*)", GALLERY_JS).group(1)
        self.assertIn("lbImg.alt=(item.filename||item.file_path||'图片')", src)
        self.assertIn("(item.width||'?')+'×'+(item.height||'?')", src)
        self.assertIn("lb.setAttribute('aria-label','图片查看：第 '", src)
        self.assertIn("'+allItems.length+' 张')", src)

    def test_close_clears_alt(self):
        src = re.search(r"function closeLightbox\(\)\{(.*)", GALLERY_JS).group(1)
        self.assertIn("lbImg.src='';lbImg.alt=''", src)


class JunkLightboxA11yTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # M11：灯箱 JS 从 admin.py 的 f-string 外移成 `app/static/admin-junk.js`，
        # 语义断言跟着换来源——文案仍只有一处。
        cls.js = (Path(__file__).resolve().parent.parent / "app" / "static" / "admin-junk.js").read_text(encoding="utf-8")
        cls.page = render_junk_page("csrf")

    def test_page_carries_no_inline_script(self):
        self.assertNotIn("<script>", self.page)
        self.assertIn('/admin-junk.js?v=', self.page)

    def test_open_sets_dynamic_alt_and_dialog_label(self):
        self.assertIn("img.alt=srcs[cur].alt?('疑似垃圾图：'+srcs[cur].alt)", self.js)
        self.assertIn("(cur+1)+' / '+srcs.length+' 张'", self.js)
        self.assertIn("box.setAttribute('aria-label','垃圾图大图查看：第 '", self.js)

    def test_thumbs_alternative_text_is_collected(self):
        self.assertIn("return {src:im.src,alt:im.alt||''}", self.js)
        self.assertIn("srcs.findIndex(function(o){return o.src===im.src;})", self.js)

    def test_close_clears_alt(self):
        self.assertIn("box.hidden=true;img.src='';img.alt=''", self.js)


class LoginTabSemanticsTests(unittest.TestCase):
    def test_tablist_and_tabs_have_roles(self):
        self.assertIn('role="tablist"', LOGIN_HTML)
        self.assertIn('role="tab" id="tabQr" aria-selected="true" aria-controls="panelQr"', LOGIN_HTML)
        self.assertIn('role="tab" id="tabPhone" aria-selected="false" aria-controls="panelPhone" tabindex="-1"', LOGIN_HTML)

    def test_panels_are_tabpanels_with_back_reference(self):
        self.assertIn('role="tabpanel" id="panelQr" aria-labelledby="tabQr"', LOGIN_HTML)
        self.assertIn('role="tabpanel" id="panelPhone" aria-labelledby="tabPhone" hidden', LOGIN_HTML)

    def test_switch_tab_syncs_state_and_hidden(self):
        src = re.search(r"function switchTab\([\s\S]*?\nfunction ", TG_LOGIN_JS).group(0)
        self.assertIn("tab.setAttribute('aria-selected',String(on))", src)
        self.assertIn("tab.tabIndex=on?0:-1", src)
        self.assertIn("pane.hidden=!on", src)

    def test_tablist_supports_arrow_keys(self):
        # Phase 2：inline onkeydown 摘除，键盘导航改由 tg-login.js 的 keydown 监听接管
        self.assertNotIn('onkeydown=', LOGIN_HTML)
        self.assertIn("if(_tabs)_tabs.addEventListener('keydown',function(e){tabKeys(e);})", TG_LOGIN_JS)
        src = re.search(r"function tabKeys\(e\)\{([\s\S]*?)\n", TG_LOGIN_JS).group(1)
        for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
            self.assertIn(key, src)
        self.assertIn("switchTab(to,true)", src)
        self.assertIn("document.getElementById(to==='qr'?'tabQr':'tabPhone').focus()", src)


class LoginLiveRegionTests(unittest.TestCase):
    def test_message_containers_are_live_regions(self):
        for msg_id in ("globalMsg", "qrStatus", "phoneHint"):
            self.assertIn(f'id="{msg_id}" role="status" aria-live="polite"', LOGIN_HTML)

    def test_errors_promote_the_region_to_alert(self):
        src = re.search(r"function live\(id,t,k\)\{([\s\S]*?)\n", TG_LOGIN_JS).group(1)
        self.assertIn("var urgent=k==='error'", src)
        self.assertIn("'alert':'status'", src)
        self.assertIn("'assertive':'polite'", src)
        for setter in ("setMsg", "setQrStatus", "setPhoneHint"):
            self.assertIn(f"function {setter}(t,k){{live('", TG_LOGIN_JS)

    def test_phone_input_is_autofocus_and_gets_focus_on_tab(self):
        self.assertIn('id="phoneInput" placeholder="+86 13800138000" autofocus', LOGIN_HTML)
        src = re.search(r"function switchTab\([\s\S]*?\nfunction ", TG_LOGIN_JS).group(0)
        self.assertIn("if(!qr&&!keepTabFocus)document.getElementById('phoneInput').focus()", src)


if __name__ == "__main__":
    unittest.main()
