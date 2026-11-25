"""Persistent similarity review and recoverable file moves."""
from contextlib import contextmanager
import atexit
import logging
import os
import errno
import shutil
import sqlite3
import threading
import time
from pathlib import Path

LOCK = threading.RLock()
log = logging.getLogger("similar_review")

# 回收站保留天数（与 maintain() 的 7*86400 过期阈值一致；供列表接口下发页面换算剩余天数）
RETAIN_DAYS = 7

# M17：回收站分页大小。7 天窗口内可达数百至上千张，全量返回时前端要一次性建出
# 同样数量的 DOM；60 张约等于两屏，和图库页的 pageSize 对齐。
TRASH_PAGE_SIZE = 60
TRASH_STATES = ('trashed', 'moving', 'restoring')


# 连接复用缓存（键=库文件路径）：调用方全部持有模块 LOCK，串行访问；
# DDL 每连接只跑一次，不再每次调用新建连接 + 全量建表（C12）。
_CONN_CACHE = {}


def close_cached_connections():
    """关闭并清空按路径复用的连接（测试临时目录清理 / 关闭钩子用）。"""
    for con in list(_CONN_CACHE.values()):
        try:
            con.close()
        except Exception:
            pass
    _CONN_CACHE.clear()


# M-31：连接随进程结束一起关（与 ocr_runtime.CLIENT.stop 同一口径），
# 否则 _CONN_CACHE 里的写连接只在解释器退出时被 GC 顺带处理。
atexit.register(close_cached_connections)


@contextmanager
def connect(data_dir, db=None):
    path = getattr(db, "path", None) or Path(data_dir) / "collector.db"
    key = str(path)
    con = _CONN_CACHE.get(key)
    if con is None:
        con = sqlite3.connect(key, timeout=30, check_same_thread=False)
        from .db import configure_conn
        configure_conn(con)
        con.row_factory = sqlite3.Row
        # DDL 单一来源：migrations.REVIEW_SCHEMA（与 db.SCHEMA 拼接的同一份）；每连接一次
        from .migrations import REVIEW_SCHEMA
        con.executescript(REVIEW_SCHEMA)
        con.commit()
        _CONN_CACHE[key] = con
    try:
        with con:
            yield con
    except Exception:
        raise


def save_candidates(data_dir, candidates):
    with LOCK, connect(data_dir) as con:
        con.execute("DELETE FROM candidates WHERE state='pending'")
        con.executemany("INSERT INTO candidates VALUES (?,?,?,?,'pending') ON CONFLICT(drop_id) DO UPDATE SET keep_id=excluded.keep_id, phash_distance=excluded.phash_distance, dhash_distance=excluded.dhash_distance WHERE candidates.state='pending'", candidates)


def _trash_where():
    return "state IN (" + ",".join("?" for _ in TRASH_STATES) + ")"


def list_items(data_dir, kind, limit=100, offset=0):
    with LOCK, connect(data_dir) as con:
        if kind == 'trash':
            sql = f"SELECT * FROM trash WHERE {_trash_where()} ORDER BY created DESC"
            params = list(TRASH_STATES)
            if limit is not None:
                # limit=None 仍是全量（旧的 purge 护栏依赖这个契约）；
                # 传数字时才走 LIMIT/OFFSET，SQLite 的 LIMIT -1 同样等价于不限。
                sql += " LIMIT ? OFFSET ?"
                params += [int(limit), max(0, int(offset))]
            return [dict(r) for r in con.execute(sql, params)]
        return [dict(r) for r in con.execute("SELECT * FROM candidates WHERE state='pending' ORDER BY drop_id LIMIT 100")]


