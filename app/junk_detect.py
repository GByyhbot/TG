from pathlib import Path
# -*- coding: utf-8 -*-
"""OCR 垃圾图检测：聊天截屏 / 文字广告自动识别。

判定规则（rapidocr 3.x 实测）：
  - 文字框数量 >= 8      → 聊天截屏（气泡 / 消息文本密集）
  - 文字面积占比 >= 0.08 → 文字广告（大字块占画面比例大）
任一命中即判为垃圾图。正常照片（角落水印）通常 0~2 个框、占比 < 0.02。
推理引擎：独立子进程中的 onnxruntime CPU。旧 512MiB→640MiB 额度下的历史实测：
OV 峰值 ~510MB 必触发 memcg OOM，ORT 峰值 362MB 且检出框数一致；当前容器额度以
docker-compose.yml 的 mem_limit 为准（1g），仍沿用 ORT。
超时终止进程，下次调用重新加载。
"""
import logging
import os
import time
import threading
import asyncio
from functools import wraps

_SCAN_WRITE_LOCK = threading.RLock()

def serialized_scan_write(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _SCAN_WRITE_LOCK:
            return fn(*args, **kwargs)
    return wrapped

from . import model_runtime
from .ocr_runtime import CLIENT as _OCR_CLIENT, EngineUnavailable
try:
    from PIL import Image
except ImportError:
    Image = None

OCR_TIMEOUT = 30

# 扫描 checkpoint 触发阈值：每 200 张或每 30 秒（取先），代替原「每 24 张」——
# checkpoint 全量重写 junk_scan.json，写放大 = 候选总数/触发张数，候选上万时
# 每 24 张就重写 MB 级 JSON 与扫描抢 IO。代价是崩溃恢复粒度变粗：最多重扫
# 一个间隔内的图片（OCR 可重复执行，候选经 mark_images_scanned 已防丢失）。
CHECKPOINT_MIN_IMAGES = 200
CHECKPOINT_MIN_SECONDS = 30.0


def _checkpoint_due(last_scanned, last_ts, scanned, now=None):
    """是否该写扫描 checkpoint：期间有新进度，且张数或时间阈值满足其一。"""
    if scanned <= last_scanned:
        return False
    if now is None:
        now = time.time()
    return (scanned - last_scanned >= CHECKPOINT_MIN_IMAGES
            or now - last_ts >= CHECKPOINT_MIN_SECONDS)

# 运行时依赖（由 main.py 启动时注入）
_RUNTIME = {"db": None, "library_dir": None, "data_dir": None}


def set_runtime(db=None, library_dir=None, data_dir=None):
    _RUNTIME["db"] = db
    _RUNTIME["library_dir"] = library_dir
    _RUNTIME["data_dir"] = data_dir

# 扫描进度（进程内共享，供管理页轮询）
SCAN_STATE = {
    "running": False,
    "cursor_id": 0,
    "scanned": 0,
    "total": 0,
    "found": 0,
    "started": "",
    "finished": "",
    "error": "",
    "cancelled": False,
}

DEFAULT_MIN_BOXES = 8
DEFAULT_MIN_RATIO = 0.08

# --- 界面截图 / 文字广告补召回（OCR 文字信号 + 像素扁平信号的保守组合）---
# 仅当 OCR 仍识别到一定文字、且画面呈 UI 扁平时才判垃圾，纯视觉不单独判定，避免误杀无文字照片
DEFAULT_UI_MIN_BOXES = 3        # 补召回至少需要的文字框数
DEFAULT_UI_MIN_RATIO = 0.025    # 补召回至少需要的文字面积占比
DEFAULT_FLAT_TOP_SHARE = 0.34   # 最高频量化色占比 ≥ 此值 => 大片纯色 UI 背景
DEFAULT_FLAT_MAX_UNIQUE = 0.22  # 或量化色种类占比 ≤ 此值 => 色彩单一
FLAT_GRID = 32                  # 扁平度分析缩略图边长
FLAT_LEVELS = 8                 # 每通道量化级数（8 => 512 种量化色）

REASON_LABELS = {
    'dense_text': '密集文字（疑似聊天截屏）',
    'large_text_area': '大字面积（疑似文字广告）',
    'flat_ui_text': '界面扁平+文字（疑似截图/广告）',
}


def _load_engine():
    return _OCR_CLIENT


def _notify_sync(notifier, text):
    """工作线程内安全发通知：本模块跑在 to_thread 里，notifier.send/notify 是
    协程，直接调用只会得到未 await 的 coroutine 并静默失败；借 notifier.client
    的主事件循环投递，失败不影响扫描主流程。"""
    loop = getattr(getattr(notifier, "client", None), "loop", None)
    if loop is None or loop.is_closed():
        return
    try:
        asyncio.run_coroutine_threadsafe(notifier.send(text), loop).result(timeout=15)
    except Exception:
        pass


def engine_ready():
    try:
        with model_runtime.LOCK:
            model_runtime.select('ocr')
            return bool(_OCR_CLIENT.request(timeout=OCR_TIMEOUT))
    except EngineUnavailable:
        return False


def detect_text(path, strict=False):
    """Detect in a killable worker; timeout leaves this image unscanned."""
    try:
        with model_runtime.LOCK:
            model_runtime.select('ocr')
            engine = _load_engine()
            if engine is None:
                raise EngineUnavailable('OCR 引擎不可用')
            count, ratio, texts = engine.request(path, timeout=OCR_TIMEOUT)
            return count, ratio, texts
    except Exception:
        if strict:
            raise
        return 0, 0.0, []


def visual_flatness(path, grid=FLAT_GRID, levels=FLAT_LEVELS):
    """纯像素的 UI 扁平度信号，返回 (top_share, unique_ratio)。

    截图 / 广告 / 表情包常有大片纯色 UI 背景：最高频量化色占比高、量化色种类少；
    真人照片色彩连续：最高频色占比低、量化色种类多。
    无法解码时返回中性值 (0.0, 1.0)，即不偏向垃圾判定。
    """
    try:
        with Image.open(path) as im:
            # draft：JPEG 在解码阶段降采样（信号只需 grid x grid 像素），
            # 避免全分辨率解码+转换；PNG/WebP 无 draft 支持时静默回退。
            im.draft('RGB', (grid * 8, grid * 8))
            if im.mode == 'P':
                im = im.convert('RGB')  # 调色板图先展开，避免按索引插值出错误颜色
            im.thumbnail((grid, grid), Image.Resampling.BILINEAR)
            im = im.convert('RGB')
            data = im.tobytes()
        step = max(1, 256 // max(2, int(levels)))
        cap = int(levels) ** 3
        counts = {}
        total = 0
        for i in range(0, len(data) - 2, 3):
            key = (data[i] // step, data[i + 1] // step, data[i + 2] // step)
            counts[key] = counts.get(key, 0) + 1
            total += 1
        if not total:
            return 0.0, 1.0
        top_share = max(counts.values()) / float(total)
        unique_ratio = len(counts) / float(cap)
        return round(top_share, 4), round(unique_ratio, 4)
    except Exception:
        return 0.0, 1.0


def junk_decision(n_boxes, text_ratio, top_share, unique_ratio,
                  min_boxes=DEFAULT_MIN_BOXES, min_ratio=DEFAULT_MIN_RATIO,
                  ui_min_boxes=DEFAULT_UI_MIN_BOXES, ui_min_ratio=DEFAULT_UI_MIN_RATIO,
                  flat_top_share=DEFAULT_FLAT_TOP_SHARE,
                  flat_max_unique=DEFAULT_FLAT_MAX_UNIQUE):
    """纯函数：依据 OCR 文字信号与像素扁平信号判定是否垃圾，返回 (is_junk, reason)。

    - dense_text：文字框数达标（典型聊天截屏）；
    - large_text_area：文字面积占比达标（典型大字广告）；
    - flat_ui_text：OCR 仍有一定文字、且画面扁平（补召回框数/占比略低的截图与广告）。
    视觉扁平信号必须与 OCR 文字信号同时出现，不单独判定，避免误杀无文字照片。
    """
    n = int(n_boxes or 0)
    ratio = float(text_ratio or 0.0)
    if n >= int(min_boxes):
        return True, 'dense_text'
    if ratio >= float(min_ratio):
        return True, 'large_text_area'
    is_flat = (float(top_share) >= float(flat_top_share)
               or float(unique_ratio) <= float(flat_max_unique))
    if n >= int(ui_min_boxes) and ratio >= float(ui_min_ratio) and is_flat:
        return True, 'flat_ui_text'
    return False, ''


def is_junk(path, min_boxes=DEFAULT_MIN_BOXES, min_ratio=DEFAULT_MIN_RATIO):
    """判定单张图片是否垃圾图。返回 (是否垃圾, 框数, 面积占比, 命中原因)。"""
    n, ratio, _ = detect_text(path)
    top_share, unique_ratio = visual_flatness(path)
    junk, reason = junk_decision(n, ratio, top_share, unique_ratio,
                                 min_boxes=min_boxes, min_ratio=min_ratio)
    return junk, n, ratio, reason


# =========================================================
# 全库扫描（后台任务，断点续传）
# =========================================================

def _scan_file_path(data_dir):
    return os.path.join(data_dir, "junk_scan.json")


def load_scan(data_dir):
    """读取历史扫描结果。返回 dict {items: [...], scanned_at: str, total: int}。"""
    import json
    path = _scan_file_path(data_dir)
    if not os.path.exists(path):
        return {"items": [], "scanned_at": "", "total": 0, "scanned": 0}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("items", [])
        return data
    except Exception:
        return {"items": [], "scanned_at": "", "total": 0, "scanned": 0}


@serialized_scan_write
def save_scan(data_dir, data):
    """写回扫描结果（原子写：先写 tmp 再替换）。"""
    import json
    path = _scan_file_path(data_dir)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def reset_scan_state():
    SCAN_STATE.update({
        "running": False,
        "cursor_id": 0,
        "scanned": 0,
        "total": 0,
        "found": 0,
        "started": "",
        "finished": "",
        "error": "",
        "cancelled": False,
    })


def progress_state(state, data):
    """Expose one run's counters; never mix legacy lifetime totals with the library."""
    if state.get('started'):
        return dict(state)
    if data.get('progress_version') == 2:
        return dict(running=False, scanned=int(data.get('scanned') or 0),
                    total=int(data.get('total') or 0), found=int(data.get('found') or 0),
                    started=data.get('scanned_at') or '', finished=data.get('finished') or '',
                    cancelled=bool(data.get('cancelled')), error=data.get('error') or ('任务中断，请重新扫描' if not data.get('finished') else ''))
    return dict(running=False, scanned=0, total=0, found=0, started='', finished='',
                error='', cancelled=False)


def scan_all_images(db, library_dir, data_dir, min_boxes=DEFAULT_MIN_BOXES,
                    min_ratio=DEFAULT_MIN_RATIO, log=None, notifier=None,
                    poll_interval=1.0, full=False):
    """增量 OCR 扫描（同步阻塞，放入线程池执行）。

    只扫描尚未标记（junk_scanned=0）的新图，分页遍历；命中垃圾追加到
    junk_scan.json（status=pending），非垃圾仅标记已扫描。已扫描 / 已确认
    （kept / deleted）的图不再重复扫描。
    返回 (scanned, found)。
    """
    db = db or _RUNTIME.get("db")
    library_dir = library_dir or _RUNTIME.get("library_dir")
    data_dir = data_dir or _RUNTIME.get("data_dir")
    if db is None or library_dir is None or data_dir is None:
        if log:
            log.error("垃圾图扫描依赖未注入（db/library_dir/data_dir）")
        return 0, 0
    if SCAN_STATE["running"]:
        return 0, 0
    SCAN_STATE["running"] = True
    SCAN_STATE["cancelled"] = False
    SCAN_STATE["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
    SCAN_STATE["error"] = ""
    SCAN_STATE["found"] = 0
    scanned = 0
    found = 0
    marked_batch = []
    try:
        # 已有结果（历史疑似项）
        data = load_scan(data_dir)
        existing = {it["id"]: it for it in data.get("items", [])}
        # 主库决策表：建表并一次性迁移历史 JSON 决策（幂等）
        db.ensure_junk_review()
        db.import_junk_review(data.get("items", []))
        total = db.count_active_images() if full else db.unscanned_count()
        cursor_id = 0
        scanned = found = 0
        ocr_fail_streak = 0
        SCAN_STATE.update(total=total, scanned=0, found=0, cursor_id=0, finished="")
        data.update(progress_version=2, mode="full" if full else "incremental")
        @serialized_scan_write
        def checkpoint():
            # Merge decisions committed since this scan loaded its snapshot.
            latest = {it["id"]: it for it in load_scan(data_dir).get("items", [])}
            merged = {it["id"]: it for it in data.get("items", [])}
            for rid, item in latest.items():
                if rid not in merged or item.get("status") in ("kept", "deleted"):
                    merged[rid] = item
            data["items"] = list(merged.values())
            data.update(total=total, scanned=scanned, found=found, cursor_id=cursor_id,
                        scanned_at=SCAN_STATE["started"], finished=SCAN_STATE["finished"],
                        cancelled=SCAN_STATE["cancelled"], error=SCAN_STATE["error"])
            if not save_scan(data_dir, data):
                raise OSError("无法保存 OCR 扫描结果，请检查磁盘空间和目录权限")
            # Save candidates first; a crash may repeat OCR but must never lose a candidate.
            if marked_batch:
                db.mark_images_scanned(marked_batch)
                marked_batch.clear()
        ckpt_scanned, ckpt_ts = scanned, time.time()
        checkpoint()
        page_size = 96
        while True:
            if SCAN_STATE["cancelled"]:
                break
            rows = [dict(r) for r in (db.image_records_after(cursor_id, limit=page_size) if full else db.image_records_unscanned(cursor_id, limit=page_size))]
            if not rows:
                break
            for row in rows:
                if SCAN_STATE["cancelled"]:
                    break
                cursor_id = row["id"]
                SCAN_STATE["cursor_id"] = cursor_id
                if row.get("status") != "active":
                    continue
                scanned += 1
                total = max(total, scanned)
                SCAN_STATE["total"] = total
                SCAN_STATE["scanned"] = scanned
                rel = row.get("file_path") or ""
                if rel:
                    path = rel if os.path.isabs(rel) else os.path.join(str(library_dir), rel)
                    if os.path.exists(path):
                        try:
                            n, ratio, texts = detect_text(path, strict=True)
                        except EngineUnavailable:
                            raise  # 引擎整体故障：中止整轮，交由外层记录 error，不标记
                        except Exception as ocr_exc:
                            # 单张超时/坏图：标记已扫描避免反复卡死同一张，继续后续图片
                            marked_batch.append(row["id"])
                            ocr_fail_streak += 1
                            if log:
                                log.warning("垃圾图 OCR 失败，跳过 id=%s：%s", row["id"], ocr_exc)
                            if ocr_fail_streak >= 5:
                                raise RuntimeError("OCR 连续失败 5 次，判定引擎异常并中止：%s" % ocr_exc)
                            continue
                        ocr_fail_streak = 0
                        marked_batch.append(row["id"])
                        top_share, unique_ratio = visual_flatness(path)
                        is_junk_item, reason = junk_decision(
                            n, ratio, top_share, unique_ratio,
                            min_boxes=min_boxes, min_ratio=min_ratio,
                        )
                        if is_junk_item:
                            found += 1
                            SCAN_STATE["found"] = found
                            it = existing.get(row["id"])
                            if it is None:
                                it = {"id": row["id"], "file_path": rel, "status": "pending",
                                      "scanned_at": SCAN_STATE["started"]}
                                existing[row["id"]] = it
                                data["items"].append(it)
                            # 不覆盖已删除/已保留的决策，只更新识别数据
                            if it.get("status") not in ("deleted", "kept"):
                                it["boxes"] = n
                                it["ratio"] = round(ratio, 4)
                                it["reason"] = reason
                                it["texts"] = texts[:12]
                                it["scanned_at"] = SCAN_STATE["started"]
                            # 同步写入主库决策表（权威存储，JSON 仅作兼容）
                            db.upsert_junk_review(
                                row["id"], rel, n, round(ratio, 4), texts[:12],
                                SCAN_STATE["started"], reason,
                            )
                if _checkpoint_due(ckpt_scanned, ckpt_ts, scanned):
                    checkpoint()
                    ckpt_scanned, ckpt_ts = scanned, time.time()
                if scanned % 40 == 0 and log:
                    log.info("垃圾图扫描进度：%d/%d，发现 %d", scanned, total, found)
        SCAN_STATE["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
        checkpoint()
        if SCAN_STATE["cancelled"]:
            if log:
                log.info("垃圾图扫描已停止：扫描 %d 张，发现 %d 张", scanned, found)
            return scanned, found
        if log:
            log.info("垃圾图扫描完成：扫描 %d 张，发现 %d 张", scanned, found)
        if notifier is not None:
            _notify_sync(notifier, f"垃圾图扫描完成：扫描 {scanned} 张，发现疑似 {found} 张（聊天截屏/文字广告），可在管理台「垃圾图检测」页确认删除。")
        return scanned, found
    except Exception as exc:
        SCAN_STATE["error"] = str(exc)
        if log:
            log.exception("垃圾图扫描失败")
        return scanned, found
    finally:
        SCAN_STATE["running"] = False
        if SCAN_STATE["error"]:
            SCAN_STATE["finished"] = ""
            if 'data' in locals():
                try:
                    checkpoint()
                except Exception:
                    if log:
                        log.exception("保存扫描失败状态失败")


@serialized_scan_write
def complete_batch(data_dir):
    """归档当前批次：把所有待确认(pending)标记为保留(kept)，本轮结束。

    返回归档数。已删除的保持 deleted；归档后 pending 清空，之后新入库的
    图片将自动开始新一轮扫描累计。
    """
    data = load_scan(data_dir)
    n = 0
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    # 主库决策表同步归档（权威存储）；经由 db 方法统一持进程内锁
    _jdb = _RUNTIME.get("db")
    if _jdb is not None:
        _jdb.keep_all_junk_pending(now)
    for it in data.get("items", []):
        if it.get("status") == "pending":
            it["status"] = "kept"
            it["kept_at"] = now
            n += 1
    if n and not save_scan(data_dir, data):
        raise OSError("无法保存人工确认结果，请重试")
    return n


def scan_counts(data_dir):
    """统计当前扫描批次各状态数量：{pending, kept, deleted}（主库权威，JSON 回退）。"""
    db = _RUNTIME.get("db")
    if db is not None:
        try:
            return db.junk_review_counts()
        except Exception:
            pass
    from collections import Counter
    data = load_scan(data_dir)
    c = Counter(it.get("status") for it in data.get("items", []))
    return {
        "pending": c.get("pending", 0),
        "kept": c.get("kept", 0),
        "deleted": c.get("deleted", 0),
    }


@serialized_scan_write
def delete_junk_items(db, library_dir, data_dir, ids, log=None, notifier=None):
    """批量删除垃圾图：删 DB 记录 + 删文件 + 记日志 + 更新扫描结果状态。

    返回 (成功数, 失败列表)。
    """
    if not ids:
        return 0, []
    db = db or _RUNTIME.get("db")
    library_dir = library_dir or _RUNTIME.get("library_dir")
    data_dir = data_dir or _RUNTIME.get("data_dir")
    if db is None or library_dir is None or data_dir is None:
        if log:
            log.error("垃圾图删除依赖未注入（db/library_dir/data_dir）")
        return 0, []
    data = load_scan(data_dir)
    existing = {it["id"]: it for it in data.get("items", [])}
    ok = 0
    failed = []
    deleted_log = os.path.join(data_dir, "junk_deleted.log")
    with open(deleted_log, "a", encoding="utf-8") as lf:
        for rid in ids:
            try:
                row = db.get_image_full(rid)
                rel = (row or {}).get("file_path") or ""
                if not rel:
                    # 尝试从扫描结果取
                    it = existing.get(int(rid))
                    if it:
                        rel = it.get("file_path") or ""
                if not row:
                    raise ValueError("图片记录不存在")
                root = Path(library_dir).resolve()
                path = (root / rel).resolve()
                if not path.is_relative_to(root) or path == root:
                    raise ValueError("图片路径超出图库目录")
                # A failed filesystem deletion must not report success or erase the row.
                from .similar_review import recycle
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                prev_status, prev_at = db.get_junk_decision(rid)
                # M-30：决策先行——先把 junk_review 置 deleted，再移文件。反过来的话，
                # recycle 成功而状态写失败（锁超时/进程被杀）会留下「文件在回收站、
                # 决策仍 pending」：管理页继续列为待确认，再点删除又被 recycle 的
                # status!='active' 挡成「图片已变更」，只能人工清库。
                db.set_junk_review_status(rid, "deleted", stamp)
                try:
                    recycle(db, library_dir, data_dir, int(rid))
                except Exception:
                    # 文件没动成，决策按原值退回（时间列一并还原），管理页可重新操作。
                    if prev_status and prev_status != "deleted":
                        db.set_junk_review_status(rid, prev_status, prev_at)
                    raise
                try:
                    (Path(data_dir) / "thumbs" / (rel + ".webp")).unlink(missing_ok=True)
                except OSError:
                    if log:
                        log.warning("缩略图清理失败 id=%s", rid)
                # 更新扫描结果状态
                it = existing.get(int(rid))
                if it is not None:
                    it["status"] = "deleted"
                    it["deleted_at"] = stamp
                lf.write("%s\t%s\t%s\n" % (stamp, rid, rel))
                ok += 1
            except Exception as exc:
                failed.append((rid, str(exc)))
                if log:
                    log.warning("删除垃圾图失败 id=%s：%s", rid, exc)
    save_scan(data_dir, data)
    try:
        db.checkpoint()
    except Exception:
        pass
    if log:
        log.info("删除垃圾图完成：成功 %d，失败 %d", ok, len(failed))
    if notifier is not None and ok:
        _notify_sync(notifier, f"已将 {ok} 张垃圾图移入回收站，7 天内可恢复。")
    return ok, failed


LOG_LIMIT = 30  # 删除日志在页面上最多显示的行数（首屏与 /admin/junk/list 共用，别再各写一份）


def junk_log_view(data_dir, limit=LOG_LIMIT):
    """返回 `(最近 limit 行·倒序, 日志总行数)`。

    总行数用来判断是否被截断：只给截断后的列表，页面就说不清「还有多少条没显示」。
    """
    path = os.path.join(data_dir, "junk_deleted.log")
    if not os.path.exists(path):
        return [], 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except Exception:
        return [], 0
    return lines[-limit:][::-1], len(lines)


def junk_log_lines(data_dir, limit=LOG_LIMIT):
    """读取最近删除日志（倒序）。"""
    return junk_log_view(data_dir, limit)[0]


def junk_deleted_count(data_dir):
    """已删除计数（主库权威；日志仅作审计兜底）。"""
    db = _RUNTIME.get("db")
    if db is not None:
        try:
            return db.junk_review_deleted_count()
        except Exception:
            pass
    path = os.path.join(data_dir, "junk_deleted.log")
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            return sum(1 for ln in f if ln.strip())
    except Exception:
        return 0
