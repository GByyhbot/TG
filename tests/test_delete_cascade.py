import tempfile
import unittest
from pathlib import Path

from app.db import Database


class DeleteCascadeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')
        self.c = self.db.conn

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _add(self, idx, sha):
        self.db.insert_image('c', 'ch', 't', idx, None, f'{idx}.jpg', sha,
                             f'{idx:016x}', 1, 1, 1)
        return self.c.execute(
            "SELECT id FROM images WHERE file_path=?", (f'{idx}.jpg',)).fetchone()['id']

    def _count(self, table, where, *params):
        return self.c.execute(
            f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]

    def test_physical_delete_cascades_and_keeps_tombstone(self):
        a = self._add(1, 'shaA')
        b = self._add(2, 'shaB')

        # 插入触发器已把 a 放入 AI 队列；再补各类依赖数据
        self.assertEqual(self._count('image_ai_results', 'image_id=?', a), 1)
        self.db.set_tags(a, '黑丝', 'manual')
        self.db.upsert_junk_review(a, '1.jpg', 3, 0.1, '广告文字', '2026-01-01', '广告')
        self.c.execute(
            "INSERT INTO candidates(drop_id,keep_id,phash_distance,dhash_distance,state) "
            "VALUES (?,?,?,?,'pending')", (a, b, 2, 3))
        self.c.execute(
            "INSERT INTO trash(image_id,file_path,previous_status,state,created) "
            "VALUES (?,?,?,'trashed',?)", (a, '1.jpg', 'active', 1.0))
        self.c.execute(
            "INSERT INTO similar_dupes(image_id,kept_id,reason) VALUES (?,?,?)",
            (a, b, 'dup'))
        self.c.commit()

        self.db.delete_image_record(a)

        # images 行与所有依赖行被清理
        self.assertEqual(self._count('images', 'id=?', a), 0)
        self.assertEqual(self._count('image_ai_results', 'image_id=?', a), 0)
        self.assertEqual(self._count('image_tag_sources', 'image_id=?', a), 0)
        self.assertEqual(self._count('junk_review', 'id=?', a), 0)
        self.assertEqual(self._count('trash', 'image_id=?', a), 0)
        self.assertEqual(self._count('candidates', 'drop_id=? OR keep_id=?', a, a), 0)
        self.assertEqual(self._count('similar_dupes', 'image_id=? OR kept_id=?', a, a), 0)

        # 指纹保留以防重复下载
        self.assertEqual(self._count('deleted_hashes', "sha256='shaA'"), 1)
        # 另一张图不受影响
        self.assertEqual(self._count('images', 'id=?', b), 1)


if __name__ == '__main__':
    unittest.main()
