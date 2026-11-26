# -*- coding: utf-8 -*-
"""缩略图生成与访问模块。

- 缩略图目录：<TG_DATA_DIR>/thumbs，相对路径与原图在 <LIBRARY_DIR> 下的路径一致，
  文件名统一为 <原文件名>.webp（保留原扩展名后缀避免 webp 原图冲突）。
- 懒生成 + 内存外缓存：访问 /thumbs/{category}/{name}.jpg.webp 时若不存在则现场生成，
  生成走 M-18 的专用有界通道（独立线程池 + 槽位信号量），满了直接判忙而不是排队。
- 批量预热：管理台可触发后台任务扫描全部图库生成缩略图（支持多线程 workers）。
"""

import logging
import os
import threading
import tempfile
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .common import is_image_name  # M-28：可索引/可缩略/可对外提供共用同一份扩展名口径

log = logging.getLogger("thumbs")

# 缩略图长边像素（画廊卡片约 250px 显示，2x 屏取 480 更清晰）
THUMB_MAX_EDGE = 480
THUMB_QUALITY = 78

# 按目标路径细粒度锁：不同路径可并行生成，同路径串行避免重复劳动
_gen_locks = weakref.WeakValueDictionary()
_gen_locks_guard = threading.Lock()


def _gen_lock_for(dst_path):
    with _gen_locks_guard:
        return _gen_locks.setdefault(str(dst_path), threading.Lock())


def ensure_thumbnail(
    src_path,
    dst_path,
    max_edge=THUMB_MAX_EDGE,
    quality=THUMB_QUALITY,
    force=False,
):
    """若 dst 不存在则用 Pillow 生成缩略图，返回 dst_path；失败返回 None。
    force=True 时不管是否存在都重新生成（用于修复损坏文件）。"""
    if isinstance(dst_path, (str, Path)):
        if not force and os.path.exists(dst_path):
            return str(dst_path)
    try:
        from PIL import Image

        with _gen_lock_for(dst_path):
            if not force and os.path.exists(dst_path):
                return str(dst_path)
            os.makedirs(os.path.dirname(str(dst_path)), exist_ok=True)
            with Image.open(src_path) as img:
                # draft：JPEG 在解码阶段降采样到约 2×目标长边，避免为 480px 缩略图
                # 付全分辨率解码（PNG/WebP/GIF 无 draft 支持时静默回退全解码）。
                # mode 传 None 不动像素模式：RGBA/调色板图行为与全解码路径一致，
                # 颜色转换仍由下方统一逻辑处理。
                img.draft(None, (max_edge * 2, max_edge * 2))
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGB")
                fd, temp = tempfile.mkstemp(prefix=".thumb-", suffix=".webp", dir=os.path.dirname(str(dst_path)))
                os.close(fd)
                try:
                    img.save(temp, "WEBP", quality=quality, method=4)
                    os.replace(temp, dst_path)
                finally:
                    if os.path.exists(temp):
                        os.unlink(temp)
        return str(dst_path)
    except Exception as exc:  # noqa: BLE001
        log.warning("生成缩略图失败 %s -> %s: %s", src_path, dst_path, exc)
        return None


# =====================================================
# M-18：懒生成通道的并发上限
#
# 画廊首屏一次就是几十张缩略图，此前每张都 asyncio.to_thread(ensure_thumbnail)
# ——那只把活儿挪进事件循环的默认执行器（上限 min(32, cpu+4)），与下载、AI、
# 维护任务共用同一批线程；Pillow 解码是 CPU 密集且阻塞的，N100 四核上会把
# 采集与接口延迟一起拖垮。这里给懒生成一条独立、真正有上限的线程通道，
# 排队超过容量直接判忙（调用方回 503 + Retry-After），而不是无限堆积占内存。
# =====================================================

LAZY_THUMB_WORKERS = max(1, int(os.getenv("THUMB_WORKERS", "2") or 2))
LAZY_THUMB_QUEUE = 8
LAZY_THUMB_TIMEOUT = 20.0

_lazy_pool = None
# 可重入：request_lazy_thumbnail 持锁期间要调 configure_lazy_lane（同锁）做惰性建池。
_lazy_pool_guard = threading.RLock()
_lazy_workers = 0
_lazy_queue = LAZY_THUMB_QUEUE
_lazy_slots = None
_lazy_in_flight = 0


def configure_lazy_lane(max_workers=None, queue=None):
    """按配置（重）建懒生成通道；规模变化时换池，旧池后台排空。"""
    global _lazy_pool, _lazy_workers, _lazy_queue, _lazy_slots
    workers = max(1, int(max_workers or LAZY_THUMB_WORKERS))
    pending = LAZY_THUMB_QUEUE if queue is None else max(0, int(queue))
    with _lazy_pool_guard:
        if _lazy_pool is not None and _lazy_workers == workers and _lazy_queue == pending:
            return _lazy_pool
        previous = _lazy_pool
        _lazy_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="lazy-thumb")
        _lazy_workers = workers
        _lazy_queue = pending
        # 槽位挡的是「已接受但还没跑完」的请求数：workers + queue。
        # 再多就快速失败，不让请求方挂着等一个不知何时开始的解码。
        _lazy_slots = threading.Semaphore(workers + pending)
        if previous is not None:
            previous.shutdown(wait=False)
        return _lazy_pool