def trash_totals(data_dir):
    """回收站的整体规模 `(张数, 占用字节)`，与分页无关。

    顶部「当前 N 张 · 占用约 X」必须统计全表：分页后如果按当前页算，翻两页数字就变了。
    占用取 images 行记录的 size_bytes（采集时落库的真实大小），行缺失的按 0 计。
    """
    with LOCK, connect(data_dir) as con:
        row = con.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(i.size_bytes), 0) AS bytes "
            f"FROM trash t LEFT JOIN images i ON i.id = t.image_id WHERE t.{_trash_where()}",
            list(TRASH_STATES),
        ).fetchone()
    return int(row["n"]), int(row["bytes"] or 0)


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
            # M-31：images 走 Database 方法，与主写者共用同一把 _lock；trash 行仍在本连接事务里。
            db.set_image_status(image_id, 'trashed')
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
            db.set_image_status(image_id, row['previous_status'])
            con.execute("UPDATE trash SET state='restored' WHERE image_id=?", (image_id,))
        except Exception:
            move_file(original, target)
            raise


def purge(db, library_dir, data_dir, image_id):
    """彻底删除单张回收站图片。

    语义与 maintain() 的 7 天过期路径逐字一致：仅处理 state='trashed' 的行——
    先置 'expiring' 并提交，再删 recycle-bin 原图，再删缩略图（沿用现有路径
    安全校验），最后置 'expired'。images 行与哈希保留、status 保持 'trashed'
    （防 Telegram 复采，既有设计）。state 为 'moving'/'restoring' 的行一律
    跳过并在结果里计数，不许强删。"""
    with LOCK, connect(data_dir, db) as con:
        row = con.execute('SELECT * FROM trash WHERE image_id=?', (int(image_id),)).fetchone()
        if not row or row['state'] not in ('trashed', 'moving', 'restoring'):
            raise ValueError('图片不在回收站中')
        if row['state'] != 'trashed':
            # 任务进行中（moving/restoring）：跳过并计数，绝不强删。
            log.info("回收站彻底删除跳过 #%s：state=%s（不许强删）", image_id, row['state'])
            return {'purged': 0, 'freed_bytes': 0, 'skipped': 1, 'reason': f"state={row['state']}"}
        original, target = paths(library_dir, data_dir, row['image_id'], row['file_path'])
        # 可删除判定与 maintain() 的可过期判定一致：回收文件在、原位不在；
        # 其余情况不猜（可能是中断的移动/恢复），交由 maintain() 收敛后重试。
        if not target.is_file() or original.exists():
            raise ValueError('文件状态已变化，请刷新列表后重试')
        freed = target.stat().st_size
        db.set_image_status(row['image_id'], 'trashed')
        # 意图先行：先置 expiring 并提交，再删文件；unlink 后中断由 maintain() 的
        # expiring 分支在下次维护时收敛为 expired（与 maintain() 相同）。
        con.execute("UPDATE trash SET state='expiring' WHERE image_id=?", (row['image_id'],))
        con.commit()
        target.unlink()
        thumb = Path(data_dir) / 'thumbs' / (row['file_path'] + '.webp')
        thumb_root = (Path(data_dir) / 'thumbs').resolve()
        if thumb.resolve().is_relative_to(thumb_root):
            thumb.unlink(missing_ok=True)
        state = 'expired'  # Keep the image row and hashes to prevent recollection.
        con.execute('UPDATE trash SET state=? WHERE image_id=?', (state, row['image_id']))
        con.commit()
    log.info("回收站彻底删除 #%s：数量 1，释放 %d 字节，跳过 0", image_id, freed)
    return {'purged': 1, 'freed_bytes': freed, 'skipped': 0, 'reason': ''}


