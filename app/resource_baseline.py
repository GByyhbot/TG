#!/usr/bin/env python3
"""连续采集容器 cgroup 资源基线（只读，纯标准库）。

输出 JSONL，每个采样一行。CPU 计数器同时给出累计值与相邻采样增量：
- memory.current / anon / swap current
- memory limit、working memory（扣除 inactive_file）
- CPU 配额、使用量、节流周期与节流时间
- pids current / peak / max

用法（在容器内）：
  python -m app.resource_baseline --interval 1 --duration 600 \
      --output /tmp/resource-baseline.jsonl

脚本不访问业务接口、不读取图片或数据库。默认要求四项核心指标齐全：
memory current、anon、swap current、CPU throttling；缺失时退出，避免把空数据
误当成基线。cgroup v1 与 v2 均支持。
"""
import argparse
import json
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

DEFAULT_CGROUP_ROOT = Path('/sys/fs/cgroup')
UNLIMITED = 1 << 60


def _read_text(path):
    try:
        return path.read_text(encoding='ascii').strip()
    except (OSError, UnicodeDecodeError):
        return None


def _read_int(path):
    value = _read_text(path)
    if value is None or value == 'max':
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return None if number < 0 or number >= UNLIMITED else number


def _read_counters(path):
    value = _read_text(path)
    if value is None:
        return {}
    counters = {}
    for line in value.splitlines():
        key, separator, raw = line.partition(' ')
        if not separator:
            continue
        try:
            counters[key] = int(raw)
        except ValueError:
            continue
    return counters


def _first_int(root, names):
    for name in names:
        value = _read_int(root / name)
        if value is not None:
            return value
    return None


def _first_counters(root, names):
    for name in names:
        value = _read_counters(root / name)
        if value:
            return value
    return {}


def _memory(root):
    current = _first_int(root, ('memory.current', 'memory/memory.usage_in_bytes'))
    limit = _first_int(root, ('memory.max', 'memory/memory.limit_in_bytes'))
    stats = _first_counters(root, ('memory.stat', 'memory/memory.stat'))
    anon = stats.get('anon')
    if anon is None:
        anon = stats.get('total_rss', stats.get('rss'))
    inactive_file = stats.get('inactive_file', stats.get('total_inactive_file'))
    working = None
    if current is not None and inactive_file is not None:
        working = max(0, current - inactive_file)

    swap_current = _first_int(root, ('memory.swap.current',))
    swap_limit = _first_int(root, ('memory.swap.max',))
    swap_peak = _first_int(root, ('memory.swap.peak',))
    if swap_current is None:
        memsw = _first_int(root, ('memory/memory.memsw.usage_in_bytes',))
        if memsw is not None and current is not None:
            swap_current = max(0, memsw - current)
    if swap_limit is None:
        memsw_limit = _first_int(root, ('memory/memory.memsw.limit_in_bytes',))
        if memsw_limit is not None and limit is not None:
            swap_limit = max(0, memsw_limit - limit)

    return {
        'current': current,
        'limit': limit,
        'anon': anon,
        'inactive_file': inactive_file,
        'working': working,
        'swap_current': swap_current,
        'swap_limit': swap_limit,
        'swap_peak': swap_peak,
    }


def _cpu(root):
    quota = _first_int(root, ('cpu.max',))
    period = None
    cpu_max = _read_text(root / 'cpu.max')
    if cpu_max:
        parts = cpu_max.split()
        if len(parts) == 2:
            try:
                quota = None if parts[0] == 'max' else int(parts[0])
                period = int(parts[1])
            except ValueError:
                quota = period = None
    if quota is None:
        quota = _first_int(root, (
            'cpu/cpu.cfs_quota_us',
            'cpu,cpuacct/cpu.cfs_quota_us',
        ))
        period = _first_int(root, (
            'cpu/cpu.cfs_period_us',
            'cpu,cpuacct/cpu.cfs_period_us',
        ))

    stats = _first_counters(root, (
        'cpu.stat',
        'cpu,cpuacct/cpu.stat',
        'cpu/cpu.stat',
    ))
    usage_usec = stats.get('usage_usec')
    if usage_usec is None:
        usage_ns = _first_int(root, (
            'cpuacct/cpuacct.usage',
            'cpu,cpuacct/cpuacct.usage',
        ))
        usage_usec = None if usage_ns is None else usage_ns // 1000
    throttled_usec = stats.get('throttled_usec')
    if throttled_usec is None and 'throttled_time' in stats:
        throttled_usec = stats['throttled_time'] // 1000

    quota_cpus = None
    if quota and period:
        quota_cpus = quota / period

    return {
        'quota_cpus': quota_cpus,
        'usage_usec': usage_usec,
        'user_usec': stats.get('user_usec'),
        'system_usec': stats.get('system_usec'),
        'nr_periods': stats.get('nr_periods'),
        'nr_throttled': stats.get('nr_throttled'),
        'throttled_usec': throttled_usec,
    }


def _pids(root):
    return {
        'current': _first_int(root, ('pids.current', 'pids/pids.current')),
        'peak': _first_int(root, ('pids.peak', 'pids/pids.peak')),
        'max': _first_int(root, ('pids.max', 'pids/pids.max')),
    }


def read_snapshot(root, now=None):
    root = Path(root)
    sample = {
        'timestamp': (now or datetime.now().astimezone()).isoformat(timespec='milliseconds'),
        'cgroup_version': 2 if (root / 'memory.current').exists() else 1,
        'memory': _memory(root),
        'cpu': _cpu(root),
        'pids': _pids(root),
    }
    return sample