def ensure_lazy_lane():
    """首次访问时按默认规模建通道；已存在则原样返回（绝不打乱已推入的规模）。"""
    with _lazy_pool_guard:
        if _lazy_pool is None:
            return configure_lazy_lane()
        return _lazy_pool


def lazy_lane_stats():
    """当前通道规模与在途请求数（管理台/排查用）。"""
    with _lazy_pool_guard:
        return {
            'workers': _lazy_workers,
            'queue': _lazy_queue,
            'in_flight': _lazy_in_flight,
        }


def request_lazy_thumbnail(src, dst, max_edge=THUMB_MAX_EDGE, quality=THUMB_QUALITY):
    """把一张缩略图的生成投进懒生成通道；通道满或提交失败返回 None。

    返回 (future, lane)：调用方 await asyncio.wrap_future(future) 后必须在
    finally 里 lane.release()，槽位才真正还回通道。超时不解绑线程（Pillow
    停在 CPU 里无法中断），但请求方可以立刻回 503，不再占着连接。
    """
    global _lazy_in_flight
    with _lazy_pool_guard:
        pool = ensure_lazy_lane()
        slots = _lazy_slots
        if slots is None or not slots.acquire(blocking=False):
            return None
        _lazy_in_flight += 1
        pair = _SlotPair(slots)
    try:
        return pool.submit(ensure_thumbnail, src, dst, max_edge, quality), pair
    except Exception:  # noqa: BLE001 - 池正在关闭等极端情况，交还槽位
        pair.release()
        return None


class _SlotPair:
    """future 完成时自动交还槽位与计数，调用方 finally 里 release() 一次即够。"""

    __slots__ = ('_slots', '_released')

    def __init__(self, slots):
        self._slots = slots
        self._released = False

    def release(self):
        if self._released:
            return
        self._released = True
        self._slots.release()
        with _lazy_pool_guard:
            global _lazy_in_flight
            _lazy_in_flight = max(0, _lazy_in_flight - 1)


def thumbnail_dst(thumb_root, rel_path):
    """由原图相对路径（category/xxx.jpg）计算缩略图绝对路径（category/xxx.jpg.webp）。"""
    return os.path.join(str(thumb_root), rel_path + ".webp")


def original_from_thumb(thumb_root, library_root, thumb_rel):
    """由缩略图相对路径反推原图绝对路径（去掉末尾 .webp）。返回 None 表示非法路径。"""
    thumb_rel = str(thumb_rel).replace("\\", "/")
    # 安全校验：不允许 .. 和绝对路径
    if thumb_rel.startswith("/") or ".." in thumb_rel.split("/"):
        return None
    if not thumb_rel.endswith(".webp"):
        return None
    rel = thumb_rel[: -len(".webp")]
    src = os.path.join(str(library_root), rel)
    # 归一化后必须在 library_root 内
    src_abs = os.path.abspath(src)
    lib_abs = os.path.abspath(str(library_root))
    if not src_abs.startswith(lib_abs + os.sep) and src_abs != lib_abs:
        return None
    return src_abs


def _thumb_ok(path):
    """校验缩略图文件有效（非空且可被 Pillow 打开）。"""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return False
        from PIL import Image
        with Image.open(path) as img:
            img.verify()
        return True
    except Exception:
        return False


def _scan_worker(lib, thumbs, rel, max_edge, repair):
    """单文件缩略图任务：返回 (rel, ok)。"""
    dst = thumbs / (rel + ".webp")
    if repair:
        if _thumb_ok(str(dst)):
            return rel, True
        return rel, bool(ensure_thumbnail(str(lib / rel), str(dst), max_edge=max_edge, force=True))
    if os.path.exists(dst):
        return rel, True
    return rel, bool(ensure_thumbnail(str(lib / rel), str(dst), max_edge=max_edge))


def scan_for_thumbnails(library_root, thumb_root, max_edge=THUMB_MAX_EDGE, progress_cb=None, repair=False, known=None, workers=1):
    """扫描图库目录，为所有图片生成缩略图。
    repair=True 时同时校验已有缩略图，损坏的重新生成。
    workers>1 时用线程池并行生成（默认 1 保持与旧行为一致）。
    返回 (done, failed, total)。"""
    lib = Path(library_root)
    thumbs = Path(thumb_root)
    files = [
        f for f in lib.rglob("*")
        if f.is_file() and is_image_name(f)
    ]
    if known is not None:
        files = [f for f in files if f.relative_to(lib).as_posix() in known]
    total = len(files)
    if total == 0:
        if progress_cb:
            progress_cb(0, 0, 0, 0)
        return 0, 0, 0

    state = {"done": 0, "failed": 0, "n": 0}
    guard = threading.Lock()

    def on_result(result):
        rel, ok = result
        with guard:
            if ok:
                state["done"] += 1
            else:
                state["failed"] += 1
            state["n"] += 1
            if progress_cb and state["n"] % 50 == 0:
                progress_cb(state["n"], total, state["done"], state["failed"])

    rels = [f.relative_to(lib).as_posix() for f in files]
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            # Python 3.12 map eagerly submits its input; bound queued futures.
            for offset in range(0, len(rels), workers * 2):
                for r in ex.map(lambda rel: _scan_worker(lib, thumbs, rel, max_edge, repair),
                                rels[offset:offset + workers * 2]):
                    on_result(r)
    else:
        for rel in rels:
            on_result(_scan_worker(lib, thumbs, rel, max_edge, repair))

    if progress_cb:
        progress_cb(total, total, state["done"], state["failed"])
    return state["done"], state["failed"], total
