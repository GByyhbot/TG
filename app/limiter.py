# -*- coding: utf-8 -*-

import asyncio
import random
import time
from collections import deque

from . import redis_conn

class DownloadLimiter:
    '''Bounded-memory sliding-window limiter for media downloads.
    附带 Redis 每日下载配额计数（失败自动降级内存）。
    '''

    WINDOWS = (('minute', 60.0), ('hour', 3600.0), ('day', 86400.0))

    def __init__(self, cfg, *, clock=None, sleep=None, uniform=None):
        self.delay = {}
        self.limits = {}
        self.events = {}
        self.clock = clock or time.monotonic
        self.sleep = sleep or asyncio.sleep
        self.uniform = uniform or random.uniform
        self.lock = asyncio.Lock()
        self.daily_recorded = 0
        self.reconfigure(cfg)

    def reconfigure(self, cfg):
        """Apply new limits without discarding active window history."""
        cfg = cfg or {}
        limits = cfg.get('limit', {}) or {}
        new_limits = {
            name: max(0, int(limits.get(name, 0) or 0))
            for name, _ in self.WINDOWS
        }
        self.delay = dict(cfg.get('delay', {}) or {})
        self.events = {
            name: self.events.get(name, deque())
            for name, _ in self.WINDOWS if new_limits[name]
        }
        self.limits = new_limits

    def _prune(self, now):
        for name, window in self.WINDOWS:
            queue = self.events.get(name)
            if queue is not None:
                cutoff = now - window
                while queue and queue[0] <= cutoff:
                    queue.popleft()

    def _required_wait(self, now):
        waits = (
            queue[0] + window - now
            for name, window in self.WINDOWS
            if (queue := self.events.get(name)) is not None
            and len(queue) >= self.limits[name]
        )
        return max((0.0, *waits))

    async def wait(self):
        async with self.lock:
            while True:
                now = self.clock()
                self._prune(now)
                seconds = self._required_wait(now)
                if seconds <= 0:
                    break
                await self.sleep(seconds)

            if self.delay.get('enabled', True):
                minimum = max(0.0, float(self.delay.get('min', 0) or 0))
                maximum = max(minimum, float(self.delay.get('max', minimum) or minimum))
                seconds = self.uniform(minimum, maximum)
                if seconds:
                    await self.sleep(seconds)

            now = self.clock()
            self._prune(now)
            for queue in self.events.values():
                queue.append(now)

    async def record_download(self):
        """下载成功后调用：更新 Redis 每日配额计数。

        redis 命令是同步 IO（socket 超时 2s），放线程执行并限时 3s，
        防止 Redis 冷却到期后的首条命令阻塞事件循环。"""
        try:
            self.daily_recorded = int(await asyncio.wait_for(
                asyncio.to_thread(redis_conn.incr_daily_download, 1), 3.0
            ) or 0)
        except Exception:
            pass

    def today_count(self):
        """今日已下载计数（Redis 优先）。"""
        try:
            return int(redis_conn.today_download_count() or 0)
        except Exception:
            return self.daily_recorded

    def window_usage(self):
        """各限速窗口当前使用量（滑动窗口）。"""
        now = self.clock()
        self._prune(now)
        usage = {}
        for name, window in self.WINDOWS:
            usage[name] = {
                "count": len(self.events.get(name) or []),
                "limit": self.limits.get(name, 0),
            }
        return usage
