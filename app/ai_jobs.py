"""Versioned AI queue. Only inference occupies the shared heavy-task slot."""
import asyncio
import hashlib
import json
import time
from pathlib import Path

from . import ai_classify as ai


def version_for(cfg):
    payload = {'config': cfg, 'model': ai._model_signature(cfg), 'pipeline': 1}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def pending_rows(db, version, after=0, limit=64):
    db.prepare_ai_queue(version)
    with db._lock:
        return [dict(r) for r in db.conn.execute("""
            SELECT i.* FROM image_ai_results a INDEXED BY idx_ai_queue
            JOIN images i ON i.id=a.image_id
            WHERE a.version=? AND a.state='pending' AND i.id>?
              AND i.status='active'
            UNION ALL
            SELECT i.* FROM image_ai_results a INDEXED BY idx_ai_queue
            JOIN images i ON i.id=a.image_id
            WHERE a.version=? AND a.state IN ('failed','missing')
              AND a.retry_at<=? AND i.id>? AND i.status='active'
            ORDER BY id LIMIT ?
        """, (version, after, version, time.time(), after, limit))]


def record_result(db, image_id, version, state, tags=(), error=''):
    """Commit AI labels and completion together; preserve manual/rule sources."""
    with db._lock, db.conn:
        row = db.conn.execute("SELECT tags FROM images WHERE id=? AND status='active'", (image_id,)).fetchone()
        if row is None:
            return
        old = db.conn.execute('SELECT attempts,version FROM image_ai_results WHERE image_id=?', (image_id,)).fetchone()
        attempts = old['attempts'] + 1 if old and old['version'] == version else 1
        success = state in ('succeeded', 'no_hit')
        if success:
            tracked = db.conn.execute('SELECT 1 FROM image_tag_sources WHERE image_id=? LIMIT 1', (image_id,)).fetchone()
            if not tracked:
                db.conn.executemany('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                                    [(image_id, t.strip(), 'legacy') for t in row['tags'].split(',') if t.strip()])
            db.conn.execute("DELETE FROM image_tag_sources WHERE image_id=? AND source='ai'", (image_id,))
            db.conn.executemany('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                                [(image_id, t, 'ai') for t in dict.fromkeys(tags)])
            merged = ','.join(r[0] for r in db.conn.execute(
                'SELECT DISTINCT tag FROM image_tag_sources WHERE image_id=? ORDER BY tag', (image_id,)))
            db.conn.execute('UPDATE images SET tags=?,ai_scanned=1 WHERE id=?', (merged, image_id))
        else:
            db.conn.execute('UPDATE images SET ai_scanned=0 WHERE id=?', (image_id,))
        retry_at = 0 if success else time.time() + min(3600, 60 * 2 ** min(attempts - 1, 6))
        db.conn.execute("""INSERT INTO image_ai_results(image_id,version,state,attempts,error,retry_at)
            VALUES (?,?,?,?,?,?) ON CONFLICT(image_id) DO UPDATE SET
            version=excluded.version,state=excluded.state,attempts=excluded.attempts,
            error=excluded.error,retry_at=excluded.retry_at,updated_at=CURRENT_TIMESTAMP
        """, (image_id, version, state, attempts, str(error)[:500], retry_at))


async def classify_pending(db, library, cfg, heavy_lock, cancelled, progress=None):
    result = {'state': 'ok', 'scanned': 0, 'updated': 0, 'failures': 0, 'no_hits': 0}
    if not cfg.get('enabled', True):
        return {**result, 'state': 'paused', 'detail': 'AI 分类未启用'}
    version = version_for(cfg)
    use_model = ai.clip_model_configured(cfg)
    allowed = ai.get_label_names(cfg)
    after = 0
    consecutive = 0
    root = Path(library).resolve()

    def infer(row, path):
        tags = ai.local_classify(path, filename=path.name, channel=row.get('channel_title') or '',
                                 rules=cfg.get('keywords') or [], allowed=allowed)
        if use_model:
            analysis = ai.clip_analyze(path, cfg)
            if not analysis.get('ok'):
                raise RuntimeError(analysis.get('error') or 'CLIP 推理失败')
            tags = list(dict.fromkeys([*tags, *(analysis.get('tags') or [])]))
        return tags

    while rows := pending_rows(db, version, after):
        for row in rows:
            if cancelled():
                return {**result, 'state': 'paused', 'detail': '已暂停，剩余图片保留待处理'}
            after = row['id']
            path = (root / row['file_path']).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                record_result(db, after, version, 'missing', error='原图缺失或路径无效')
                result['failures'] += 1
            else:
                try:
                    async with heavy_lock:
                        if cancelled():
                            return {**result, 'state': 'paused', 'detail': '已暂停'}
                        # Drain the thread before releasing the lock on shutdown.
                        work = asyncio.create_task(asyncio.to_thread(infer, row, path))
                        try:
                            tags = await asyncio.shield(work)
                        except asyncio.CancelledError:
                            await work
                            raise
                    record_result(db, after, version, 'succeeded' if tags else 'no_hit', tags)
                    result['updated'] += bool(tags)
                    result['no_hits'] += not bool(tags)
                    consecutive = 0
                except Exception as exc:
                    record_result(db, after, version, 'failed', error=str(exc))
                    result['failures'] += 1
                    consecutive += 1
            result['scanned'] += 1
            if progress:
                progress(dict(result))
            if consecutive >= 5:
                return {**result, 'state': 'error', 'detail': '模型连续失败 5 次，稍后自动重试'}
            await asyncio.sleep(0)
    if result['failures']:
        result['state'] = 'partial'
    result['detail'] = f"已处理 {result['scanned']} 张，失败/缺失 {result['failures']} 张"
    return result
