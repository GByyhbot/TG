# -*- coding: utf-8 -*-
"""Redis 惰性连接（用于每日下载配额计数 / 速率保护面板）。

- 连接失败不抛异常，返回 None，调用方自动降级为内存计数。
- 环境变量 REDIS_URL 配置连接串；未配置时连接无密码的本地 Redis 服务。
"""
import os
import threading
import time
from datetime import datetime

_REDIS_URL = os.getenv(
    "REDIS_URL",
    "redis://redis:6379/0",
)

_client = None
_last_failed = 0.0
_lock = threading.Lock()
_FAIL_COOLDOWN = 30.0


def _handle_failure():
    """连接或命令失败：丢弃客户端并进入冷却，避免每次调用都阻塞到超时。"""
    global _client, _last_failed
    with _lock:
        _client = None
        _last_failed = time.monotonic()


def get_redis():
    global _client, _last_failed
    if _client is not None:
        return _client
    with _lock:
        if _client is not None:
            return _client
        if _last_failed and (time.monotonic() - _last_failed) < _FAIL_COOLDOWN:
            return None
        try:
            import redis as _redis
            client = _redis.Redis.from_url(
                _REDIS_URL,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
            )
            client.ping()
            _client = client
            _last_failed = 0.0
        except Exception:
            _client = None
            _last_failed = time.monotonic()
        return _client


def redis_ok():
    try:
        return get_redis() is not None
    except Exception:
        return False


def incr_daily_download(delta=1):
    """每日下载计数（Redis，失败降级内存）。返回今日累计计数或 None。"""
    import time
    day = time.strftime("%Y-%m-%d")
    key = f"tg:dl:{day}"
    r = get_redis()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.incrby(key, delta)
            pipe.expire(key, 172800)
            v = int(pipe.execute()[0])
            # Redis 正常期间同步累加内存计数：降级/恢复切换时计数不漂移
            _memory_incr(day, delta)
            return v
        except Exception:
            _handle_failure()
    # 内存降级
    _mark_degraded()
    return _memory_incr(day, delta)


_degraded_at = ""
_degraded_count = 0
_degraded_lock = threading.Lock()


def _mark_degraded():
    """记录一次降级（Redis 不可用，回退内存计数）。"""
    global _degraded_at, _degraded_count
    with _degraded_lock:
        _degraded_at = datetime.now().isoformat(timespec="seconds")
        _degraded_count += 1


_memory_counts = {}
_memory_lock = threading.Lock()


def _memory_incr(day, delta):
    with _memory_lock:
        _memory_counts[day] = _memory_counts.get(day, 0) + delta
        # 只保留最近 2 天，避免内存膨胀
        for k in list(_memory_counts):
            if k != day and k < day:
                _memory_counts.pop(k, None)
        return _memory_counts.get(day)


def today_download_count():
    """查询今日累计下载数（优先 Redis，失败用内存）。"""
    import time
    day = time.strftime("%Y-%m-%d")
    r = get_redis()
    if r is not None:
        try:
            v = r.get(f"tg:dl:{day}")
            return int(v or 0)
        except Exception:
            _handle_failure()
    _mark_degraded()
    with _memory_lock:
        return int(_memory_counts.get(day, 0))


def status():
    """Redis 健康与降级统计：{ok, degraded_count, last_degraded}（管理台 AI 页展示用）。"""
    ok = redis_ok()
    with _degraded_lock:
        return {
            "ok": ok,
            "degraded_count": _degraded_count,
            "last_degraded": _degraded_at or "",
        }
