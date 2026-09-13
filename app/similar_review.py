"""Persistent similarity review and recoverable file moves."""
from contextlib import contextmanager
import os
import errno
import shutil
import sqlite3
import threading
import time
from pathlib import Path

LOCK = threading.RLock()


@contextmanager
def connect(data_dir, db=None):
    path = getattr(db, "path", None) or Path(data_dir) / "collector.db"
    con = sqlite3.connect(str(path), timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS candidates (
            drop_id INTEGER PRIMARY KEY, keep_id INTEGER NOT NULL,
            phash_distance INTEGER, dhash_distance INTEGER, state TEXT DEFAULT 'pending');
        CREATE TABLE IF NOT EXISTS trash (
            image_id INTEGER PRIMARY KEY, file_path TEXT NOT NULL,
            previous_status TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL);
    """)
    try:
        with con:
            yield con
    finally:
        con.close()


def save_candidates(data_dir, candidates):
    with LOCK, connect(data_dir) as con:
        con.execute("DELETE FROM candidates WHERE state='pending'")
        con.executemany("INSERT INTO candidates VALUES (?,?,?,?,'pending') ON CONFLICT(drop_id) DO UPDATE SET keep_id=excluded.keep_id, phash_distance=excluded.phash_distance, dhash_distance=excluded.dhash_distance WHERE candidates.state='pending'", candidates)


def list_items(data_dir, kind):
    with LOCK, connect(data_dir) as con:
        if kind == 'trash':
            return [dict(r) for r in con.execute("SELECT * FROM trash WHERE state IN ('trashed','moving','restoring') ORDER BY created DESC LIMIT 100")]
        return [dict(r) for r in con.execute("SELECT * FROM candidates WHERE state='pending' ORDER BY drop_id LIMIT 100")]


def paths(library_dir, data_dir, image_id, rel):
    root = Path(library_dir).resolve()
    original = (root / rel).resolve()
    if original == root or not original.is_relative_to(root):
        raise ValueError('图片路径超出图库目录')
    recycled = Path(data_dir) / 'recycle-bin' / str(int(image_id)) / 'original'
    return original, recycled


def move_file(source, target):
    try:
        os.replace(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        temporary = target.with_name(target.name + '.partial')
        try:
            with source.open('rb') as src, temporary.open('wb') as dst:
                shutil.copyfileobj(src, dst, 1024*1024)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(temporary, target)
            try:
                source.unlink()
            except Exception:
                target.unlink(missing_ok=True)
                raise
        finally:
            temporary.unlink(missing_ok=True)


def recycle(db, library_dir, data_dir, image_id):
    with LOCK, connect(data_dir, db) as con:
        row = db.get_image_full(int(image_id))
        if not row or row['status'] != 'active':
            raise ValueError('图片已变更，请刷新候选')
        original, target = paths(library_dir, data_dir, image_id, row['file_path'])
        if not original.is_file():
            raise ValueError('原图不存在，无法移入回收站')
        if target.exists():
            raise ValueError('回收站已有该图片，请先恢复')
        target.parent.mkdir(parents=True, exist_ok=True)
        con.execute("INSERT OR REPLACE INTO trash VALUES (?,?,?,'moving',?)", (image_id,row['file_path'],row['status'],time.time()))
        con.commit()  # Durable intent before moving the original.
        try:
            move_file(original, target)
            con.execute("UPDATE images SET status='trashed' WHERE id=?", (image_id,))
            con.execute("UPDATE trash SET state='trashed' WHERE image_id=?", (image_id,))
        except Exception:
            if target.exists() and not original.exists():
                move_file(target, original)
            raise


def restore(db, library_dir, data_dir, image_id):
    with LOCK, connect(data_dir, db) as con:
        row = con.execute('SELECT * FROM trash WHERE image_id=?', (image_id,)).fetchone()
        if not row or row['state'] not in ('trashed','moving','restoring'):
            raise ValueError('图片不在可恢复的回收站中')
        original, target = paths(library_dir, data_dir, image_id, row['file_path'])
        if original.exists() or not target.is_file():
            raise ValueError('恢复路径已存在或回收文件缺失')
        con.execute("UPDATE trash SET state='restoring' WHERE image_id=?", (image_id,))
        con.commit()
        original.parent.mkdir(parents=True, exist_ok=True)
        move_file(target, original)
        try:
            con.execute('UPDATE images SET status=? WHERE id=?', (row['previous_status'], image_id))
            con.execute("UPDATE trash SET state='restored' WHERE image_id=?", (image_id,))
        except Exception:
            move_file(original, target)
            raise


def decide(db, library_dir, data_dir, image_id, action):
    with LOCK, connect(data_dir, db) as con:
        if action == 'restore':
            return restore(db, library_dir, data_dir, image_id)
        row = con.execute("SELECT * FROM candidates WHERE drop_id=? AND state='pending'", (image_id,)).fetchone()
        if not row:
            raise ValueError('候选已处理，请刷新')
        if action == 'recycle':
            keep = db.get_image_full(row['keep_id'])
            if not keep or keep['status'] != 'active' or not paths(library_dir,data_dir,keep['id'],keep['file_path'])[0].is_file():
                raise ValueError('建议保留的图片已不存在，请重新扫描')
            recycle(db, library_dir, data_dir, image_id)
        elif action != 'keep':
            raise ValueError('不支持的操作')
        con.execute('UPDATE candidates SET state=? WHERE drop_id=?', (action,image_id))


def maintain(db, library_dir, data_dir, now=None):
    """Reconcile interrupted moves, then expire originals after seven days."""
    now = time.time() if now is None else now
    with LOCK, connect(data_dir, db) as con:
        for row in con.execute("SELECT * FROM trash WHERE state IN ('moving','restoring','trashed')").fetchall():
            original, target = paths(library_dir,data_dir,row['image_id'],row['file_path'])
            if original.is_file() and not target.exists():
                state, status = 'restored', row['previous_status']
            elif target.is_file() and not original.exists():
                state, status = 'trashed', 'trashed'
            else:
                continue  # Never guess if files are missing or duplicated.
            con.execute('UPDATE images SET status=? WHERE id=?',(status,row['image_id']))
            if state == 'trashed' and now - row['created'] >= 7*86400:
                target.unlink()
                thumb = Path(data_dir) / 'thumbs' / (row['file_path'] + '.webp')
                thumb_root = (Path(data_dir) / 'thumbs').resolve()
                if thumb.resolve().is_relative_to(thumb_root):
                    thumb.unlink(missing_ok=True)
                state = 'expired'  # Keep the image row and hashes to prevent recollection.
            con.execute('UPDATE trash SET state=? WHERE image_id=?',(state,row['image_id']))


def backup(data_dir, keep=7):
    folder = Path(data_dir) / 'review-backups'
    folder.mkdir(exist_ok=True)
    target = folder / ('review-' + time.strftime('%Y%m%d-%H%M%S') + '.db')
    with LOCK, connect(data_dir) as source:
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
    for old in sorted(folder.glob('review-*.db'), key=lambda p:p.stat().st_mtime, reverse=True)[max(1,keep):]:
        old.unlink()
