"""回归：categories / export_rows / last_image 只统计 status='active'，
回收站(trashed)图片不得计入分类数量、数据导出或"最新图片"。"""
import tempfile
import unittest
from pathlib import Path

from app.db import Database


class ActiveScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'collector.db')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _add(self, path, mid):
        self.db.insert_image('catA', 'ch', '频道', mid, None,
                             path, f'sha-{mid}', None, 10, 10, 100)

    def _trash_latest(self):
        # 把后插入（id 更大）的那张置为回收站状态
        self.db.conn.execute(
            "UPDATE images SET status='trashed' WHERE id="
            "(SELECT MAX(id) FROM images)"
        )
        self.db.conn.commit()

    def test_categories_exclude_trashed(self):
        self._add('catA/a.jpg', 1)
        self._add('catA/b.jpg', 2)
        self._trash_latest()
        cats = {r['category']: r['count'] for r in self.db.categories()}
        self.assertEqual(cats.get('catA'), 1)  # 不是 2

    def test_export_rows_exclude_trashed(self):
        self._add('catA/a.jpg', 1)
        self._add('catA/b.jpg', 2)
        self._trash_latest()
        rows = self.db.export_rows()
        paths = [r['file_path'] for r in rows]
        self.assertEqual(paths, ['catA/a.jpg'])

    def test_last_image_exclude_trashed(self):
        self._add('catA/a.jpg', 1)
        self._add('catA/b.jpg', 2)
        self._trash_latest()
        row = self.db.last_image()
        self.assertIsNotNone(row)
        self.assertEqual(row['file_path'], 'catA/a.jpg')

    def test_gallery_groups_exclude_trashed(self):
        self.db.insert_image('catA', 'ch1', '频道一', 1, None, 'c1a.jpg', 's1', None, 10, 10, 100)
        self.db.insert_image('catA', 'ch1', '频道一', 2, None, 'c1b.jpg', 's2', None, 10, 10, 100)
        self.db.insert_image('catA', 'ch2', '频道二', 3, None, 'c2a.jpg', 's3', None, 10, 10, 100)
        self.db.conn.execute("UPDATE images SET status='trashed' WHERE file_path='c1b.jpg'")
        self.db.conn.commit()
        groups = {g['key']: g['count'] for g in self.db.gallery_groups(group_by='channel')}
        self.assertEqual(groups.get('ch1'), 1)   # 不是 2
        self.assertEqual(groups.get('ch2'), 1)

    def test_channel_health_exclude_trashed(self):
        self.db.insert_image('catA', 'ch1', '频道一', 1, None, 'a.jpg', 's1', None, 10, 10, 100)
        self.db.insert_image('catA', 'ch1', '频道一', 2, None, 'b.jpg', 's2', None, 10, 10, 100)
        self.db.conn.execute("UPDATE images SET status='trashed' WHERE file_path='b.jpg'")
        self.db.conn.commit()
        rows = self.db.channel_health()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['total'], 1)   # 不是 2

    def test_all_active_count_matches_categories_sum(self):
        # 统计口径一致性：分类计数之和 == active 总数
        self._add('catA/a.jpg', 1)
        self._add('catA/b.jpg', 2)
        self._add('catA/c.jpg', 3)
        self._trash_latest()
        cat_sum = sum(r['count'] for r in self.db.categories())
        active_total = self.db.conn.execute(
            "SELECT COUNT(*) FROM images WHERE status='active'"
        ).fetchone()[0]
        self.assertEqual(cat_sum, active_total)
        self.assertEqual(cat_sum, 2)


if __name__ == "__main__":
    unittest.main()
