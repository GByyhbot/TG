"""图库模板契约：属性为结构护栏（非浏览器行为测试），不证明交互实际可用。"""
import shutil
import subprocess
import unittest
from pathlib import Path

from app.gallery_html import GALLERY_HTML

ROOT = Path(__file__).resolve().parent.parent


class GalleryLayoutTests(unittest.TestCase):
    def test_search_controls_are_present_once(self):
        for element_id in ('gallerySearch', 'gallerySearchButton', 'gallerySearchClear'):
            self.assertEqual(GALLERY_HTML.count(f'id="{element_id}"'), 1)

    def test_search_updates_gallery_and_can_be_cleared(self):
        self.assertIn('function applySearch()', GALLERY_HTML)
        self.assertIn("gallerySearch.addEventListener('input'", GALLERY_HTML)
        self.assertIn("gallerySearch.value='';applySearch()", GALLERY_HTML)

    def test_category_scroll_controls_wait_for_loaded_categories(self):
        self.assertIn('id="catScrollL" type="button"', GALLERY_HTML)
        self.assertIn('aria-label="向左滚动分类" hidden', GALLERY_HTML)
        self.assertIn('id="categoryTabs" hidden', GALLERY_HTML)
        self.assertIn('tabs.hidden=false;catScrollL.hidden=false;catScrollR.hidden=false', GALLERY_HTML)

    def test_gallery_uses_page_scroll_and_portrait_cards(self):
        frame_rule = GALLERY_HTML.split('.gallery-frame{', 1)[1].split('}', 1)[0]
        self.assertNotIn('max-height', frame_rule)
        self.assertNotIn('overflow-y', frame_rule)
        self.assertIn('.image-card{', GALLERY_HTML)
        self.assertIn('object-fit:cover', GALLERY_HTML)


class GalleryMediaRecoveryTests(unittest.TestCase):
    def test_node_harness_exercises_retry_refresh_and_fallback(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('环境里没有 node')
        proc = subprocess.run(
            [node, str(ROOT / 'tests' / 'gallery_media_recovery.cjs')],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('gallery media recovery: ok', proc.stdout)

    def test_all_gallery_media_sources_use_the_page_origin(self):
        self.assertIn('img.src=mediaUrl(item.thumbnail_url||item.url)', GALLERY_HTML)
        self.assertIn('img.src=mediaUrl(g.cover)', GALLERY_HTML)
        self.assertIn('lbImg.src=mediaUrl(item.url)', GALLERY_HTML)
        self.assertIn('var bgUrl=mediaUrl(d.data.url)', GALLERY_HTML)
        self.assertIn('recoverImage(card,img,item)', GALLERY_HTML)
        self.assertIn("api('/api/gallery/media',{id:item.id})", GALLERY_HTML)
