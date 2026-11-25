# -*- coding: utf-8 -*-
"""M-25 标签规则全库应用：无变化的行不再写事务，计数以真正合并结果为准。

原写法每张图都执行一次 set_tags（5 条语句的写事务），且「是否更新」由另一套
merge_tags 口径算出（与 db 的多来源合并并不等价）；收尾 wal_checkpoint 裸调用。
"""
import ast
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

from app.db import Database

MAIN_SRC = (Path(__file__).resolve().parents[1] / 'app' / 'main.py').read_text(encoding='utf-8-sig')
MAIN_TREE = ast.parse(MAIN_SRC)


def _top(fn_name):
    for n in MAIN_TREE.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn_name:
            return n
    raise AssertionError(f'main.py 缺少 {fn_name}')


def _calls_named(node, name):
    """节点范围内对 name 的调用（裸名与 obj.name 两种写法都算）。"""
    hits = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        f = sub.func
        if (isinstance(f, ast.Name) and f.id == name) or (isinstance(f, ast.Attribute) and f.attr == name):
            hits.append(sub)
    return hits


class TagsOfSourceTests(unittest.TestCase):
    """新增的只读口径必须与 set_tags 真正落库的来源集合一致。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 't.db')
        self.db.save_image_and_mark_processed(
            category='c', channel_key='ch', channel_title='t', message_id=1,
            message_date=None, file_path='1.jpg', sha256='s1',
            phash=None, dhash=None, width=1, height=1, size_bytes=1)
        self.image_id = self.db.conn.execute(
            "SELECT id FROM images WHERE file_path='1.jpg'").fetchone()['id']

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_matches_what_set_tags_wrote(self):
        self.assertEqual(self.db.tags_of_source(self.image_id, 'rule'), [])
        self.db.set_tags(self.image_id, 'b,a', source='rule')
        self.assertEqual(self.db.tags_of_source(self.image_id, 'rule'), ['a', 'b'])

    def test_other_sources_not_leaked(self):
        self.db.set_tags(self.image_id, 'manual-one', source='manual')
        self.db.set_tags(self.image_id, 'rule-one', source='rule')
        self.assertEqual(self.db.tags_of_source(self.image_id, 'rule'), ['rule-one'])

    def test_unknown_image_is_empty(self):
        self.assertEqual(self.db.tags_of_source(999999, 'rule'), [])


class _StubDB:
    """记录写事务次数的假库：只实现 worker 用到的三个方法。"""

    def __init__(self, rule_tags=None, merged=None, checkpoint_error=None):
        self.rule_tags = {k: sorted(v) for k, v in (rule_tags or {}).items()}
        self.merged = dict(merged or {})
        self.writes = []
        self.checkpoints = 0
        self.checkpoint_error = checkpoint_error

    def tags_of_source(self, image_id, source='rule'):
        return list(self.rule_tags.get(image_id, []))

    def set_tags(self, image_id, tags, source='manual'):
        values = sorted({t.strip() for t in str(tags or '').split(',') if t.strip()})
        self.writes.append((image_id, tuple(values), source))
        self.rule_tags[image_id] = values
        return self.merged.get(image_id, values)

    def checkpoint(self, *a):
        self.checkpoints += 1
        if self.checkpoint_error:
            raise self.checkpoint_error


def _run(rows, rule_tags=None, merged=None, checkpoint_error=None):
    """用真实 worker 源码跑一遍。rows: [(id, status, tags_csv, matched_tags)]。"""
    queue = deque(tags for _, _, _, tags in rows)
    db = _StubDB(rule_tags=rule_tags, merged=merged, checkpoint_error=checkpoint_error)
    tag_rules = mock.Mock()
    tag_rules.match_tags = lambda rules, **kw: queue.popleft()
    env = {
        'get_tag_rules': lambda: ['rule-spec'],
        'iter_image_records': lambda: [
            {'id': i, 'status': s, 'tags': g, 'category': 'c', 'channel_key': 'ch',
             'message_date': '', 'width': 1, 'height': 1, 'size_bytes': 1}
            for i, s, g, _ in rows],
        'DB': db,
        'log': mock.Mock(),
        '_tag_rules': tag_rules,
    }
    exec(compile(ast.Module(body=[_top('_apply_tag_rules_worker')], type_ignores=[]),
                 'main.py', 'exec'), env)
    scanned, updated = env['_apply_tag_rules_worker']()
    return scanned, updated, db


class ApplyTagRulesWorkerTests(unittest.TestCase):
    def test_unchanged_row_skips_write_transaction(self):
        # 缓存已含规则标签、库里 rule 来源就是这两个 → 不该再写一次事务
        scanned, updated, db = _run([(1, 'active', 'a,b', ['a', 'b'])],
                                    rule_tags={1: ['a', 'b']})
        self.assertEqual(scanned, 1)
        self.assertEqual(db.writes, [], 'M-25：无变化的行仍被写了一次事务')
        self.assertEqual(updated, 0)

    def test_new_tag_writes_and_counts(self):
        scanned, updated, db = _run([(1, 'active', 'a', ['a', 'b'])], rule_tags={1: ['a']})
        self.assertEqual(db.writes, [(1, ('a', 'b'), 'rule')])
        self.assertEqual(updated, 1)

    def test_shrunk_rule_still_writes_so_stale_tag_is_removed(self):
        # 缓存里 a/b 都在（子集判定会放行），但库里 rule 来源仍是 a,b → 必须照写，
        # 否则规则收窄后旧标签永远清不掉。
        scanned, updated, db = _run([(1, 'active', 'a,b', ['a'])], rule_tags={1: ['a', 'b']})
        self.assertEqual(db.writes, [(1, ('a',), 'rule')])

    def test_count_uses_merged_result(self):
        # 库里 rule 来源为空（首次），合并后与缓存相同 → 写一次但不算「更新」
        scanned, updated, db = _run([(1, 'active', 'a', ['a'])],
                                    rule_tags={}, merged={1: ['a']})
        self.assertEqual(len(db.writes), 1, '首次建立来源记录应写一次')
        self.assertEqual(updated, 0, 'M-25：updated 应以 set_tags 返回的合并结果为准')

    def test_non_active_rows_not_scanned(self):
        scanned, updated, db = _run([(1, 'deleted', '', ['a'])])
        self.assertEqual((scanned, db.writes), (0, []))

    def test_checkpoint_failure_does_not_abort(self):
        scanned, updated, db = _run([(1, 'active', 'a', ['a', 'b'])], rule_tags={1: ['a']},
                                    checkpoint_error=OSError('disk busy'))
        self.assertEqual((scanned, updated), (1, 1))
        self.assertEqual(db.checkpoints, 1)

    def test_worker_has_no_merge_tags_call(self):
        # 口径统一到 set_tags 的返回值后，worker 里不应再出现第二套 merge_tags
        self.assertEqual(_calls_named(_top('_apply_tag_rules_worker'), 'merge_tags'), [],
                         'M-25：仍在用 merge_tags 另算一遍是否变化')

    def test_checkpoint_is_guarded(self):
        guarded = any(isinstance(node, ast.Try) and node.handlers
                      and _calls_named(node, 'checkpoint')
                      for node in ast.walk(_top('_apply_tag_rules_worker')))
        self.assertTrue(guarded, 'M-25：wal_checkpoint 未单独兜底')


if __name__ == '__main__':
    unittest.main()
