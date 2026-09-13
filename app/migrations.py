"""Idempotent, transactional migration of the legacy review database."""
import sqlite3
from contextlib import closing
from pathlib import Path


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
            dest.execute("INSERT INTO schema_migrations(name) VALUES ('review-merge-v1')")
            dest.commit()
            return {'migrated': count, 'skipped': False}
        finally:
            source.close()
