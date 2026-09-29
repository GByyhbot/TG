"""Small runtime measurements and human-readable formatting."""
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


def memory_limit_bytes():
    for path in (Path("/sys/fs/cgroup/memory.max"),
                 Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")):
        try:
            value = int(path.read_text(encoding="ascii").strip())
            return None if value <= 0 or value >= 1 << 60 else value
        except (OSError, ValueError):
            pass
    return None
