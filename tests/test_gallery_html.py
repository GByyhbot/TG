"""图库模板契约：属性为结构护栏（非浏览器行为测试），不证明交互实际可用。"""
import unittest

from app.gallery_html import GALLERY_HTML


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
