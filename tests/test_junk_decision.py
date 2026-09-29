import tempfile
import unittest
from pathlib import Path

from app import junk_detect as j

try:
    from PIL import Image
except ImportError:
    Image = None


class JunkDecisionTests(unittest.TestCase):
    def test_dense_text(self):
        self.assertEqual(j.junk_decision(8, 0.0, 0.0, 1.0), (True, 'dense_text'))
        self.assertEqual(j.junk_decision(20, 0.5, 0.0, 1.0), (True, 'dense_text'))

    def test_large_text_area(self):
        self.assertEqual(j.junk_decision(0, 0.08, 0.0, 1.0), (True, 'large_text_area'))
        # 框数不足 8 但面积达标，仍归大字广告
        self.assertEqual(j.junk_decision(2, 0.2, 0.0, 1.0), (True, 'large_text_area'))

    def test_flat_ui_by_top_share(self):
        self.assertEqual(j.junk_decision(3, 0.03, 0.5, 0.9), (True, 'flat_ui_text'))

    def test_flat_ui_by_unique_ratio(self):
        self.assertEqual(j.junk_decision(4, 0.05, 0.1, 0.10), (True, 'flat_ui_text'))

    def test_text_but_not_flat_is_kept(self):
        # 有少量文字但画面色彩连续（真人照片），不判垃圾
        self.assertEqual(j.junk_decision(3, 0.03, 0.1, 0.9), (False, ''))

    def test_flat_without_enough_text_is_kept(self):
        # 视觉扁平信号必须与 OCR 文字信号同时出现，纯视觉绝不单独判垃圾
        self.assertEqual(j.junk_decision(0, 0.0, 0.9, 0.01), (False, ''))
        self.assertEqual(j.junk_decision(2, 0.03, 0.9, 0.01), (False, ''))  # 框数不足
        self.assertEqual(j.junk_decision(3, 0.01, 0.9, 0.01), (False, ''))  # 占比不足

    def test_clean_photo(self):
        self.assertEqual(j.junk_decision(0, 0.0, 0.05, 0.8), (False, ''))


@unittest.skipIf(Image is None, 'Pillow required')
class FlatnessTests(unittest.TestCase):
    def _path(self, name='x.png'):
        d = tempfile.mkdtemp()
        return Path(d) / name

    def test_flat_color_is_ui_like(self):
        p = self._path()
        Image.new('RGB', (64, 64), (245, 245, 245)).save(p)
        top, unique = j.visual_flatness(p)
        self.assertGreaterEqual(top, j.DEFAULT_FLAT_TOP_SHARE)
        self.assertLessEqual(unique, j.DEFAULT_FLAT_MAX_UNIQUE)

    def test_noise_photo_is_not_flat(self):
        import random
        rnd = random.Random(1)
        im = Image.new('RGB', (32, 32))
        im.putdata([
            (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
            for _ in range(32 * 32)
        ])
        p = self._path()
        im.save(p)
        top, unique = j.visual_flatness(p)
        self.assertLess(top, j.DEFAULT_FLAT_TOP_SHARE)
        self.assertGreater(unique, j.DEFAULT_FLAT_MAX_UNIQUE)

    def test_unreadable_returns_neutral(self):
        d = tempfile.mkdtemp()
        p = Path(d) / 'bad.jpg'
        p.write_bytes(b'not an image')
        # 中性值不偏向垃圾判定
        self.assertEqual(j.visual_flatness(p), (0.0, 1.0))
        self.assertEqual(j.junk_decision(5, 0.05, *j.visual_flatness(p)), (False, ''))
