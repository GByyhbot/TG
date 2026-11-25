"""Idempotent, transactional migration of the legacy review database."""
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

REVIEW_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    drop_id INTEGER PRIMARY KEY, keep_id INTEGER NOT NULL,
    phash_distance INTEGER, dhash_distance INTEGER, state TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS trash (
    image_id INTEGER PRIMARY KEY, file_path TEXT NOT NULL,
    previous_status TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_candidates_state ON candidates(state);
CREATE INDEX IF NOT EXISTS idx_trash_state ON trash(state);
CREATE TABLE IF NOT EXISTS schema_migrations (
    name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
"""


# =====================================================
# M-21：一次性结构迁移的唯一清单
# =====================================================
#
# 此前迁移分三处：Database.__init__ 里的内联 PRAGMA+ALTER、同处 executescript
# 的建表/建触发器、以及本文件带 schema_migrations 门闩的 migrate_review。三处
# 各自为政，没有顺序声明也没有统一台账，导致：
#   · 新连接（webapi / similar_review）不会重跑补列，读老镜像的库时行为不一致；
#   · 想知道「这个库到底迁过什么」只能翻代码；
#   · 加一条迁移要选地方放，评审时看不出它排在哪一步。
# 现在所有一次性迁移都是 MIGRATIONS 里的一项：顺序即执行顺序，
# schema_migrations(name) 即台账，Database.__init__ 只调用 run_migrations()。
#
# 约束（评审要求，勿绕过）：
#   1. 每项必须幂等——步骤自带事务，跑两次与跑一次结果相同；
#   2. 标记行只在步骤成功返回后写入（步骤幂等，故中途崩溃下次重跑即可）；
#   3. 步骤返回 SKIP 表示「本轮条件不满足」（如旧库文件还没出现），
#      不写标记，下次启动再判；
#   4. images-columns-v1 必须排在最前：SCHEMA_INDEXES 里引用 status/dhash 等列，
#      老库缺列时索引建不起来。
# =====================================================

SKIP = object()

# images 表的历史补列清单：(列名, 列定义)。新库 SCHEMA_TABLES 已含同名列，
# 两处必须一致，否则标记写完仍然缺列（评审点名的「标记写了但列没补」场景）。
IMAGE_COLUMNS = (
    ("favorite", "INTEGER NOT NULL DEFAULT 0"),
    ("tags", "TEXT NOT NULL DEFAULT ''"),
    ("dhash", "TEXT"),
    ("status", "TEXT NOT NULL DEFAULT 'active'"),
    ("junk_scanned", "INTEGER NOT NULL DEFAULT 0"),
    ("ai_scanned", "INTEGER NOT NULL DEFAULT 0"),
)
IMAGE_COLUMN_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_images_junk_scanned ON images(junk_scanned)",
    "CREATE INDEX IF NOT EXISTS idx_images_ai_scanned ON images(ai_scanned)",
    "CREATE INDEX IF NOT EXISTS idx_images_favorite ON images(favorite)",
    "CREATE INDEX IF NOT EXISTS idx_images_dhash ON images(dhash)",
)

AI_QUEUE_DDL = """
CREATE TABLE IF NOT EXISTS image_ai_results (
    image_id INTEGER PRIMARY KEY, version TEXT NOT NULL,
    state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '', retry_at REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_ai_retry ON image_ai_results(state,retry_at);
CREATE INDEX IF NOT EXISTS idx_ai_queue
    ON image_ai_results(version,state,retry_at,image_id);
CREATE TABLE IF NOT EXISTS ai_queue_meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS images_ai_enqueue
AFTER INSERT ON images BEGIN
    INSERT OR IGNORE INTO image_ai_results
        (image_id,version,state,attempts,error,retry_at)
    VALUES (
        NEW.id,
        COALESCE((SELECT value FROM ai_queue_meta WHERE key='version'), ''),
        'pending', 0, '', 0
    );
END;
"""


def _apply_image_columns(db):
    """补 images 的历史列与对应索引（新库为 no-op）。"""
    existing = {row[1] for row in db.conn.execute("PRAGMA table_info(images)").fetchall()}
    added = [name for name, _ddl in IMAGE_COLUMNS if name not in existing]
    with db._lock, db.conn:
        for name in added:
            declaration = dict(IMAGE_COLUMNS)[name]
            db.conn.execute(f"ALTER TABLE images ADD COLUMN {name} {declaration}")
        for statement in IMAGE_COLUMN_INDEXES:
            db.conn.execute(statement)
    return {'added': added}


def _apply_review_merge(db):
    """合并旧的 similar-review 库；文件不存在时本轮不适用（条件可能后变）。"""
    result = migrate_review(db.path)
    return SKIP if result.get('skipped') else result


def _apply_ai_queue(db):
    with db._lock, db.conn:
        db.conn.executescript(AI_QUEUE_DDL)
    return {'tables': ['image_ai_results', 'ai_queue_meta', 'images_ai_enqueue']}


def _apply_tag_sources_backfill(db):
    """把 images.tags 里的历史标签灌进规范化表 image_tag_sources。

    全表 NOT EXISTS 扫描只在未迁移过的库上跑一次（清单门闩），
    不再每次启动都扫全表。
    """
    with db._lock, db.conn:
        rows = db.conn.execute("""
            SELECT id, tags FROM images i
            WHERE TRIM(COALESCE(tags, ''))!=''
              AND NOT EXISTS (
                SELECT 1 FROM image_tag_sources s WHERE s.image_id=i.id
              )
        """).fetchall()
        db.conn.executemany(
            "INSERT OR IGNORE INTO image_tag_sources(image_id,tag,source) VALUES (?,?, 'legacy')",
            (
                (row["id"], tag.strip())
                for row in rows
                for tag in str(row["tags"] or "").split(",")
                if tag.strip()
            ),
        )
    return {'scanned': len(rows)}


def _apply_junk_review(db):
    db.ensure_junk_review()
    return {'table': 'junk_review'}


@dataclass(frozen=True)
class Migration:
    name: str
    apply: Callable[[object], object]
    note: str = ""


MIGRATIONS: tuple[Migration, ...] = (
    Migration('images-columns-v1', _apply_image_columns, '必须先于 SCHEMA_INDEXES'),
    Migration('review-merge-v1', _apply_review_merge, '旧 similar-review.db 合并'),
    Migration('ai-queue-v1', _apply_ai_queue, 'AI 队列表与入队触发器'),
    Migration('tag-sources-backfill-v1', _apply_tag_sources_backfill, '历史标签灌入规范化表'),
    Migration('junk-review-v1', _apply_junk_review, '垃圾图决策表'),
)


def run_migrations(db):
    """按 MIGRATIONS 顺序执行尚未记录的迁移，返回本轮应用结果 {name: result}。

    步骤自带事务、且都在标记写入之前完成，因此崩溃后重跑仍然安全（幂等）。
    """
    with db._lock:
        db.conn.executescript(REVIEW_SCHEMA)  # 标记表必须最先就位（幂等）
        done = {row[0] for row in db.conn.execute("SELECT name FROM schema_migrations").fetchall()}
    applied = {}
    for migration in MIGRATIONS:
        if migration.name in done:
            continue
        result = migration.apply(db)
        if result is SKIP:
            log.info("迁移 %s 本轮不适用，下次启动再判", migration.name)
            continue
        with db._lock, db.conn:
            db.conn.execute(
                "INSERT INTO schema_migrations(name) VALUES(?) "
                "ON CONFLICT(name) DO NOTHING",
                (migration.name,),
            )
        applied[migration.name] = result
        log.info("数据库迁移完成：%s%s", migration.name,
                 f" {result}" if isinstance(result, dict) else "")
    return applied


def migrate_review(target_path, legacy_path=None):
    """Merge missing rows; conflicting rows abort without changing either source.

    The old file remains available as evidence/backup. A committed marker, rather
    than renaming a possibly open SQLite database, prevents re-import on restart.
    """
    target_path = Path(target_path).resolve()
    legacy_path = Path(legacy_path or target_path.parent / 'similar-review.db').resolve()
    with closing(sqlite3.connect(target_path, timeout=30)) as dest, dest:
        dest.executescript(REVIEW_SCHEMA)
        if not legacy_path.is_file() or legacy_path == target_path:
            return {'migrated': 0, 'skipped': True}
        if dest.execute("SELECT 1 FROM schema_migrations WHERE name='review-merge-v1'").fetchone():
            return {'migrated': 0, 'skipped': True}
        source = sqlite3.connect(legacy_path.as_uri() + '?mode=ro', uri=True, timeout=30)
        try:
            source.execute('BEGIN')
            dest.execute('BEGIN IMMEDIATE')
            tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            count = 0
            for table, key, columns in (
                ('candidates', 'drop_id', 'drop_id,keep_id,phash_distance,dhash_distance,state'),
                ('trash', 'image_id', 'image_id,file_path,previous_status,state,created'),
            ):
                if table not in tables:
                    continue
                for row in source.execute(f'SELECT {columns} FROM {table}'):
                    current = dest.execute(f'SELECT {columns} FROM {table} WHERE {key}=?', (row[0],)).fetchone()
                    if current is not None and current != row:
                        raise RuntimeError(f'回收站迁移冲突：{table} id={row[0]}；保留原库，请先核对记录')
                    if current is None:
                        dest.execute(f'INSERT INTO {table} ({columns}) VALUES ({",".join("?" for _ in row)})', row)
                        count += 1
                    if dest.execute(f'SELECT {columns} FROM {table} WHERE {key}=?', (row[0],)).fetchone() != row:
                        raise RuntimeError('回收站迁移校验失败')
            # 标记由本函数写（直接调用方也走这里）；run_migrations 用 OR IGNORE 兼容
            dest.execute("INSERT OR IGNORE INTO schema_migrations(name) VALUES ('review-merge-v1')")
            dest.commit()
            return {'migrated': count, 'skipped': False}
        finally:
            source.close()
