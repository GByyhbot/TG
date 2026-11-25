"""Versioned AI queue. Only inference occupies the shared heavy-task slot."""
import asyncio
import hashlib
import json
import time
from pathlib import Path

from . import ai_classify as ai

# 单轮全库分类的模型连续失败上限：达到即中止本轮，失败图保留 pending 待续跑重试。
MAX_CONSECUTIVE_MODEL_FAILURES = 5


def version_for(cfg):
    payload = {'config': cfg, 'model': ai._model_signature(cfg), 'pipeline': 1}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# 队列轮询语句（L-28：命名出来供护栏测试对它做 EXPLAIN QUERY PLAN）。
PENDING_SQL = """
            SELECT i.id, i.file_path, i.channel_title FROM image_ai_results a
            JOIN images i ON i.id=a.image_id
            WHERE a.version=? AND a.state='pending' AND i.id>?
              AND i.status='active'
            UNION ALL
            SELECT i.id, i.file_path, i.channel_title FROM image_ai_results a
            JOIN images i ON i.id=a.image_id
            WHERE a.version=? AND a.state IN ('failed','missing')
              AND a.retry_at<=? AND i.id>? AND i.status='active'
            ORDER BY id LIMIT ?
        """


def pending_rows(db, version, after=0, limit=64):
    db.prepare_ai_queue(version)
    with db._lock:
        # L-28：不再写 INDEXED BY。索引名一旦在迁移里改名/重建，硬绑定会让队列
        # 轮询直接报错；实测（tests/test_concurrency_and_sql.py）无提示时优化器
        # 依旧走 `SEARCH a USING COVERING INDEX idx_ai_queue`。
        return [dict(r) for r in db.conn.execute(
            PENDING_SQL, (version, after, version, time.time(), after, limit))]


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


def queue_summary(db, paused=False, reason='', now=None):
    from .model_runtime import backend_info
    now = time.time() if now is None else now
    with db._lock:
        rows = db.conn.execute("""
            SELECT a.state, COUNT(*) AS count,
                   SUM(CASE WHEN a.retry_at<=? THEN 1 ELSE 0 END) AS due,
                   MIN(CASE WHEN a.retry_at>? THEN a.retry_at END) AS next_retry
            FROM image_ai_results a JOIN images i ON i.id=a.image_id
            WHERE i.status='active' GROUP BY a.state
        """, (now, now)).fetchall()
        error = db.conn.execute("""SELECT a.error FROM image_ai_results a
            JOIN images i ON i.id=a.image_id WHERE i.status='active'
            AND a.state IN ('failed','missing') AND a.error!=''
            ORDER BY a.updated_at DESC LIMIT 1""").fetchone()
    result = dict(pending=0, failed=0, missing=0, retry_waiting=0, retry_due=0,
                  succeeded=0, no_hit=0, next_retry=None, paused=paused,
                  reason=reason or ('已暂停或未启用' if paused else ''), last_error=error[0] if error else '',
                  backend=backend_info().get("backend"))
    for row in rows:
        result[row['state']] = row['count']
        if row['state'] in ('failed', 'missing'):
            result['retry_due'] += row['due']
            result['retry_waiting'] += row['count'] - row['due']
            if row['next_retry'] is not None:
                result['next_retry'] = min(result['next_retry'] or row['next_retry'], row['next_retry'])
    return result


async def classify_pending(db, library, cfg, heavy_lock, cancelled, progress=None, wait_ready=None):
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
            if wait_ready:
                await wait_ready()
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
                    if cancelled():
                        return {**result, 'state': 'paused', 'detail': '任务已暂停或配置已变化，当前图片保留待处理'}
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
            if consecutive >= MAX_CONSECUTIVE_MODEL_FAILURES:
                return {**result, 'state': 'error',
                        'detail': f'模型连续失败 {MAX_CONSECUTIVE_MODEL_FAILURES} 次，稍后自动重试'}
            await asyncio.sleep(0)
    if result['failures']:
        result['state'] = 'partial'
    result['detail'] = f"已处理 {result['scanned']} 张，失败/缺失 {result['failures']} 张"
    return result
