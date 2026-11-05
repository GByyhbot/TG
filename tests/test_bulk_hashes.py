import tempfile
import unittest
from pathlib import Path

from app.db import Database


class BulkSetHashesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _id_of(self, idx):
        row = self.db.conn.execute(
            "SELECT id FROM images WHERE file_path=?", (f'{idx}.jpg',)).fetchone()
        return row['id']

    def _add_blank(self, idx):
        self.db.save_image_and_mark_processed(
            category='c', channel_key='ch', channel_title='t', message_id=idx,
            message_date=None, file_path=f'{idx}.jpg', sha256=f's{idx}',
            phash=None, dhash=None, width=1, height=1, size_bytes=1)
        self.db.conn.execute(
            "UPDATE images SET phash=NULL, dhash=NULL WHERE file_path=?",
            (f'{idx}.jpg',))
        self.db.conn.commit()
        return self._id_of(idx)

    def _read(self, image_id):
        r = self.db.conn.execute(
            "SELECT phash,dhash FROM images WHERE id=?", (image_id,)).fetchone()
        return r['phash'], r['dhash']

    def test_empty_is_noop(self):
        self.assertEqual(self.db.bulk_set_hashes([]), 0)

    def test_fill_both(self):
        image_id = self._add_blank(1)
        self.assertEqual(self.db.bulk_set_hashes([(image_id, 'aaaa', 'bbbb')]), 1)
        self.db.conn.commit()
        self.assertEqual(self._read(image_id), ('aaaa', 'bbbb'))

    def test_blank_does_not_overwrite_existing(self):
        image_id = self._add_blank(2)
        self.db.bulk_set_hashes([(image_id, 'aaaa', 'bbbb')])
        # 第二次只补 dHash，phash 传空 -> 必须保留原 pHash
        self.db.bulk_set_hashes([(image_id, '', 'cccc')])
        self.db.conn.commit()
        self.assertEqual(self._read(image_id), ('aaaa', 'cccc'))

    def test_none_keeps_existing(self):
        image_id = self._add_blank(3)
        self.db.bulk_set_hashes([(image_id, 'aaaa', 'bbbb')])
        self.db.bulk_set_hashes([(image_id, None, None)])
        self.db.conn.commit()
        self.assertEqual(self._read(image_id), ('aaaa', 'bbbb'))

    def test_batch_multiple_rows(self):
        ids = [self._add_blank(i) for i in range(4, 8)]
        n = self.db.bulk_set_hashes([(i, f'{i:016x}', f'{i:016x}') for i in ids])
        self.assertEqual(n, 4)
        self.db.conn.commit()
        for i in ids:
            ph, dh = self._read(i)
            self.assertTrue(ph and dh)


if __name__ == '__main__':
    unittest.main()
