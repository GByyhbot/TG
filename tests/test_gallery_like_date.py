# -*- coding: utf-8 -*-
"""M-20：图库搜索的 LIKE 通配符转义与日期筛选可索引化。

q 直接拼进 `%q%` 时，用户输入的 % 与 _ 会成为 LIKE 的通配符：
搜「100%」把所有 100 开头的文件名都捞出来，搜「_」等价于任意单字符，
含下划线的真实文件名反而搜不到。这不是 SQL 注入（值是参数化的），
但结果同样不可信。日期筛选原先对列套 substr()，优化器只能全表扫描。
"""
import tempfile
import unittest
from pathlib import Path

from app.db import DATE_DAY_EXPR, Database, escape_like, like_contains


class _RecordingConn:
    """代理 sqlite3 连接，记录实际下发的 SQL 文本。"""

    def __init__(self, conn):
        self.conn = conn
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append(sql)
        return self.conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self.conn, name)


class EscapeLikeTests(unittest.TestCase):
    def test_metachars_are_literalised(self):
        self.assertEqual(escape_like('100%'), '100\\%')
        self.assertEqual(escape_like('a_b'), 'a\\_b')
        # 反斜杠必须最先转义，否则后两条规则会把刚补上的反斜杠再吃一遍
        self.assertEqual(escape_like('a\\b'), 'a\\\\b')
        self.assertEqual(escape_like('a\\%b'), 'a\\\\\\%b')

    def test_only_this_function_adds_wildcards(self):
        self.assertEqual(like_contains('plain'), '%plain%')
        self.assertEqual(like_contains('%'), '%\\%%')
        self.assertEqual(like_contains(None), '%%')
        self.assertEqual(escape_like(''), '')


class GalleryLikeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'collector.db')
        rows = [
            ('promo100.png', 'sha-1', '频道A'),
            ('promo101.png', 'sha-2', '频道A'),
            ('photo_flat.jpg', 'sha-3', 'my_channel'),
            ('photoXflat.jpg', 'sha-4', 'my_channel'),
            ('back\\slash.jpg', 'sha-5', 'odd\\title'),
            # 真含元字符的文件名 + 只差一个字符的诱饵，用来区分「转义后」与「转义前」
            ('off20%.jpg', 'sha-6', 'meta'),
            ('off20x.jpg', 'sha-7', 'meta'),
        ]
        for index, (file_name, sha, title) in enumerate(rows, start=1):
            self.db.save_image_and_mark_processed(
                category='c', channel_key='ch', channel_title=title,
                message_id=index, message_date=None, file_path=file_name, sha256=sha,
                phash=None, dhash=None, width=10, height=10, size_bytes=10,
            )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _paths(self, **kw):
        items, total = self.db.gallery_query(**kw)
        self.assertEqual(total, len(items), 'total 必须与命中数一致')
        return sorted(item['file_path'] for item in items)

    def _raw_count(self, pattern):
        row = self.db.conn.execute(
            'SELECT COUNT(*) AS c FROM images WHERE file_path LIKE ?', (pattern,)
        ).fetchone()
        return int(row['c'])

    def test_percent_is_not_a_wildcard(self):
        # 「promo100%」是字面量搜索：没有文件真含 %，所以 0 命中；不转义则会捞出 2 行。
        self.assertEqual(self._paths(q='promo100%'), [])
        self.assertEqual(self._raw_count('%promo100%%'), 1, '对照组：不转义时尾部的 % 退化成通配符，promo100.png 仍被算成命中')
        # 真含 % 的文件名必须能搜到，且不把只差一个字符的诱饵带进来
        self.assertEqual(self._paths(q='off20%'), ['off20%.jpg'])
        self.assertEqual(self._raw_count('%off20%%'), 2, '对照组：不转义连 off20x.jpg 一起捞出')

    def test_underscore_is_not_a_wildcard(self):
        self.assertEqual(self._paths(q='photo_flat'), ['photo_flat.jpg'])
        self.assertEqual(self._raw_count('%photo_flat%'), 2, '对照组：不转义 photoXflat.jpg 也命中')

    def test_backslash_stays_a_literal(self):
        self.assertEqual(self._paths(q='back\\slash'), ['back\\slash.jpg'])

    def test_plain_substring_search_still_works(self):
        self.assertEqual(self._paths(q='promo'), ['promo100.png', 'promo101.png'])
        self.assertEqual(self._paths(q='频道'), ['promo100.png', 'promo101.png'])
        self.assertEqual(self._paths(q='nope'), [])

    def test_groups_share_the_same_escaping(self):
        # 两行同属 channel_key=ch：转义后只命中这一个频道
        groups = self.db.gallery_groups(group_by='channel', q='my_channel')
        self.assertEqual([(g['key'], g['count']) for g in groups], [('ch', 2)])
        # 不转义时 'my_channel' 里的 _ 会连 myXchannel 这类标题一起命中
        self.assertEqual(self.db.gallery_groups(group_by='channel', q='myxchannel'), [])
        self.assertEqual(self._raw_count('%photo_flat%'), 2)

    def test_every_like_predicate_in_sql_carries_escape(self):
        # 棘轮走真实 SQL 文本，不靠读源码正则：任何新增的 LIKE ? 漏挂 ESCAPE 都会红
        recorder = _RecordingConn(self.db.conn)
        self.db.conn = recorder
        try:
            self.db.gallery_query(q='a%b', favorite='1', tag='x')
            self.db.gallery_groups(group_by='channel', q='a%b')
            self.db.gallery_groups(group_by='date', q='a_b')
        finally:
            self.db.conn = recorder.conn
        statements = [s for s in recorder.statements if 'LIKE ?' in s]
        self.assertTrue(statements, '测试必须真的捕获到带 LIKE 的查询，否则是空转')
        for sql in statements:
            self.assertEqual(
                sql.count('LIKE ?'), sql.count("LIKE ? ESCAPE '\\'"),
                f'存在未挂 ESCAPE 的 LIKE 谓词：{sql}',
            )


class DateFilterIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'collector.db')
        # 400 行、12 个月均匀铺开：让日期区间真正筛掉一部分数据而不是全中/全不中
        self.days = [f'2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}' for i in range(400)]
        for index, day in enumerate(self.days, start=1):
            self.db.save_image_and_mark_processed(
                category='c', channel_key='ch', channel_title='t',
                message_id=index, message_date=f'{day} 10:00:00',
                file_path=f'{index}.jpg', sha256=f'sha-{index}',
                phash=None, dhash=None, width=10, height=10, size_bytes=10,
            )
        self.db.conn.commit()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_day_index_exists(self):
        names = {r['name'] for r in self.db.conn.execute('PRAGMA index_list(images)')}
        self.assertIn('idx_images_day', names)

    def test_date_range_predicate_uses_the_index(self):
        plan = self.db.conn.execute(
            'EXPLAIN QUERY PLAN SELECT COUNT(*) FROM images WHERE ' + DATE_DAY_EXPR + ' >= ?',
            ('2026-06-01',),
        ).fetchall()
        text = ' '.join(str(row[-1]) for row in plan)
        self.assertIn('idx_images_day', text)
        # 非空转对照：索引只认表达式本身等价的谓词——去掉 COALESCE 后
        # 同一列的 substr 就用不上 idx_images_day，说明断言不是空转。
        plan2 = self.db.conn.execute(
            'EXPLAIN QUERY PLAN SELECT COUNT(*) FROM images WHERE substr(message_date, 1, 10) >= ?',
            ('2026-06-01',),
        ).fetchall()
        self.assertNotIn('idx_images_day', ' '.join(str(row[-1]) for row in plan2))

    def test_gallery_date_filter_matches_python_side_count(self):
        _, total = self.db.gallery_query(date_from='2026-06-01')
        self.assertEqual(total, sum(1 for d in self.days if d >= '2026-06-01'))
        _, total = self.db.gallery_query(date_to='2026-01-15')
        self.assertEqual(total, sum(1 for d in self.days if d <= '2026-01-15'))
        self.assertGreater(total, 0)
        _, total = self.db.gallery_query(date_from='2026-03-01', date_to='2026-03-31')
        self.assertEqual(total, sum(1 for d in self.days if '2026-03-01' <= d <= '2026-03-31'))

    def test_legacy_iso_message_date_groups_to_the_same_day(self):
        # 历史行的 message_date 是 '...T..:..:..+00:00'，日期前缀必须照样取得到
        self.db.conn.execute(
            'INSERT INTO images(category, channel_key, channel_title, message_id, message_date,'
            " file_path, sha256, created_at) VALUES('c','ch','t',9001,"
            " '2026-07-15T23:30:00+00:00', 'legacy.jpg', 'sha-legacy', '2026-07-15 23:30:00')"
        )
        self.db.conn.commit()
        items, total = self.db.gallery_query(date_from='2026-07-15', date_to='2026-07-15', q='legacy')
        self.assertEqual(total, 1, '旧格式行不得因日期筛选被吞掉')
        self.assertEqual(items[0]['message_date'], '2026-07-15T23:30:00+00:00')
        groups = self.db.gallery_groups(group_by='date', q='legacy')
        self.assertEqual(groups[0]['key'], '2026-07-15')


if __name__ == '__main__':
    unittest.main()
