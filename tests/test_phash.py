import unittest
from unittest.mock import patch

from app.phash import hamming_distance, perceptual_hash, similar_hash_pairs

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    import numpy as np
except ImportError:
    np = None


class PerceptualHashTests(unittest.TestCase):
    @unittest.skipIf(Image is None, 'Pillow is installed in the container only')
    def test_hash_is_stable_and_compact(self):
        image = Image.new('RGB', (64, 64))
        image.putdata([
            (x * 4, y * 4, (x + y) * 2)
            for y in range(64)
            for x in range(64)
        ])
        first = perceptual_hash(image)
        second = perceptual_hash(image.copy())
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)
        self.assertEqual(hamming_distance(first, second), 0)

    @unittest.skipIf(Image is None or np is None, 'reference dependencies unavailable')
    def test_matches_imagehash_dct_formula(self):
        pixels = np.random.default_rng(7).integers(
            0, 256, (80, 96, 3), dtype=np.uint8
        )
        image = Image.fromarray(pixels)
        resized = np.asarray(
            image.convert('L').resize((32, 32), Image.Resampling.LANCZOS),
            dtype=float,
        )
        positions = np.arange(32)
        frequencies = np.arange(8)[:, None]
        cosine = np.cos(
            np.pi * frequencies * (2 * positions + 1) / 64
        )
        low_frequency_dct = cosine @ resized @ cosine.T
        bits = (low_frequency_dct > np.median(low_frequency_dct)).flatten()
        reference = f'{int("".join("1" if bit else "0" for bit in bits), 2):016x}'
        self.assertEqual(perceptual_hash(image), reference)

    def test_hamming_distance(self):
        self.assertEqual(
            hamming_distance('0000000000000000', '000000000000000f'),
            4,
        )

    def test_similar_scan_uses_all_dhash_bands(self):
        records = [
            {"id": 1, "phash": "0000000000000000", "dhash": "0000000000000000"},
            {"id": 2, "phash": "0000000000000001", "dhash": "0100000000000000"},
            {"id": 3, "phash": "ffffffffffffffff", "dhash": "0200000000000000"},
        ]
        pairs, candidates = similar_hash_pairs(records, 5, 6)
        self.assertIn((1, 2), pairs)
        self.assertNotIn((1, 3), pairs)
        self.assertGreaterEqual(candidates, 1)

    def test_eighty_percent_scan_does_not_depend_on_shared_byte_band(self):
        records = [
            {"id": 1, "phash": "0000000000000000", "dhash": "0000000000000000"},
            {"id": 2, "phash": "0101010101010101", "dhash": "0101010101010101"},
        ]
        pairs, candidates = similar_hash_pairs(records, 12, 12)
        self.assertEqual(pairs, [(1, 2)])
        self.assertEqual(candidates, 1)


class DctPathAgreementTests(unittest.TestCase):
    """numpy 矩阵乘 DCT 与纯 Python 循环 DCT 输出逐位一致（2026-11-21
    在 1000 张存量真实图上对拍 1000/1000；此处再用合成图锁住两条路径）。"""

    def setUp(self):
        from app import phash as ph
        self.ph = ph

    @unittest.skipIf(Image is None, 'Pillow is installed in the container only')
    def test_numpy_and_python_paths_agree(self):
        import random
        if self.ph._np is None:
            self.skipTest('numpy is installed in the container only')
        rng = random.Random(20261121)
        image = Image.new('L', (320, 240))
        image.putdata([(x * 3 + y * 7 + rng.randrange(64)) % 256
                       for y in range(240) for x in range(320)])
        with image:
            h_default = self.ph.perceptual_hash(image)      # numpy 路径
            with patch.object(self.ph, '_np', None):
                h_fallback = self.ph.perceptual_hash(image)  # 纯 Python 回退
        self.assertEqual(len(h_default), 16)
        self.assertEqual(h_default, h_fallback)
