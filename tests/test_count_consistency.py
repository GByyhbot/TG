# -*- coding: utf-8 -*-
"""计数口径一致性测试：所有统计入口必须收敛到 status='active' 单一口径。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.db import Database  # noqa: E402


def _make_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.unlink(path)
    return Database(path)


def _seed(db):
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


def test_stats_images_equals_active_count():
    db = _make_db()
    _seed(db)
    assert db.stats()["images"] == db.count_active_images() == 2


def test_analytics_category_sum_equals_active_count():
    db = _make_db()
    _seed(db)
    a = db.analytics()
    total = sum(c["count"] for c in a["categories"])
    assert total == db.count_active_images() == 2


def test_gallery_query_total_equals_category_count():
    db = _make_db()
    _seed(db)
    items, total = db.gallery_query(category="jk", page=1, page_size=10)
    assert total == 1  # b.jpg 已软删
    assert len(items) == 1
    # 未标注数量 = active 且无标签
    items_u, total_u = db.gallery_query(untagged=True, page=1, page_size=10)
    assert total_u == 2


def test_gallery_meta_channels_active_only():
    db = _make_db()
    _seed(db)
    rows = db.gallery_meta_channels("")
    by_key = {r["key"]: r["count"] for r in rows}
    assert by_key == {"c1": 1, "c2": 1}  # 软删的 b.jpg 不参与


def test_today_category_stats_consistent_with_active():
    db = _make_db()
    _seed(db)
    rows = db.today_category_stats()
    total = sum(r["count"] for r in rows)
    assert total <= db.count_active_images()


def test_gallery_meta_date_range_active_only():
    db = _make_db()
    _seed(db)
    conn = db.conn
    # 两张现存图分别占据最早/最晚；已删的 b.jpg 若被计入会把区间拉到 2020
    conn.execute("UPDATE images SET message_date='2026-01-01 00:00:00' WHERE file_path='a.jpg'")
    conn.execute("UPDATE images SET message_date='2026-12-31 00:00:00' WHERE file_path='c.jpg'")
    conn.execute("UPDATE images SET message_date='2020-01-01 00:00:00' WHERE file_path='b.jpg'")
    conn.commit()
    row = db.gallery_meta_date_range("")
    assert row["dmin"].startswith("2026-01-01")
    assert row["dmax"].startswith("2026-12-31")
