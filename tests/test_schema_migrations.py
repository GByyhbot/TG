# -*- coding: utf-8 -*-
"""M-21：一次性结构迁移收进单一有序清单（批次 5）。

此前迁移分三处——Database.__init__ 的内联 PRAGMA+ALTER、同处 executescript 的建表
与触发器、以及 migrations.migrate_review 自带的 schema_migrations 门闩。三处各自
为政：新连接不重跑补列、无统一台账、加一条迁移看不出排在哪一步。本模块锁定清单
本身（顺序、幂等、标记语义）与「__init__ 不再内联 DDL」的护栏。
"""
import ast
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

from app import migrations
from app.db import Database


ROOT = Path(__file__).resolve().parents[1]

# 老镜像里 images 的原始形状（后续列都是运行期 ALTER 出来的）
LEGACY_IMAGES = """
CREATE TABLE images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    channel_key TEXT NOT NULL,
    channel_title TEXT,
    message_id INTEGER NOT NULL,
    message_date TEXT,
    file_path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL UNIQUE,
    phash TEXT,
    tags TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    width INTEGER,
    height INTEGER,
    size_bytes INTEGER,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(channel_key, message_id)
);
"""


class RegistryShapeTests(unittest.TestCase):
    def test_ordered_names(self):
        names = [m.name for m in migrations.MIGRATIONS]
        self.assertEqual(names, [
            'images-columns-v1',
            'review-merge-v1',
            'ai-queue-v1',
            'tag-sources-backfill-v1',
            'junk-review-v1',
        ])
        # 顺序护栏：补列必须最先，否则 SCHEMA_INDEXES 引用 status/dhash 时建不起来
        self.assertEqual(names[0], 'images-columns-v1')

    def test_names_unique_and_documented(self):
        names = [m.name for m in migrations.MIGRATIONS]
        self.assertEqual(len(names), len(set(names)))
        for migration in migrations.MIGRATIONS:
            self.assertTrue(callable(migration.apply), migration.name)
            self.assertTrue(migration.note.strip(), f'{migration.name} 缺一句用途说明')


