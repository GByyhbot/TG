# -*- coding: utf-8 -*-
"""灯箱与登录页的动态无障碍语义（frontend.md M26 / M25，Vue 版）。

钉死：灯箱打开时必须把「第几张 / 尺寸」写进 alt 与 aria-label，关闭时清空；
登录页页签有 tablist/tab/tabpanel 语义与键盘切换，状态消息是 aria-live 区域。

批次 2：控制台/登录页 Vue 化后，旧 `render_junk_page` / `login_html.py` /
`admin-junk.js` / `tg-login.js` 均已下线，语义断言改钉在 JunkPage.vue / TgLogin.vue。
"""

import re
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / 'frontend' / 'src'
# 图库已 Vue 化（批次 1）：灯箱语义在组件的 computed 里
LIGHTBOX = (_SRC / 'components' / 'gallery' / 'Lightbox.vue').read_text(encoding='utf-8')
STORE = (_SRC / 'gallery' / 'store.ts').read_text(encoding='utf-8')
# 批次 2：垃圾图大图灯箱、TG 登录页的语义在对应 Vue 页面
JUNK_PAGE = (_SRC / 'pages' / 'admin' / 'JunkPage.vue').read_text(encoding='utf-8')
TG_LOGIN = (_SRC / 'pages' / 'TgLogin.vue').read_text(encoding='utf-8')


class GalleryLightboxA11yTests(unittest.TestCase):
    def test_open_sets_dynamic_alt_and_dialog_label(self):
        alt = re.search(r"const alt = computed\(\(\) =>([\s\S]*?)\n\)", LIGHTBOX).group(1)
        self.assertIn("item.value.filename || item.value.file_path || '图片'", alt)
        self.assertIn("item.value.width || '?'", alt)
        self.assertIn("item.value.height || '?'", alt)
        self.assertIn(':alt="alt"', LIGHTBOX)
        self.assertIn(
            "const ariaLabel = computed(() => `图片查看：第 ${index.value + 1} / ${total.value} 张`)",
            LIGHTBOX)
        self.assertIn(':aria-label="ariaLabel"', LIGHTBOX)

    def test_close_clears_alt(self):
        # 关闭时 lightboxIdx 归 -1 → item 为 null → alt / src 计算属性回落空串
        self.assertIn("lightboxIdx.value = -1", STORE)
        alt = re.search(r"const alt = computed\(\(\) =>([\s\S]*?)\n\)", LIGHTBOX).group(1)
        self.assertIn(": ''", alt, "关闭后 alt 必须清空（否则读屏会念上一张）")
        self.assertIn(
            "const src = computed(() => (open.value ? mediaUrl(item.value?.url || '') : ''))",
            LIGHTBOX)


class JunkLightboxA11yTests(unittest.TestCase):
    def test_page_carries_no_inline_script(self):
        self.assertNotIn("<script>", JUNK_PAGE)
        self.assertIn('type="module"', (_ROOT / 'frontend' / 'admin.html').read_text(encoding='utf-8'))

    def test_open_sets_dynamic_alt_and_dialog_label(self):
        self.assertIn("疑似垃圾图：${curPhoto.alt}", JUNK_PAGE)
        self.assertIn("疑似垃圾图 第 ${cur + 1} / ${n} 张", JUNK_PAGE)
        self.assertIn("垃圾图大图查看：第 ${cur + 1} / ${n} 张", JUNK_PAGE)
        self.assertIn(':aria-label="lightbox.label"', JUNK_PAGE)

    def test_thumbs_alternative_text_is_collected(self):
        self.assertIn("items.value.map((it) => ({ photo: it.thumb, alt: it.rel || '' }))", JUNK_PAGE)
        self.assertIn("items.value.findIndex((it) => it.id === item.id)", JUNK_PAGE)

    def test_close_clears_alt(self):
        self.assertIn("lightbox.photo = ''\n  lightbox.alt = ''", JUNK_PAGE)


class LoginTabSemanticsTests(unittest.TestCase):
    def test_tablist_and_tabs_have_roles(self):
        self.assertIn('role="tablist"', TG_LOGIN)
        self.assertIn('id="tabQr"', TG_LOGIN)
        self.assertIn('aria-controls="panelQr"', TG_LOGIN)
        self.assertIn('id="tabPhone"', TG_LOGIN)
        self.assertIn('aria-controls="panelPhone"', TG_LOGIN)
        self.assertIn(":aria-selected=\"tab === 'qr' ? 'true' : 'false'\"", TG_LOGIN)
        self.assertIn(":tabindex=\"tab === 'qr' ? 0 : -1\"", TG_LOGIN)

    def test_panels_are_tabpanels_with_back_reference(self):
        self.assertIn('id="panelQr"', TG_LOGIN)
        self.assertIn('aria-labelledby="tabQr"', TG_LOGIN)
        self.assertIn('id="panelPhone"', TG_LOGIN)
        self.assertIn('aria-labelledby="tabPhone"', TG_LOGIN)
        self.assertIn(':hidden="tab !== \'phone\'"', TG_LOGIN)

    def test_switch_tab_syncs_state_and_hidden(self):
        src = re.search(r"function switchTab\([\s\S]*?\n\}", TG_LOGIN).group(0)
        self.assertIn("tab.value = to", src)
        self.assertIn("phoneRef.value?.focus()", src)

    def test_tablist_supports_arrow_keys(self):
        self.assertNotIn('onkeydown=', TG_LOGIN)
        self.assertIn('@keydown="onTabKeys"', TG_LOGIN)
        src = re.search(r"function onTabKeys\([\s\S]*?\n\}", TG_LOGIN).group(0)
        for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
            self.assertIn(key, src)
        self.assertIn("switchTab(to, true)", src)
        self.assertIn("document.getElementById(to === 'qr' ? 'tabQr' : 'tabPhone')?.focus()", src)


class LoginLiveRegionTests(unittest.TestCase):
    def test_message_containers_are_live_regions(self):
        for msg_id in ("globalMsg", "qrStatus", "phoneHint"):
            self.assertIn(f'id="{msg_id}"', TG_LOGIN)
        # 三个消息区都按紧急度切换 role / aria-live
        self.assertEqual(3, TG_LOGIN.count(":role="), "消息区应各自绑定 role")
        self.assertEqual(3, TG_LOGIN.count(":aria-live="), "消息区应各自绑定 aria-live")

    def test_errors_promote_the_region_to_alert(self):
        for setter in ("setMsg", "setQrStatus", "setPhoneHint"):
            src = re.search(r"function %s\([\s\S]*?\n\}" % setter, TG_LOGIN)
            self.assertIsNotNone(src, f"缺 {setter}")
            self.assertIn("kind === 'error'", src.group(0), f"{setter} 未按错误态提升")
        self.assertIn("msgUrgent ? 'alert' : 'status'", TG_LOGIN)
        self.assertIn("msgUrgent ? 'assertive' : 'polite'", TG_LOGIN)

    def test_phone_input_is_autofocus_and_gets_focus_on_tab(self):
        self.assertIn('id="phoneInput"', TG_LOGIN)
        self.assertIn('placeholder="+86 13800138000"', TG_LOGIN)
        self.assertIn(':autofocus="tab === \'phone\'"', TG_LOGIN)
        self.assertIn("phoneRef.value?.focus()", TG_LOGIN)


if __name__ == "__main__":
    unittest.main()
