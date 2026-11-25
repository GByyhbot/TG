# -*- coding: utf-8 -*-
"""计数口径一致性测试：所有统计入口必须收敛到 status='active' 单一口径。

2026-11-24（T-01）：原为 6 个 pytest 风格的模块级函数，`python -m unittest
discover`（README / release.sh 指定的门禁命令）收集数为 0，从未被执行；
现包进 unittest.TestCase 并补临时库清理。
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.db import Database  # noqa: E402


class CountConsistencyTests(unittest.TestCase):
    def setUp(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.unlink(path)
        self.db_path = path
        self.db = Database(path)

    def tearDown(self):
        try:
            self.db.conn.close()
        except Exception:
            pass
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.db_path + suffix)
            except OSError:
                pass

    def _seed(self):
        db = self.db
        base = dict(
            message_date="2026-09-15 10:00:00",
            phash="",
            dhash="",
        )
        db.save_image_and_mark_processed(
            file_path="a.jpg", channel_key="c1", channel_title="频道一",
            message_id=1, category="jk", width=100, height=200,
            size_bytes=1024, tags="", sha256="sha-a", **base,
        )
        db.save_image_and_mark_processed(
            file_path="b.jpg", channel_key="c1", channel_title="频道一",
            message_id=2, category="jk", width=300, height=400,
            size_bytes=2048, tags="", sha256="sha-b", **base,
        )
        db.save_image_and_mark_processed(
            file_path="c.jpg", channel_key="c2", channel_title="频道二",
            message_id=3, category="coser", width=500, height=600,
            size_bytes=4096, tags="", sha256="sha-c", **base,
        )
        # 软删一条（模拟删除图片）
        conn = db.conn
        conn.execute("UPDATE images SET status='deleted' WHERE file_path='b.jpg'")
        conn.commit()

    def test_stats_images_equals_active_count(self):
        self._seed()
        self.assertEqual(self.db.stats()["images"], 2)
        self.assertEqual(self.db.count_active_images(), 2)

    def test_analytics_category_sum_equals_active_count(self):
        self._seed()
        a = self.db.analytics()
        total = sum(c["count"] for c in a["categories"])
        self.assertEqual(total, 2)
        self.assertEqual(self.db.count_active_images(), 2)

    def test_gallery_query_total_equals_category_count(self):
        self._seed()
        items, total = self.db.gallery_query(category="jk", page=1, page_size=10)
        self.assertEqual(total, 1)  # b.jpg 已软删
        self.assertEqual(len(items), 1)
        # 未标注数量 = active 且无标签
        items_u, total_u = self.db.gallery_query(untagged=True, page=1, page_size=10)
        self.assertEqual(total_u, 2)

    def test_gallery_meta_channels_active_only(self):
        self._seed()
        rows = self.db.gallery_meta_channels("")
        by_key = {r["key"]: r["count"] for r in rows}
        # 软删的 b.jpg 不参与
        self.assertEqual(by_key, {"c1": 1, "c2": 1})

    def test_today_category_stats_consistent_with_active(self):
        self._seed()
        rows = self.db.today_category_stats()
        total = sum(r["count"] for r in rows)
        self.assertLessEqual(total, self.db.count_active_images())

    def test_gallery_meta_date_range_active_only(self):
        self._seed()
        conn = self.db.conn
        # 两张现存图分别占据最早/最晚；已删的 b.jpg 若被计入会把区间拉到 2020
        conn.execute("UPDATE images SET message_date='2026-01-01 00:00:00' WHERE file_path='a.jpg'")
        conn.execute("UPDATE images SET message_date='2026-12-31 00:00:00' WHERE file_path='c.jpg'")
        conn.execute("UPDATE images SET message_date='2020-01-01 00:00:00' WHERE file_path='b.jpg'")
        conn.commit()
        row = self.db.gallery_meta_date_range("")
        self.assertTrue(row["dmin"].startswith("2026-01-01"))
        self.assertTrue(row["dmax"].startswith("2026-12-31"))


if __name__ == "__main__":
    unittest.main()