class LegacyDatabaseUpgradeTests(unittest.TestCase):
    """真升级：老形状库经 Database() 打开后必须补齐列、索引与迁移台账。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'collector.db'
        conn = sqlite3.connect(self.path)
        conn.execute(LEGACY_IMAGES)
        conn.execute("INSERT INTO images(category,channel_key,message_id,file_path,sha256,tags) "
                     "VALUES('c','ch',1,'1.jpg','s1','人像,夜景')")
        conn.commit()
        conn.close()
        self.db = Database(self.path)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_all_columns_added(self):
        cols = {row[1] for row in self.db.conn.execute("PRAGMA table_info(images)")}
        for name, _ddl in migrations.IMAGE_COLUMNS:
            self.assertIn(name, cols, f'标记写了但列没补：{name}')

    def test_step_reports_only_the_columns_it_actually_added(self):
        """补列步骤自报 added，且对已补齐的库重跑必须是空操作（幂等）。"""
        temp = tempfile.TemporaryDirectory()
        conn = sqlite3.connect(Path(temp.name) / 'legacy.db')
        conn.row_factory = sqlite3.Row
        conn.executescript(migrations.REVIEW_SCHEMA + LEGACY_IMAGES)
        try:
            db = Database.from_conn(conn)
            first = migrations.MIGRATIONS[0].apply(db)   # 这条老库只有 favorite/tags
            self.assertEqual(sorted(first['added']),
                             ['ai_scanned', 'dhash', 'junk_scanned', 'status'])
            self.assertEqual(migrations.MIGRATIONS[0].apply(db)['added'], [])
        finally:
            conn.close()
            temp.cleanup()

    def test_column_defaults_backfill_existing_row(self):
        row = self.db.conn.execute(
            "SELECT favorite,tags,status,junk_scanned,ai_scanned FROM images WHERE id=1").fetchone()
        self.assertEqual(tuple(row), (0, '人像,夜景', 'active', 0, 0))

    def test_indexes_created_for_added_columns(self):
        import re
        indexed = {row[1] for row in self.db.conn.execute("PRAGMA index_list(images)")}
        for statement in migrations.IMAGE_COLUMN_INDEXES:
            name = re.search(r'EXISTS\s+(\w+)', statement).group(1)
            self.assertIn(name, indexed, statement)

    def test_markers_recorded_in_order(self):
        rows = self.db.conn.execute(
            "SELECT name, applied_at FROM schema_migrations").fetchall()
        applied = {row['name'] for row in rows}
        self.assertIn('images-columns-v1', applied)
        self.assertIn('tag-sources-backfill-v1', applied)
        self.assertIn('junk-review-v1', applied)
        # 旧库文件不存在 → review-merge 本轮不适用，不得留下「已迁移」假标记
        self.assertNotIn('review-merge-v1', applied)
        for row in rows:
            self.assertTrue(row['applied_at'], f'{row["name"]} 没有 applied_at')

    def test_legacy_tag_backfilled_into_normalized_table(self):
        tags = sorted(row['tag'] for row in self.db.conn.execute(
            "SELECT tag,source FROM image_tag_sources WHERE image_id=1"))
        self.assertEqual(tags, ['人像', '夜景'])

    def test_rerun_is_a_noop(self):
        before = self.db.conn.execute(
            "SELECT COUNT(*) c FROM schema_migrations").fetchone()['c']
        self.assertEqual(migrations.run_migrations(self.db), {})
        after = self.db.conn.execute(
            "SELECT COUNT(*) c FROM schema_migrations").fetchone()['c']
        self.assertEqual((before, after), (before, before))


class ReviewMergeStepTests(unittest.TestCase):
    def test_legacy_review_db_merged_and_marked(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        target = root / 'collector.db'
        legacy = root / 'similar-review.db'
        with closing(sqlite3.connect(legacy)) as lc, lc:
            lc.executescript(migrations.REVIEW_SCHEMA)
            lc.execute("INSERT INTO candidates(drop_id,keep_id,phash_distance,dhash_distance,state) "
                       "VALUES(9,8,1,2,'pending')")
        # 合并发生在 Database() 构造期（清单里的一项），不是二次调用
        db = Database(target)
        try:
            self.assertIn('review-merge-v1', [m.name for m in migrations.MIGRATIONS])
            row = db.conn.execute(
                "SELECT keep_id,state FROM candidates WHERE drop_id=9").fetchone()
            self.assertEqual((row['keep_id'], row['state']), (8, 'pending'))
            marked = db.conn.execute(
                "SELECT 1 FROM schema_migrations WHERE name='review-merge-v1'").fetchone()
            self.assertIsNotNone(marked)
        finally:
            db.close()
            temp.cleanup()


class MarkerAtomicityTests(unittest.TestCase):
    def test_failed_step_leaves_no_marker(self):
        """步骤抛错时不得写标记——否则下次启动跳过，库里永久缺结构。"""
        temp = tempfile.TemporaryDirectory()
        db = Database(Path(temp.name) / 'collector.db')
        db.conn.execute("DELETE FROM schema_migrations WHERE name='junk-review-v1'")
        db.conn.commit()
        original = migrations.MIGRATIONS
        boom = migrations.Migration('junk-review-v1', lambda _db: (_ for _ in ()).throw(
            RuntimeError('模拟迁移失败')), '测试注入')
        try:
            migrations.MIGRATIONS = (boom,)
            with self.assertRaises(RuntimeError):
                migrations.run_migrations(db)
            self.assertIsNone(db.conn.execute(
                "SELECT 1 FROM schema_migrations WHERE name='junk-review-v1'").fetchone())
            # 对照：正常步骤跑完必须有标记（证明上一条不是断言空转）
            migrations.MIGRATIONS = original
            migrations.run_migrations(db)
            self.assertIsNotNone(db.conn.execute(
                "SELECT 1 FROM schema_migrations WHERE name='junk-review-v1'").fetchone())
        finally:
            migrations.MIGRATIONS = original
            db.close()
            temp.cleanup()

    def test_skip_sentinel_not_recorded(self):
        temp = tempfile.TemporaryDirectory()
        db = Database(Path(temp.name) / 'collector.db')
        original = migrations.MIGRATIONS
        try:
            migrations.MIGRATIONS = (migrations.Migration('never-v1', lambda _db: migrations.SKIP),)
            self.assertEqual(migrations.run_migrations(db), {})
            self.assertIsNone(db.conn.execute(
                "SELECT 1 FROM schema_migrations WHERE name='never-v1'").fetchone())
        finally:
            migrations.MIGRATIONS = original
            db.close()
            temp.cleanup()


class NoInlineDdlTests(unittest.TestCase):
    """护栏：结构迁移只允许出现在 migrations.MIGRATIONS 里。"""

    DDL_TOKENS = ('ALTER TABLE', 'CREATE TABLE', 'CREATE INDEX', 'CREATE TRIGGER')

    def _init_body(self):
        tree = ast.parse((ROOT / 'app' / 'db.py').read_text(encoding='utf-8-sig'))
        cls = next(n for n in tree.body
                   if isinstance(n, ast.ClassDef) and n.name == 'Database')
        init = next(n for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == '__init__')
        return [node.value for node in ast.walk(init)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)]

    def test_init_has_no_inline_ddl(self):
        offenders = [text for text in self._init_body()
                     if any(token in text.upper() for token in self.DDL_TOKENS)]
        self.assertEqual(offenders, [], f'Database.__init__ 里又出现内联 DDL：{offenders}')

    def test_init_runs_the_registry_once(self):
        calls = [node for node in ast.walk(self._init_fn())
                 if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'run_migrations']
        self.assertEqual(len(calls), 1)
        self.assertEqual(ast.unparse(calls[0].args[0]), 'self')

    def _init_fn(self):
        tree = ast.parse((ROOT / 'app' / 'db.py').read_text(encoding='utf-8-sig'))
        cls = next(n for n in tree.body
                   if isinstance(n, ast.ClassDef) and n.name == 'Database')
        return next(n for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == '__init__')

    def test_guardrail_is_not_vacuous(self):
        """控制组：同样的扫描在 migrations.py 里必须命中 DDL，否则断言形同虚设。"""
        text = (ROOT / 'app' / 'migrations.py').read_text(encoding='utf-8')
        self.assertTrue(any(token in text for token in self.DDL_TOKENS))


if __name__ == '__main__':
    unittest.main()
