# -*- coding: utf-8 -*-
"""缩略图 draft 解码：大图 JPEG 解码阶段降采样，小图/PNG/透明通道行为不变。"""
import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None

from app.thumbs import ensure_thumbnail, THUMB_MAX_EDGE


def _open_output(dst):
    img = Image.open(dst)
    img.load()
    return img


@unittest.skipIf(Image is None, 'Pillow is installed in the container only')
class ThumbnailDraftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _make(self, name, mode, size, color=(120, 90, 200)):
        src = self.root / name
        Image.new(mode, size, color[0] if mode == 'L' else color).save(src)
        return src

    def _thumb_of(self, src):
        dst = self.root / 'out.webp'
        self.assertIsNotNone(ensure_thumbnail(str(src), str(dst)))
        self.assertTrue(dst.exists())
        return _open_output(dst)

    def test_large_jpeg_dimensions_and_mode(self):
        """draft 降采样后 thumbnail 结果尺寸/模式与全解码路径一致。"""
        out = self._thumb_of(self._make('big.jpg', 'RGB', (3000, 2000)))
        self.assertEqual(out.size, (480, 320))
        self.assertEqual(out.mode, 'RGB')

    def test_draft_engages_jpeg_decode_downscale(self):
        """draft(None, 2×max_edge) 让 JPEG 解码尺寸低于全分辨率且不小于阈值框。"""
        src = self._make('huge.jpg', 'RGB', (4000, 3000))
        with Image.open(src) as img:
            img.draft(None, (THUMB_MAX_EDGE * 2, THUMB_MAX_EDGE * 2))
            self.assertEqual(img.size, (2000, 1500))  # 1/2 解码，而非 4000x3000 全量

    def test_small_image_not_upscaled(self):
        out = self._thumb_of(self._make('small.jpg', 'RGB', (100, 80)))
        self.assertEqual(out.size, (100, 80))

    def test_grayscale_jpeg_becomes_rgb(self):
        out = self._thumb_of(self._make('gray.jpg', 'L', (800, 600)))
        self.assertEqual(out.mode, 'RGB')
        self.assertEqual(out.size, (480, 360))

    def test_rgba_png_preserves_alpha(self):
        """draft(mode=None) 不动像素模式：透明通道行为与原全解码路径一致。"""
        out = self._thumb_of(self._make('alpha.png', 'RGBA', (900, 600), (10, 200, 30, 128)))
        self.assertEqual(out.mode, 'RGBA')
        self.assertEqual(out.size, (480, 320))

    def test_palette_png_converted_to_rgb(self):
        out = self._thumb_of(self._make('pal.png', 'P', (1000, 500)))
        self.assertEqual(out.mode, 'RGB')
        self.assertEqual(out.size, (480, 240))

    def test_missing_source_returns_none(self):
        self.assertIsNone(ensure_thumbnail(str(self.root / 'nope.jpg'), str(self.root / 'x.webp')))

    def test_force_regenerates_existing_output(self):
        src = self._make('src.jpg', 'RGB', (1200, 900))
        dst = self.root / 'out.webp'
        ensure_thumbnail(str(src), str(dst))
        first = dst.stat().st_mtime_ns
        with Image.open(src) as img:
            img.save(src, 'JPEG', quality=95)  # 内容变化，时间戳必变
        ensure_thumbnail(str(src), str(dst), force=True)
        self.assertNotEqual(dst.stat().st_mtime_ns, first)


if __name__ == '__main__':
    unittest.main()
