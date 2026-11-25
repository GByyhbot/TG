# -*- coding: utf-8 -*-
"""_tag_counts SQL 聚合（image_tag_sources GROUP BY）语义测试。

2026-11-21 已在 NAS 真实库快照对拍：新旧实现 11 标签 / 17896 计数逐项一致
（scripts/tag_counts_compare.py）。此处用合成库锁住关键语义：
每图每标签去重（DISTINCT）、仅 active 图片、仅认来源表（tags 缓存字符串
不再作为计数依据——真实库已确认无此类悬空数据）。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.db import Database


class TagCountsSqlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / 'collector.db')
        self._next = 0
        import app.webapi as webapi
        webapi._TAG_COUNTS_CACHE.update(ts=0.0, items=[])

    def tearDown(self):
        import app.webapi as webapi
        self.db.close()
        # L-23：只读连接缓存在线程本地，close() 不再真的释放句柄；临时库要先还手。
        webapi.close_thread_read_conn()
        self.temp.cleanup()
        webapi._TAG_COUNTS_CACHE.update(ts=0.0, items=[])

    def _add(self, tags_cache=''):
        self._next += 1
        number = self._next
        self.db.save_image_and_mark_processed(
            category='cat', channel_key='c', channel_title='c', message_id=number,
            message_date=None, file_path=f'cat/{number}.jpg', sha256=str(number),
            phash=None, dhash=None, width=10, height=10, size_bytes=1)
        if tags_cache:
            self.db.conn.execute("UPDATE images SET tags=? WHERE id=?", (tags_cache, number))
        return number

    def _counts(self):
        import app.webapi as webapi
        with patch.dict(os.environ, TG_DATA_DIR=str(self.root)):
            items = webapi._tag_counts()
        return {item['tag']: item['count'] for item in items}

    def test_multi_source_same_tag_counts_once(self):
        """同一图同一标签多来源（manual+ai）只计 1 次（DISTINCT image_id）。"""
        image_id = self._add()
        self.db.set_tags(image_id, 'jk', source='manual')
        self.db.set_tags(image_id, 'jk', source='ai')
        self.assertEqual(self._counts(), {'jk': 1})

    def test_counts_across_images_and_skips_deleted(self):
        a = self._add()
        b = self._add()
        c = self._add()
        self.db.set_tags(a, '黑丝, jk', source='ai')
        self.db.set_tags(b, 'jk', source='manual')
        self.db.set_tags(c, '黑丝', source='rule')
        # images 行删除后残留的来源行（孤儿）经 JOIN 自然排除
        with self.db.conn:
            self.db.conn.execute("DELETE FROM images WHERE id=?", (c,))
        self.assertEqual(self._counts(), {'jk': 2, '黑丝': 1})

    def test_tags_cache_string_without_sources_is_not_counted(self):
        """仅写 images.tags 缓存、无来源行的悬空数据不计入（新口径）。

        真实库快照对拍确认不存在此类行（迁移回填已兜底 legacy 来源）。"""
        self._add(tags_cache='悬空标签')
        self.assertEqual(self._counts(), {})

    def test_hidden_tags_filtered_after_counting(self):
        image_id = self._add()
        self.db.set_tags(image_id, 'jk, 黑丝', source='ai')
        config = self.root / 'config.yaml'
        config.write_text('gallery_tags: {hide: [黑丝]}', encoding='utf-8')
        with patch.dict(os.environ, TG_DATA_DIR=str(self.root), TG_CONFIG=str(config)):
            import app.webapi as webapi
            items = webapi._tag_counts()
        self.assertEqual([i['tag'] for i in items], ['jk'])


if __name__ == '__main__':
    unittest.main()