def purge_all(db, library_dir, data_dir):
    """清空回收站：逐张走 purge()，仅 state='trashed' 被彻底删除。

    moving/restoring 及任何单张失败都跳过并在结果里计数报告，不许强删。"""
    with LOCK, connect(data_dir, db) as con:
        ids = [r['image_id'] for r in con.execute(
            "SELECT image_id FROM trash WHERE state IN ('trashed','moving','restoring') ORDER BY created DESC").fetchall()]
    purged = freed = skipped = 0
    errors = []
    for image_id in ids:
        try:
            result = purge(db, library_dir, data_dir, image_id)
        except Exception as exc:
            skipped += 1
            errors.append(f"#{image_id}: {exc}")
            log.warning("回收站清空跳过 #%s：%s", image_id, exc)
            continue
        purged += result['purged']
        freed += result['freed_bytes']
        skipped += result['skipped']
        if result['skipped']:
            errors.append(f"#{image_id}: 已跳过（{result['reason']}）")
    log.info("回收站清空完成：数量 %d，释放 %d 字节，跳过 %d", purged, freed, skipped)
    return {'purged': purged, 'freed_bytes': freed, 'skipped': skipped, 'errors': errors}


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
    """Reconcile interrupted moves, then expire originals after seven days.

    单张失败（NAS 只读、权限、文件消失）只推迟这一行，其余照常在本次窗口对账。"""
    now = time.time() if now is None else now
    deferred = 0
    with LOCK, connect(data_dir, db) as con:
        for row in con.execute("SELECT * FROM trash WHERE state IN ('moving','restoring','trashed','expiring')").fetchall():
            original, target = paths(library_dir,data_dir,row['image_id'],row['file_path'])
            if row['state'] == 'expiring' and not target.exists() and not original.is_file():
                # expiring 中断恢复：文件已删（unlink 后崩溃），直接收敛为 expired，
                # 保留 images 行与哈希防复采，不再永久卡在 trashed。
                con.execute("UPDATE trash SET state='expired' WHERE image_id=?",(row['image_id'],))
                con.commit()  # M-31：本轮结束即交还写锁，见循环末尾
                continue
            if original.is_file() and not target.exists():
                state, status = 'restored', row['previous_status']
            elif target.is_file() and not original.exists():
                state, status = 'trashed', 'trashed'
            else:
                continue  # Never guess if files are missing or duplicated.
            db.set_image_status(row['image_id'], status)
            if state == 'trashed' and now - row['created'] >= 7*86400:
                # 意图先行：先置 expiring 并提交，再删文件；unlink 后中断由上面的
                # expiring 分支在下次 maintain 收敛为 expired。
                con.execute("UPDATE trash SET state='expiring' WHERE image_id=?",(row['image_id'],))
                con.commit()
                try:
                    target.unlink()
                except OSError as exc:
                    # M-31：NAS 只读/权限使一次 unlink 抛错时只推迟这一行——
                    # 状态留在 expiring，下轮 maintain 由上面的 expiring 分支重试，
                    # 其余行继续对账（旧写法裸调用会中止整轮维护，见 M-13）。
                    deferred += 1
                    log.warning("回收站过期删除失败 #%s（保留 expiring，下轮重试）：%s",
                                row['image_id'], exc)
                    continue
                thumb = Path(data_dir) / 'thumbs' / (row['file_path'] + '.webp')
                thumb_root = (Path(data_dir) / 'thumbs').resolve()
                try:
                    if thumb.resolve().is_relative_to(thumb_root):
                        thumb.unlink(missing_ok=True)
                except OSError as exc:
                    # 缩略图删不掉不影响原图已过期：记数继续，不中断本轮。
                    deferred += 1
                    log.warning("过期缩略图删除失败 #%s：%s", row['image_id'], exc)
                state = 'expired'  # Keep the image row and hashes to prevent recollection.
            con.execute('UPDATE trash SET state=? WHERE image_id=?',(state,row['image_id']))
            # M-31：images 改走 Database 主连接，两条连接不能同时握写事务——
            # 每轮结束先提交交还写锁，否则下一行的 set_image_status 会等到
            # busy_timeout（30 s）后抛 database is locked，整轮维护反而更脆。
            con.commit()
    if deferred:
        log.warning("回收站维护：%d 张本轮未删成（状态保留 expiring，下轮重试）", deferred)
    return {'deferred': deferred}
