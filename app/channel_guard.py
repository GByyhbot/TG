"""失效频道源守护：解析失败计数、自动清除判定与配置修剪。

设计要点：
- 失败计数持久化在 data/channel-failures.json，跨重启累计；解析成功即清除该 source 的计数。
- 自动清除必须满足「健康轮守卫」：本轮至少 1 个 source 解析成功（全失败 = 网络/代理故障，
  不可作为频道失效的证据，不计数不清除）。
- 配置修剪只删除等价 source 字符串，分组被删空时置 enabled=false（与管理台表单校验
  「enabled 分组禁止空 sources」保持一致），不触碰其他任何字段。
- 实际写回由调用方走 AdminServer._update_config（备份 + dump 回验 + 热更）安全路径完成。
"""
import json
import os
import time
from .common import to_utc_iso  # M-32：落盘时间单一来源


def failures_path(data_dir):
    return os.path.join(str(data_dir), "channel-failures.json")


def load_failures(data_dir):
    """读取失败计数器；文件缺失/损坏视为空表（不抛错，不影响采集主流程）。"""
    path = failures_path(data_dir)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_failures(data_dir, counters):
    """原子写失败计数器（tmp + os.replace，仿 background-jobs 持久化先例）。"""
    path = failures_path(data_dir)
    tmp = path + ".tmp"
    payload = json.dumps(counters, ensure_ascii=False, indent=2)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
    os.replace(tmp, path)


class FailureLedger:
    """一轮解析共用一本账：读一次、内存里改、结束时写一次（L-16）。

    `resolve_channels` 原本对每个 source 各做一次「读 JSON → 改 → 原子写」，
    N 个频道就是 2N 次同步 IO 且全跑在主循环上；NAS 抖动时整条解析被拖住。
    """

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.counters = load_failures(data_dir)
        self.dirty = False

    def record_failure(self, source, error_text):
        """某 source 解析失败：计数 +1，返回最新计数（不落盘）。"""
        key = str(source)
        entry = self.counters.get(key) or {}
        entry["count"] = int(entry.get("count") or 0) + 1
        entry["last_error"] = str(error_text)[:300]
        entry["last_at"] = to_utc_iso()  # M-32：落盘时间统一走 common.to_utc_iso()
        self.counters[key] = entry
        self.dirty = True
        return entry["count"]

    def record_success(self, source):
        """某 source 解析成功：清除其失败计数（不落盘）。"""
        if self.counters.pop(str(source), None) is not None:
            self.dirty = True

    def flush(self):
        """有变更才写盘，返回是否真的写了。"""
        if not self.dirty:
            return False
        save_failures(self.data_dir, self.counters)
        self.dirty = False
        return True


def record_failure(data_dir, source, error_text):
    """单条失败即落盘的便捷封装（整轮批量请用 FailureLedger）。"""
    ledger = FailureLedger(data_dir)
    count = ledger.record_failure(source, error_text)
    ledger.flush()
    return count


def record_success(data_dir, source):
    """单条成功即落盘的便捷封装（整轮批量请用 FailureLedger）。"""
    ledger = FailureLedger(data_dir)
    ledger.record_success(source)
    ledger.flush()


def prune_candidates(counters, threshold):
    """连续失败轮数达到阈值的 source 列表（不含错误详情）。"""
    out = []
    for key, entry in counters.items():
        if int((entry or {}).get("count") or 0) >= threshold:
            out.append(key)
    return sorted(out)


def classify_error(exc):
    """把解析异常分为 hard（频道确实不存在/无权限）与 transient（网络/限流）。

    仅用于日志与通知文案；计数规则统一按轮次，不依赖该分类。
    """
    name = type(exc).__name__
    text = str(exc)
    hard_markers = (
        "ChannelInvalid", "ChannelPrivate", "ChannelDeactivated",
        "cannot find any entity", "no entity corresponding",
    )
    if any(marker.lower() in (name + " " + text).lower() for marker in hard_markers):
        return "hard"
    transient_markers = ("Timeout", "Connection", "FloodWait", "Cancel", "IO")
    if any(marker.lower() in name.lower() for marker in transient_markers):
        return "transient"
    return "unknown"


def normalize(value):
    """与解析入口同一归一化（@handle 剥前缀、数字转 int 后字符串化）。

    失败计数的键是归一化后的 source，而 config.yaml 里存的是原文（含 @）；
    计数键与配置条目的比较必须两侧都经此函数，否则永远对不上。
    """
    try:
        from .common import normalize_source
        return str(normalize_source(value))
    except Exception:
        return str(value)


def prune_dead_sources(config, dead_sources):
    """从 config 的全部分组移除失效 source，返回 (new_config, removed, disabled_groups)。

    - 等价比较用 str()：兼容 YAML 里的 int 数字 ID 与字符串 @handle。
    - 分组 sources 被删空时置 enabled=false（管理台表单禁止 enabled 分组空 sources）。
    - 深拷贝后修改，不动传入对象与其余字段。
    """
    dead_keys = {str(s) for s in dead_sources}
    import copy
    new_config = copy.deepcopy(config)
    removed = []
    disabled_groups = []
    for group in new_config.get("channels") or []:
        sources = group.get("sources")
        if not isinstance(sources, list):
            continue
        kept = []
        for src in sources:
            if normalize(src) in dead_keys:
                if str(src) not in removed:
                    removed.append(str(src))
            else:
                kept.append(src)
        if removed and len(kept) != len(sources):
            group["sources"] = kept
            if not kept and group.get("enabled"):
                group["enabled"] = False
                disabled_groups.append(str(group.get("name") or group.get("category") or "?"))
    return new_config, removed, disabled_groups
