"""Small runtime measurements and human-readable formatting.

T-04（批次 7）：`wait_for_background_resources` 也从 `app/main.py` 搬了进来。它在 import 期
没有任何副作用（不读配置、不建目录），所以测试可以直接 import 被测函数，不必再
AST 抽节点 exec；main 侧只保留把任务表/在途集合/落盘函数绑定进来的那层调用。
"""
import asyncio
from pathlib import Path


def background_block_reason(ingesting, used=None, limit=None):
    if ingesting:
        return '采集正在处理图片，后台任务稍后继续'
    if used is not None and limit and used >= limit * .85:
        return '容器内存达到上限的 85%，等待内存回落'
    return ''


def format_size(size_bytes):
    size = float(size_bytes or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} PB"


def format_duration(seconds):
    seconds = max(0, int(seconds or 0))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, _ = divmod(seconds, 60)
    parts = []
    if days:
        parts.append(f"{days} 天")
    if hours or days:
        parts.append(f"{hours} 小时")
    parts.append(f"{minutes} 分钟")
    return " ".join(parts)


def current_memory_bytes():
    for path in (Path("/sys/fs/cgroup/memory.current"),
                 Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        try:
            return int(path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            pass
    return None


def working_memory_bytes():
    """Exclude reclaimable inactive file cache, as Docker stats does on Linux."""
    used = current_memory_bytes()
    if used is None:
        return None
    for path, key in ((Path('/sys/fs/cgroup/memory.stat'), 'inactive_file'),
                      (Path('/sys/fs/cgroup/memory/memory.stat'), 'total_inactive_file')):
        try:
            stats = dict(line.split() for line in path.read_text().splitlines())
            return max(0, used - int(stats.get(key, 0)))
        except (OSError, ValueError):
            pass
    return used


def anon_memory_bytes():
    """Anonymous memory excludes reclaimable file cache; unavailable stays unknown."""
    for path in (Path('/sys/fs/cgroup/memory.stat'),
                 Path('/sys/fs/cgroup/memory/memory.stat')):
        try:
            stats = dict(line.split() for line in path.read_text().splitlines())
            return int(stats['anon'])
        except (OSError, ValueError, KeyError):
            pass
    return None


def memory_limit_bytes():
    for path in (Path("/sys/fs/cgroup/memory.max"),
                 Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        try:
            value = int(path.read_text(encoding="ascii").strip())
            return None if value <= 0 or value >= 1 << 60 else value
        except (OSError, ValueError):
            pass
    return None


async def wait_for_background_resources(label=None, *, jobs, inflight, persist,
                                        cancelled=lambda: False, sleep_seconds=5):
    """重任务开跑前等资源：内存吃紧或正在采集就等，并把排队原因写回任务表。

    `jobs` / `inflight` / `persist` 由调用方注入（main 的任务表、在途消息集合、落盘函数），
    本模块因此不认识 main.py。`release_all` 用延迟 import：它属于 model_runtime，
    模块级 import 会让「测资源闸门」连带把推理运行时拉起来。
    """
    from .model_runtime import release_all
    while True:
        if cancelled():
            return
        reason = background_block_reason(bool(inflight), working_memory_bytes(), memory_limit_bytes())
        if not reason:
            if label in jobs and jobs[label].get('state') == 'queued':
                jobs[label].update(state='running', detail='正在执行')
                persist()
            return
        if label in jobs:
            previous = jobs[label]
            if previous.get('detail') != reason:
                previous.update(state='queued', detail=reason)
                persist()
        await asyncio.to_thread(release_all)
        await asyncio.sleep(sleep_seconds)
