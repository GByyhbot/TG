# -*- coding: utf-8 -*-
"""自动化标签规则引擎。

按 来源(分类/频道) / 尺寸 / 时间 / 大小 匹配规则，为入库图片自动打标签。
规则定义在 config.yaml 的 tag_rules 段：
  tag_rules:
    - name: 高清精选
      category: ""          # 留空=全部分类
      channel: ""           # 留空=全部频道
      min_width: 3000       # 0=不限
      max_width: 0
      min_height: 0
      max_height: 0
      min_size_mb: 0        # 0=不限
      max_size_mb: 0
      date_from: ""         # YYYY-MM-DD，留空=不限
      date_to: ""
      tags: "精选,高清"     # 逗号分隔，命中则合并进图片 tags
      enabled: true
"""

from __future__ import annotations


def _to_int(value):
    try:
        if value in (None, ""):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


def _to_float(value):
    try:
        if value in (None, ""):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def load_rules(cfg):
    """从 config 字典解析启用的规则列表。"""
    raw = cfg.get("tag_rules") if isinstance(cfg, dict) else None
    rules = []
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        if not r.get("enabled", True):
            continue
        tags = str(r.get("tags") or "").strip()
        if not tags:
            continue
        rules.append(
            {
                "name": str(r.get("name") or "").strip(),
                "category": str(r.get("category") or "").strip(),
                "channel": str(r.get("channel") or "").strip(),
                "min_width": _to_int(r.get("min_width")),
                "max_width": _to_int(r.get("max_width")),
                "min_height": _to_int(r.get("min_height")),
                "max_height": _to_int(r.get("max_height")),
                "min_size_mb": _to_float(r.get("min_size_mb")),
                "max_size_mb": _to_float(r.get("max_size_mb")),
                "date_from": str(r.get("date_from") or "").strip(),
                "date_to": str(r.get("date_to") or "").strip(),
                "tags": [t.strip() for t in tags.split(",") if t.strip()],
            }
        )
    return rules


def match_tags(
    rules,
    *,
    category="",
    channel_key="",
    message_date="",
    width=0,
    height=0,
    size_bytes=0,
):
    """返回命中的标签列表（去重、保序）。"""
    matched = []
    seen = set()
    for r in rules:
        if r["category"] and r["category"] != category:
            continue
        if r["channel"] and r["channel"] != channel_key:
            continue
        # L-17：尺寸/体积未知（0）时 `min_*` 视为不满足，否则无元数据的图片会被
        # 直接打上「高清精选」这类下限标签；`max_*` 仍放行——未知值证明不了越界。
        if r["min_width"] and (not width or width < r["min_width"]):
            continue
        if r["max_width"] and width and width > r["max_width"]:
            continue
        if r["min_height"] and (not height or height < r["min_height"]):
            continue
        if r["max_height"] and height and height > r["max_height"]:
            continue
        if r["min_size_mb"] and (
            not size_bytes or size_bytes < r["min_size_mb"] * 1024 * 1024
        ):
            continue
        if r["max_size_mb"] and size_bytes:
            if size_bytes > r["max_size_mb"] * 1024 * 1024:
                continue
        if r["date_from"] or r["date_to"]:
            if not message_date:
                continue
            d = str(message_date)[:10]
            if r["date_from"] and d < r["date_from"]:
                continue
            if r["date_to"] and d > r["date_to"]:
                continue
        for t in r["tags"]:
            if t not in seen:
                seen.add(t)
                matched.append(t)
    return matched


def merge_tags(existing, new_tags):
    """合并标签：existing(逗号分隔) + new_tags(list) → 去重逗号串。"""
    parts = [t.strip() for t in (existing or "").split(",") if t.strip()]
    seen = set(parts)
    for t in new_tags:
        if t and t not in seen:
            seen.add(t)
            parts.append(t)
    return ",".join(parts)
