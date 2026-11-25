# -*- coding: utf-8 -*-
"""持久化 AI 分类运行指标，保留最近 24 小时和最多 500 次运行。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

from .common import local_tz, parse_utc, to_utc_iso, utc_now

_LOCK = threading.RLock()


def _path(data_dir):
    return Path(data_dir) / "ai-metrics.jsonl"


def load(data_dir, hours=24):
    cutoff = utc_now() - timedelta(hours=max(1, int(hours)))
    rows = []
    try:
        for line in _path(data_dir).read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            when = parse_utc(item.get("timestamp") or "")
            if when >= cutoff:
                rows.append(item)
    except FileNotFoundError:
        pass
    except Exception:
        return []
    return rows


def record(data_dir, values):
    item = dict(values or {})
    item["timestamp"] = to_utc_iso()  # M-32：jsonl 里只存 UTC(Z)，读取方 parse_utc 兜住旧行
    with _LOCK:
        path = _path(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = []
        try:
            existing = path.read_text(encoding="utf-8").splitlines()[-499:]
        except FileNotFoundError:
            pass
        lines = existing + [json.dumps(item, ensure_ascii=False, separators=(",", ":"))]
        fd, temp = tempfile.mkstemp(prefix=".ai-metrics-", suffix=".jsonl", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write("\n".join(lines) + "\n"); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


def summary(data_dir, hours=24):
    rows = load(data_dir, hours)
    scanned = sum(int(x.get("scanned") or 0) for x in rows)

    def _when(item):
        try:
            return parse_utc(item.get("timestamp") or "")
        except Exception:
            return None

    # P50：各次运行单图平均耗时（avg_ms）的中位数
    avgs = sorted(float(x.get("avg_ms") or 0) for x in rows)
    p50 = avgs[len(avgs) // 2] if avgs else 0

    # 逐小时趋势：最近 24 小时，旧 -> 新
    hourly = []
    now = utc_now()
    for h in range(23, -1, -1):
        start = now - timedelta(hours=h + 1)
        end = now - timedelta(hours=h)
        scanned_h = 0
        for x in rows:
            when = _when(x)
            if when is not None and start <= when < end:
                scanned_h += int(x.get("scanned") or 0)
        hourly.append({
            "h": start.astimezone(local_tz()).strftime("%H"),  # 刻度按 TZ 本地小时
            "scanned": scanned_h,
        })

    return {
        "hours": hours, "runs": len(rows), "scanned": scanned,
        "failures": sum(int(x.get("failures") or 0) for x in rows),
        "no_hits": sum(int(x.get("no_hits") or 0) for x in rows),
        "avg_ms": round(sum(float(x.get("avg_ms") or 0) * int(x.get("scanned") or 0) for x in rows) / scanned, 2) if scanned else 0,
        "p50_ms": round(p50, 2),
        "p95_ms": max((float(x.get("p95_ms") or 0) for x in rows), default=0),
        "peak_memory": max((int(x.get("peak_memory") or 0) for x in rows), default=0),
        "hourly": hourly,
        "recent": list(reversed(rows[-10:])),
    }