def add_cpu_delta(sample, previous, elapsed_seconds):
    """把相邻采样的 CPU 累计计数器换算成便于画图的区间值。"""
    cpu = sample['cpu']
    if previous is None or elapsed_seconds <= 0:
        cpu.update({
            'delta_elapsed_usec': None,
            'delta_usage_usec': None,
            'usage_cores': None,
            'delta_nr_periods': None,
            'delta_nr_throttled': None,
            'throttled_period_ratio': None,
            'delta_throttled_usec': None,
            'throttled_time_ratio': None,
        })
        return

    elapsed_usec = elapsed_seconds * 1_000_000
    previous_cpu = previous['cpu']

    def delta(name):
        current = cpu.get(name)
        before = previous_cpu.get(name)
        if current is None or before is None:
            return None
        return max(0, current - before)

    usage_delta = delta('usage_usec')
    periods_delta = delta('nr_periods')
    throttled_delta = delta('nr_throttled')
    throttled_time_delta = delta('throttled_usec')
    cpu.update({
        'delta_elapsed_usec': round(elapsed_usec, 3),
        'delta_usage_usec': usage_delta,
        'usage_cores': None if usage_delta is None else usage_delta / elapsed_usec,
        'delta_nr_periods': periods_delta,
        'delta_nr_throttled': throttled_delta,
        'throttled_period_ratio': (
            None if not periods_delta or throttled_delta is None
            else throttled_delta / periods_delta
        ),
        'delta_throttled_usec': throttled_time_delta,
        'throttled_time_ratio': (
            None if throttled_time_delta is None else throttled_time_delta / elapsed_usec
        ),
    })


def missing_core_metrics(sample):
    missing = []
    memory = sample['memory']
    cpu = sample['cpu']
    if memory['current'] is None:
        missing.append('memory.current')
    if memory['anon'] is None:
        missing.append('memory.stat anon/rss')
    if memory['swap_current'] is None:
        missing.append('memory.swap.current')
    if cpu['nr_periods'] is None or cpu['nr_throttled'] is None:
        missing.append('cpu.stat nr_periods/nr_throttled')
    if cpu['throttled_usec'] is None:
        missing.append('cpu.stat throttled_usec/throttled_time')
    return missing


def _summary(samples, elapsed_seconds):
    def maximum(path):
        values = [sample[path[0]][path[1]] for sample in samples]
        values = [value for value in values if value is not None]
        return max(values) if values else None

    first = samples[0]['cpu']
    last = samples[-1]['cpu']

    def total_delta(name):
        if first.get(name) is None or last.get(name) is None:
            return None
        return max(0, last[name] - first[name])

    usage_delta = total_delta('usage_usec')
    return {
        'event': 'summary',
        'samples': len(samples),
        'elapsed_seconds': round(elapsed_seconds, 3),
        'memory_current_max': maximum(('memory', 'current')),
        'anon_max': maximum(('memory', 'anon')),
        'swap_current_max': maximum(('memory', 'swap_current')),
        'cpu_usage_cores_avg': (
            None if usage_delta is None or elapsed_seconds <= 0
            else usage_delta / (elapsed_seconds * 1_000_000)
        ),
        'cpu_nr_throttled_delta': total_delta('nr_throttled'),
        'cpu_throttled_usec_delta': total_delta('throttled_usec'),
    }


def _positive_float(value):
    number = float(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('必须大于 0')
    return number


def _non_negative_float(value):
    number = float(value)
    if number < 0:
        raise argparse.ArgumentTypeError('不能小于 0')
    return number


def _positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('必须大于 0')
    return number


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='连续采集容器 cgroup 资源基线（JSONL）')
    parser.add_argument('--cgroup-root', type=Path, default=DEFAULT_CGROUP_ROOT)
    parser.add_argument('--interval', type=_positive_float, default=1.0,
                        help='采样间隔秒数，默认 1')
    parser.add_argument('--duration', type=_non_negative_float, default=0.0,
                        help='采集时长秒数；0 表示持续到 Ctrl+C/SIGTERM')
    parser.add_argument('--samples', type=_positive_int,
                        help='达到指定采样数后停止；可与 --duration 同时使用，先到者停止')
    parser.add_argument('--output', type=Path,
                        help='JSONL 输出文件；省略则写 stdout')
    parser.add_argument('--allow-missing', action='store_true',
                        help='核心指标缺失时仍采集并输出 null')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    stop = False

    def request_stop(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    first = read_snapshot(args.cgroup_root)
    missing = missing_core_metrics(first)
    if missing and not args.allow_missing:
        print(json.dumps({'event': 'error', 'missing': missing}, sort_keys=True), file=sys.stderr)
        return 2

    output = args.output.open('w', encoding='utf-8') if args.output else None
    stream = output or sys.stdout
    samples = []
    previous = None
    previous_at = None
    first_at = None
    last_at = None
    started_at = time.monotonic()
    try:
        while not samples or not stop:
            now = time.monotonic()
            sample = first if not samples else read_snapshot(args.cgroup_root)
            elapsed = 0.0 if previous_at is None else now - previous_at
            add_cpu_delta(sample, previous, elapsed)
            stream.write(json.dumps(sample, ensure_ascii=False, sort_keys=True) + '\n')
            stream.flush()
            samples.append(sample)
            previous = sample
            previous_at = now
            first_at = now if first_at is None else first_at
            last_at = now

            if stop or (args.samples and len(samples) >= args.samples):
                break
            remaining = args.duration - (now - started_at)
            if args.duration and remaining <= 0:
                break
            time.sleep(min(args.interval, remaining) if args.duration else args.interval)
    finally:
        if output is not None:
            output.close()

    print(json.dumps(_summary(samples, last_at - first_at),
                     ensure_ascii=False, sort_keys=True), file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
