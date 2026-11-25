# -*- coding: utf-8 -*-
"""M-10/M-11/M-12：相似扫描的召回形状、流式与 IN 分块（批次 5）。

- M-11 band 形状 8×8-bit → 16×4-bit：鸽巢下界从 7 抬到 15，config 默认
  dhash_distance=12 落进召回范围，不再退回 O(N²) 穷举；phash.py 与 db.py 的
  SQL 召回必须共用同一组常量（评审点名的「文档写 16、代码算 8」就是两处漂移）。
- M-10 召回阶段流式化：窄列游标 (id, phash, dhash)，band 桶只驻留 id，
  峰值内存与图库规模脱钩。
- M-12 候选整行按 IN_CHUNK 分块取，避开 SQLite 绑定变量上限（默认 999）。
"""
import ast
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.db import Database
from app.phash import BAND_BITS, BAND_COUNT, RECALL_GUARANTEE, similar_hash_pairs


ROOT = Path(__file__).resolve().parents[1]


def _dhash_at_distance(value_int, distance, rng):
    """翻 distance 个比特，得到与基准 dHash 汉明距离恰为 distance 的新串。"""
    bits = list(format(value_int, '064b'))
    for pos in rng.sample(range(64), distance):
        bits[pos] = '0' if bits[pos] == '1' else '1'
    return format(int(''.join(bits), 2), '016x')


class BandShapeTests(unittest.TestCase):
    def test_band_geometry(self):
        self.assertEqual((BAND_COUNT, BAND_BITS), (16, 4))
        self.assertEqual(BAND_COUNT * BAND_BITS, 64)
        # 鸽巢下界：差异 ≤ RECALL_GUARANTEE 时必有 ≥1 个 band 相同
        self.assertEqual(RECALL_GUARANTEE, BAND_COUNT - 1)

    def test_band_recall_matches_bruteforce_exactly(self):
        """召回形状换了，结果必须和穷举逐对完全一致：不漏真相似、也不多算。

        数据混合了同图族（与基准差 0/5/12/13/20 位）与无关随机图，
        阈值取 config 默认 12：旧形状（8×8-bit，下界 7）此时退回穷举，
        新形状（16×4-bit，下界 15）走桶——两条路径必须给同一对集合。
        """
        rng = random.Random(20261126)
        base = rng.getrandbits(64)
        records = [dict(id=1, phash='0' * 16, dhash=format(base, '016x'))]
        index = 2
        for distance in (0, 5, 12, 13, 20, 12, 13):
            records.append(dict(id=index, phash='0' * 16, dhash=_dhash_at_distance(base, distance, rng)))
            index += 1
        for _ in range(200):
            records.append(dict(id=index, phash='0' * 16, dhash=format(rng.getrandbits(64), '016x')))
            index += 1
        expected = []
        for i in range(len(records)):
            for j in range(i + 1, len(records)):
                a, b = records[i], records[j]
                if (int(a['dhash'], 16) ^ int(b['dhash'], 16)).bit_count() <= 12:
                    expected.append((a['id'], b['id']))
        pairs, candidate_count = similar_hash_pairs(records, phash_threshold=12, dhash_threshold=12)
        self.assertEqual(pairs, sorted(expected), 'band 召回与穷举逐对结果不一致')
        self.assertGreater(len(pairs), 0, '用例前提丢失：数据里没有真相似对，断言会空转')
        exhaustive = len(records) * (len(records) - 1) // 2
        self.assertLess(candidate_count, exhaustive,
                        f'候选 {candidate_count} 等于穷举 {exhaustive}，桶召回没生效')

    def test_pigeonhole_recall_at_the_boundary(self):
        """距离恰为下界 15 的一对必须进候选（差一个 band 就漏判）。"""
        rng = random.Random(7)
        base = rng.getrandbits(64)
        for _ in range(200):
            near = _dhash_at_distance(base, RECALL_GUARANTEE, rng)
            records = [
                dict(id=1, phash='0' * 16, dhash=format(base, '016x')),
                dict(id=2, phash='0' * 16, dhash=near),
            ]
            pairs, _ = similar_hash_pairs(records, phash_threshold=64, dhash_threshold=RECALL_GUARANTEE)
            self.assertEqual(pairs, [(1, 2)], f'距离 {RECALL_GUARANTEE} 漏判：dhash={near}')

    def test_pairs_are_deterministically_ordered(self):
        """band 候选来自 set；不排序则同库两次扫描的对序不同，回归断言无法稳定。"""
        records = [
            dict(id=1, phash='0' * 16, dhash='0000000000000000'),
            dict(id=2, phash='0' * 16, dhash='0000000000000001'),
            dict(id=3, phash='0' * 16, dhash='0000000000000002'),
        ]
        self.assertEqual(similar_hash_pairs(records, 64, 4)[0], [(1, 2), (1, 3), (2, 3)])

    def test_db_sql_recall_shares_the_constants(self):
        """db.py 的 SQL 召回段不得再出现字面量 15/16/17（评审点名的两处漂移）。"""
        src = (ROOT / 'app' / 'db.py').read_text(encoding='utf-8-sig')
        start = src.index('def hashes_match')
        body = src[start:start + src[start:].index('\n    def ', 200)]
        self.assertIn('RECALL_GUARANTEE', body)
        self.assertIn('BAND_COUNT', body)
        self.assertNotIn("range(1, 17)", body)
        self.assertNotIn('dt <= 15', body)


class HashStreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _add(self, index, status='active', phash='0000000000000001', dhash='0000000000000002'):
        self.db.save_image_and_mark_processed(
            category='c', channel_key='ch', channel_title='t', message_id=index,
            message_date=None, file_path=f'{index}.jpg', sha256=f's{index}',
            phash=phash, dhash=dhash, width=1, height=1, size_bytes=1)
        if status != 'active':
            with self.db.conn:
                self.db.conn.execute("UPDATE images SET status=? WHERE file_path=?",
                                     (status, f'{index}.jpg'))
        return index

    def test_narrow_columns_and_active_only(self):
        keep = self._add(1)
        dup = self._add(2, status='duplicate_similar')
        gone = self._add(3, status='deleted')
        rows = list(self.db.iter_hash_records())
        self.assertEqual([row['id'] for row in rows], [keep])
        self.assertEqual(sorted(rows[0]), ['dhash', 'id', 'phash'],
                         '召回阶段只该驻留这三列，宽行会把整库载入内存')
        self.assertNotIn(dup, [row['id'] for row in rows])
        self.assertNotIn(gone, [row['id'] for row in rows])

    def test_streams_across_batches_without_offset(self):
        ids = [self._add(i) for i in range(1, 12)]
        recorder = _RecordingConn(self.db.conn)
        self.db.conn = recorder
        try:
            got = [row['id'] for row in self.db.iter_hash_records(batch=4)]
        finally:
            self.db.conn = recorder._real
        self.assertEqual(got, ids)  # 11 行、批 4 → 3 批，无重复无遗漏
        selects = [sql for sql, _ in recorder.statements if sql.strip().upper().startswith('SELECT')]
        # 11 行 / 批 4 → 4+4+3，再补一趟空批确认到底（keyset 分页的固定收尾）
        self.assertEqual(len(selects), 4, f'应恰好 3 批 + 1 趟收尾，实际 {len(selects)}')
        for sql in selects:
            self.assertNotIn('OFFSET', sql.upper(), 'keyset 分页不得用 OFFSET')

    def test_lazy_does_not_read_head_when_only_head_consumed(self):
        """生成器必须惰性：只取第一条时不得把后面的批次读出来。"""
        for i in range(1, 21):
            self._add(i)
        recorder = _RecordingConn(self.db.conn)
        self.db.conn = recorder
        try:
            first = next(iter(self.db.iter_hash_records(batch=5)))
            self.assertEqual(len(recorder.statements), 1)
            self.assertEqual(first['id'], 1)
        finally:
            self.db.conn = recorder._real


class GetImagesFullChunkingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')
        with self.db.conn:
            for i in range(1, 1201):
                self.db.conn.execute(
                    "INSERT INTO images(category,channel_key,message_id,file_path,sha256) "
                    "VALUES('c','ch',?,?,?)", (i, f'{i}.jpg', f's{i}'))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_all_ids_returned_and_each_query_capped(self):
        ids = list(range(1, 1201))
        recorder = _RecordingConn(self.db.conn)
        self.db.conn = recorder
        try:
            rows = self.db.get_images_full(ids)
        finally:
            self.db.conn = recorder._real
        self.assertEqual(sorted(rows), ids, '分块后必须仍是完整映射')
        queries = [(sql, params) for sql, params in recorder.statements if ' IN (' in sql]
        self.assertEqual(len(queries), 3, f'1200 id / 500 一块应为 3 次，实际 {len(queries)}')
        for sql, params in queries:
            self.assertLessEqual(len(params), self.db.IN_CHUNK)
            self.assertEqual(sql.count('?'), len(params))

    def test_survives_the_variable_limit(self):
        """SQLite 默认 SQLITE_LIMIT_VARIABLE_NUMBER=999：单条 IN(1200) 直接报
        "too many SQL variables"。分块必须让每条查询的绑定数落在上限之内。"""
        if not hasattr(self.db.conn, 'setlimit'):  # pragma: no cover
            self.skipTest('该 sqlite3 构建不提供 setlimit，无法固化上限场景')
        self.db.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 900)
        self.assertEqual(self.db.conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER), 900)
        self.assertLess(self.db.IN_CHUNK, 900, '分块宽度必须落在上限之内')
        # 非空转对照：不分块的单条 IN(1200) 在这个上限下确实会炸
        placeholders = ','.join('?' * 1200)
        with self.assertRaises(sqlite3.OperationalError):
            self.db.conn.execute(
                f"SELECT id FROM images WHERE id IN ({placeholders})", list(range(1, 1201)))
        rows = self.db.get_images_full(list(range(1, 1201)))
        self.assertEqual(len(rows), 1200)

    def test_empty_duplicates_and_missing(self):
        self.assertEqual(self.db.get_images_full([]), {})
        rows = self.db.get_images_full([5, 5, '7', 999999, None])
        self.assertEqual(sorted(rows), [5, 7], '重复/字符串 id 归一，不存在的 id 静默跳过')


class _RecordingConn:
    def __init__(self, real):
        self._real = real
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((sql, tuple(params)))
        return self._real.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __enter__(self):
        self._real.__enter__()
        return self

    def __exit__(self, *exc):
        return self._real.__exit__(*exc)


class ScanWiringTests(unittest.TestCase):
    """接线护栏：召回段真的走 DB.iter_hash_records，而不是退回 iter_image_records。"""

    def test_do_scan_consumes_the_narrow_stream(self):
        tree = ast.parse((ROOT / 'app' / 'main.py').read_text(encoding='utf-8-sig'))
        scan = next(n for n in tree.body
                    if isinstance(n, ast.AsyncFunctionDef) and n.name == 'scan_similar_all')
        do_scan = next(n for n in ast.walk(scan)
                       if isinstance(n, ast.FunctionDef) and n.name == '_do_scan')
        attrs = {node.attr for node in ast.walk(do_scan) if isinstance(node, ast.Attribute)}
        self.assertIn('iter_hash_records', attrs)
        self.assertNotIn('iter_image_records', attrs,
                         '召回段仍走 13 列宽行迭代，M-10 未落地')
        # 计划段仍按候选分块取整行
        plan = next(n for n in ast.walk(scan)
                    if isinstance(n, ast.FunctionDef) and n.name == '_plan_candidates')
        self.assertIn('get_images_full', {node.attr for node in ast.walk(plan)
                                          if isinstance(node, ast.Attribute)})


if __name__ == '__main__':
    unittest.main()
