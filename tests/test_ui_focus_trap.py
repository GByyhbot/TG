"""弹层焦点陷阱（frontend.md H7）。

`aria-modal="true"` 只是声明：没有 Tab 循环与背景 inert 时，键盘用户会游走到遮罩下的页面。
本文件钉死「陷阱在哪装、在哪解」，以及「弹层必须在 `<main>` 之外」这一前提
（inert 会连累子树，弹层写在 main 内就会被自己屏蔽）。

图库 / 门户 Vue 化（批次 1）后，图库侧的陷阱从 `app/static/gallery.js` 换成
`frontend/src/composables/useFocusTrap.ts` + 三个弹层组件；控制台那套（ui-dialog.js /
admin.js / admin-junk.js）原样保留，两套必须同口径。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 批次 2：控制台 Vue 化，旧的 ui-dialog.js / admin.js / admin-junk.js 已下线；
# 控制台侧的陷阱调用改钉在 UiConfirm.vue / CategoriesPage.vue（picker）/ JunkPage.vue（大图灯箱）。
FRONTEND_SRC = ROOT / "frontend" / "src"
CATEGORIES = (FRONTEND_SRC / "pages" / "admin" / "CategoriesPage.vue").read_text(encoding="utf-8")
JUNK_PAGE = (FRONTEND_SRC / "pages" / "admin" / "JunkPage.vue").read_text(encoding="utf-8")

# 图库侧（Vue）：陷阱实现 + 三个装/解点
TRAP_TS = (ROOT / "frontend" / "src" / "composables" / "useFocusTrap.ts").read_text(encoding="utf-8")
LIGHTBOX = (ROOT / "frontend" / "src" / "components" / "gallery" / "Lightbox.vue").read_text(encoding="utf-8")
TAG_MODAL = (ROOT / "frontend" / "src" / "components" / "gallery" / "TagModal.vue").read_text(encoding="utf-8")
UI_CONFIRM = (ROOT / "frontend" / "src" / "components" / "ui" / "UiConfirm.vue").read_text(encoding="utf-8")
GALLERY_PAGE = (ROOT / "frontend" / "src" / "pages" / "GalleryPage.vue").read_text(encoding="utf-8")


class VueTrapImplementationTests(unittest.TestCase):
    """frontend/src/composables/useFocusTrap.ts 是唯一的焦点陷阱实现（旧 ui-dialog.js 已下线）。"""

    def test_tab_cycles_inside_the_container(self):
        self.assertIn("if (event.key !== 'Tab') return", TRAP_TS)
        self.assertIn("container.querySelectorAll<HTMLElement>(FOCUSABLE)", TRAP_TS)
        self.assertIn("event.shiftKey && (active === first || outside)", TRAP_TS)
        self.assertIn("!event.shiftKey && (active === last || outside)", TRAP_TS)

    def test_background_main_goes_inert(self):
        self.assertIn("document.getElementById('main-content') || document.querySelector('main')", TRAP_TS)
        self.assertIn("if (shell && !wasInert) shell.setAttribute('inert', '')", TRAP_TS)

    def test_release_is_idempotent_and_restores_focus(self):
        self.assertIn("if (released) return", TRAP_TS)
        self.assertIn("released = true", TRAP_TS)
        self.assertIn("container.removeEventListener('keydown', onKey)", TRAP_TS)
        self.assertIn("if (shell && !wasInert) shell.removeAttribute('inert')", TRAP_TS)
        self.assertIn("opts.restore !== false && lastFocused", TRAP_TS)

    def test_nested_traps_do_not_clear_inert_early(self):
        self.assertIn("const wasInert = !shell || shell.hasAttribute('inert')", TRAP_TS)


class DialogWiringTests(unittest.TestCase):
    def test_unified_dialog_installs_and_releases(self):
        self.assertIn("trapFocus(cardRef.value, { restore: false })", UI_CONFIRM)
        self.assertIn("release()", UI_CONFIRM)

    def test_channel_picker_installs_and_releases(self):
        self.assertIn("trapFocus(pickerPanelRef.value, { restore: false })", CATEGORIES)
        self.assertIn("releasePickerTrap()", CATEGORIES)

    def test_gallery_lightbox_and_tag_modal(self):
        # 灯箱 / 标签弹窗自己归还焦点，所以 restore:false
        self.assertIn("trapFocus(rootRef.value, { restore: false })", LIGHTBOX)
        self.assertIn("trapFocus(boxRef.value, { restore: false })", TAG_MODAL)
        for src in (LIGHTBOX, TAG_MODAL):
            self.assertIn("release()", src, "关闭时必须解绑陷阱并恢复 inert")
            self.assertIn("release = null", src)

    def test_gallery_confirm_dialog_traps_too(self):
        self.assertIn("trapFocus(cardRef.value, { restore: false })", UI_CONFIRM)
        self.assertIn("release()", UI_CONFIRM)

    def test_junk_lightbox_installs_trap_and_returns_focus(self):
        self.assertIn("trapFocus(lightboxBoxRef.value, { restore: false })", JUNK_PAGE)
        self.assertIn("lightboxCloseRef.value?.focus()", JUNK_PAGE)
        self.assertIn("lightboxTrap()", JUNK_PAGE)


class DialogMountPointTests(unittest.TestCase):
    """陷阱依赖 inert，弹层必须在 <main> 之外（控制台：Teleport 到 body 或写在 main 之外）。"""

    def test_control_overlays_leave_main(self):
        # 分类页选择器 Teleport 到 body（Vue 渲染在 <main> 之外）
        self.assertIn('<Teleport to="body">', CATEGORIES)
        self.assertIn('class="picker-panel ui-form"', CATEGORIES)
        # 垃圾图大图灯箱在 JunkPage 模板的 <main> 之外吗？页面根是 <div class="junk-page">，
        # 灯箱是根节点之后的兄弟（与页面容器同级），不在 <main> 子树内。
        root_open = JUNK_PAGE.index('<div class="junk-page">')
        lightbox_at = JUNK_PAGE.index('class="junk-lightbox"')
        self.assertLess(root_open, lightbox_at, "大图灯箱必须写在 junk-page 容器之外")

    def test_admin_layout_overlays_sit_outside_router_view_main(self):
        layout = (FRONTEND_SRC / "layouts" / "AdminLayout.vue").read_text(encoding="utf-8")
        main = re.search(r"<main\b[^>]*>[\s\S]*?</main>", layout)
        self.assertIsNotNone(main, "AdminLayout.vue 里找不到 <main>")
        for tag in ("<UiToast", "<UiConfirm"):
            self.assertIn(tag, layout, f"控制台壳没有挂载 {tag}")
            self.assertNotIn(tag, main.group(0), f"{tag} 写进了 <main>：inert 会把它自己屏蔽掉")

    def test_gallery_overlays_are_mounted_outside_main(self):
        """Vue 组件就地渲染（没有 teleport），所以必须写在 <main> 之外。"""
        template = re.search(r"<template>([\s\S]*)</template>", GALLERY_PAGE)
        self.assertIsNotNone(template, "GalleryPage.vue 里找不到 <template>")
        markup = template.group(1)
        main = re.search(r"<main\b[^>]*>[\s\S]*?</main>", markup)
        self.assertIsNotNone(main, "GalleryPage.vue 的模板里找不到 <main>…</main>")
        for tag in ("<Lightbox", "<TagModal", "<UiToast", "<UiConfirm"):
            self.assertIn(tag, markup, f"图库页没有挂载 {tag}")
            self.assertNotIn(tag, main.group(0), f"{tag} 写进了 <main>：inert 会把它自己屏蔽掉")


if __name__ == "__main__":
    unittest.main()
