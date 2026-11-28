"""弹层焦点陷阱（frontend.md H7）。

`aria-modal="true"` 只是声明：没有 Tab 循环与背景 inert 时，键盘用户会游走到遮罩下的页面。
本文件钉死「陷阱在哪装、在哪解」，以及「弹层必须在 `<main>` 之外」这一前提
（inert 会连累子树，弹层写在 main 内就会被自己屏蔽）。
"""

import re
import unittest
from pathlib import Path

import app.gallery_html as gallery_mod

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
DIALOG_JS = (STATIC_DIR / "ui-dialog.js").read_text(encoding="utf-8")
ADMIN_JS = (STATIC_DIR / "admin.js").read_text(encoding="utf-8")
# Phase 2 资产外移：灯箱/标签弹窗接线在 gallery.js
GALLERY = (Path(gallery_mod.__file__).parent / "static" / "gallery.js").read_text(encoding="utf-8")
# M11：垃圾图灯箱的 JS 已从 admin.py 的 f-string 搬进静态文件，这里跟着换来源。
ADMIN_JUNK = (STATIC_DIR / "admin-junk.js").read_text(encoding="utf-8")


class TrapImplementationTests(unittest.TestCase):
    def test_ui_dialog_exposes_generic_trap(self):
        self.assertIn("window.uiTrapFocus = function (container, opts)", DIALOG_JS)
        self.assertIn("e.key !== 'Tab'", DIALOG_JS)
        self.assertIn("shell.setAttribute('inert', '')", DIALOG_JS)
        self.assertIn("shell.removeAttribute('inert')", DIALOG_JS)

    def test_trap_uses_main_content_shell(self):
        self.assertIn("document.getElementById('main-content') || document.querySelector('main')", DIALOG_JS)

    def test_release_is_idempotent_and_restores_focus(self):
        body = re.search(r"return function release\(\) \{([\s\S]*?)\n    \};", DIALOG_JS).group(1)
        self.assertIn("if (released) return;", body)
        self.assertIn("released = true;", body)
        self.assertIn("container.removeEventListener('keydown', onKey)", body)
        self.assertIn("lastFocused.focus()", body)

    def test_nested_traps_do_not_clear_inert_early(self):
        # 内层弹层打开时 main 已 inert，release 不得把它提前放开
        self.assertIn("const wasInert = !shell || shell.hasAttribute('inert');", DIALOG_JS)
        self.assertIn("if (shell && !wasInert) shell.removeAttribute('inert');", DIALOG_JS)


class DialogWiringTests(unittest.TestCase):
    def test_unified_dialog_installs_and_releases(self):
        self.assertIn("activeTrap = window.uiTrapFocus(root.querySelector('.ui-dialog-card')", DIALOG_JS)
        self.assertEqual(DIALOG_JS.count("if (activeTrap) { activeTrap(); activeTrap = null; }"), 2)

    def test_channel_picker_installs_and_releases(self):
        self.assertIn("o._trap = window.uiTrapFocus(o.querySelector('.picker-panel')", ADMIN_JS)
        self.assertIn("if (o._trap) { o._trap(); o._trap = null; }", ADMIN_JS)

    def test_gallery_lightbox_and_tag_modal(self):
        self.assertIn("lb._trap=window.uiTrapFocus(lb,{restore:false})", GALLERY)
        self.assertIn("if(lb._trap){lb._trap();lb._trap=null;}", GALLERY)
        self.assertEqual(
            GALLERY.count("_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box')"), 3)
        self.assertIn("if(_tagModalEl._trap){_tagModalEl._trap();_tagModalEl._trap=null;}", GALLERY)

    def test_junk_lightbox_moves_and_returns_focus(self):
        self.assertIn("if(!trap)trap=window.uiTrapFocus(box,{restore:false})", ADMIN_JUNK)
        self.assertIn("box.querySelector('.jl-close').focus()", ADMIN_JUNK)
        self.assertIn("if(trap){trap();trap=null;}", ADMIN_JUNK)
        self.assertIn("origin=check&&check.offsetParent?check:im;", ADMIN_JUNK)


class DialogMountPointTests(unittest.TestCase):
    """陷阱依赖 inert，弹层必须在 <main> 之外。"""

    def test_dynamic_dialogs_are_appended_to_body(self):
        for src, marker in ((DIALOG_JS, "document.body.appendChild(root)"),
                            (ADMIN_JS, "document.body.appendChild(o)"),
                            (GALLERY, "document.body.appendChild(_tagModalEl)"),
                            (ADMIN_JUNK, "document.body.appendChild(box)")):
            self.assertIn(marker, src)

    def test_gallery_lightbox_sits_before_main(self):
        # DOM 顺序契约看模板本身（Phase 2 后 JS 在 gallery.js，不参与此断言）
        gallery_html = Path(gallery_mod.__file__).read_text(encoding="utf-8")
        self.assertLess(gallery_html.index('id="lightbox"'), gallery_html.index('<main class="shell" id="main-content">'))


if __name__ == "__main__":
    unittest.main()
