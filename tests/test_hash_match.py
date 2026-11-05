import random
import tempfile
import unittest
from pathlib import Path

from app.db import Database
from app.phash import hamming_distance


def rand_hash(rnd):
    return '%016x' % rnd.getrandbits(64)


def flip_bits(h, k, rnd):
    bits = list(bin(int(h, 16))[2:].zfill(64))
    for pos in rnd.sample(range(64), k):
        bits[pos] = '1' if bits[pos] == '0' else '0'
    return '%016x' % int(''.join(bits), 2)


class HashesMatchBandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')
        self.rnd = random.Random(20260919)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _add(self, i, ph, dh):
        self.db.save_image_and_mark_processed(
            category='c', channel_key='ch', channel_title='t', message_id=i,
            message_date=None, file_path=f'{i}.jpg', sha256=f's{i}',
            phash=ph, dhash=dh, width=1, height=1, size_bytes=1)

    def _brute(self, ph, dh, pt, dt):
        """全表 Python 暴力 ground truth：双哈希在同一行都过阈。"""
        rows = self.db.conn.execute(
            "SELECT phash,dhash FROM images "
            "UNION ALL SELECT phash,dhash FROM deleted_hashes").fetchall()
        for r in rows:
            if (r['phash'] and r['dhash']
                    and hamming_distance(ph, r['phash']) <= pt
                    and hamming_distance(dh, r['dhash']) <= dt):
                return True
        return False

    def test_band_recall_equals_bruteforce(self):
        stored = [(rand_hash(self.rnd), rand_hash(self.rnd)) for _ in range(80)]
        for i, (ph, dh) in enumerate(stored, 1):
            self._add(i, ph, dh)
        # 随机目标：主要验证分桶不产生假阳性
        targets = [(rand_hash(self.rnd), rand_hash(self.rnd)) for _ in range(200)]
        # 近邻目标：对存储 hash 翻转 0~7 bit，覆盖真阳性
        for _ in range(120):
            ph, dh = stored[self.rnd.randrange(len(stored))]
            targets.append((flip_bits(ph, self.rnd.randint(0, 7), self.rnd),
                            flip_bits(dh, self.rnd.randint(0, 7), self.rnd)))
        for tph, tdh in targets:
            self.assertEqual(
                self.db.hashes_match(tph, tdh, 5, 6),
                self._brute(tph, tdh, 5, 6),
                (tph, tdh),
            )

    def test_near_duplicate_detected(self):
        self._add(1, '0000000000000000', '0000000000000000')
        # phash 距离 4、dhash 距离 3，其余 7 个 band 完全相同 => band 召回
        self.assertTrue(self.db.hashes_match(
            '000000000000000f', '0000000000000007', 5, 6))

    def test_tombstone_is_matched(self):
        self.db.conn.execute(
            "INSERT INTO deleted_hashes(sha256,phash,dhash) VALUES(?,?,?)",
            ('x', '0000000000000000', '0000000000000000'))
        self.db.conn.commit()
        self.assertTrue(self.db.hashes_match(
            '0000000000000001', '0000000000000001', 5, 6))

    def test_fallback_finds_distance8_without_shared_band(self):
        self._add(1, '0000000000000000', '0000000000000000')
        # 每个 8-bit band 翻 1 bit => dhash 距离恰为 8 且无共享 band
        target = '0101010101010101'
        self.assertFalse(self.db.hashes_match(
            '0000000000000000', target, 7, 7))   # 距离 8 > 7，本就不命中
        self.assertTrue(self.db.hashes_match(
            '0000000000000000', target, 8, 8))    # 阈值放宽到 8，全表回退能命中

    def test_invalid_hash_is_safe(self):
        self._add(1, '0000000000000000', '0000000000000000')
        self.assertFalse(self.db.hashes_match('', '0000000000000000', 5, 6))
        self.assertFalse(self.db.hashes_match('zz', '0000000000000000', 5, 6))
        self.assertFalse(self.db.hashes_match('0000000000000000', '', 5, 6))


if __name__ == '__main__':
    unittest.main()
