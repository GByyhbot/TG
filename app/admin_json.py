"""管理台 JSON 端点（批次 2~6 的 SPA 后端契约）。

背景
----
控制台 9 页（/admin*）与两个登录页（/admin/login、/tg/login）由 Vue 3 + Vite
单页应用接管（frontend/src/admin-main.ts）。页面壳由服务端按认证状态输出
（双壳：登录前 200 + 登录壳，登录后 200 + 应用壳），业务数据全部走 JSON 端点：

  * 不新造 URL：读写复用既有 /admin/* 路径；写操作同时保留「表单 POST + 303」
    的旧行为，只有带 `X-Requested-With: fetch` 或 `Accept: application/json`
    的请求才返回 JSON（双模，决策 D9）；
  * CSRF 口径不变：写操作只读 `application/x-www-form-urlencoded` 表单字段
    `csrf`，只发 `X-CSRF-Token` 头仍会被拒；
  * 鉴权口径不变：Cookie（tg_admin_session）或 Basic Auth。

本模块只放与路由无关的纯函数；路由实现见 `app/admin_web.py`。
"""
from __future__ import annotations

import json

# 这些路径的写操作在「表单 POST + 303」之外额外支持 JSON 响应（双模）。
# 其余路径保持 303 重定向，避免误伤既有脚本调用方。
JSON_WRITE_PATHS = frozenset({
    "/admin/save",
    "/admin/action",
    "/admin/tasks/cancel",
    "/admin/restore",
    "/admin/api-key",
    "/admin/cleanup",
    "/admin/cleanup/run",
    "/admin/ai-classify/save",
    "/admin/ai-label/delete",
    "/admin/ai-classify/validation/generate",
    "/admin/ai-classify/review",
    "/admin/ai-classify/validation/reset",
    "/admin/ai-classify/validation/evaluate",
    "/admin/ai-classify/validation/apply-thresholds",
    "/admin/ai-classify/test",
    "/admin/library/action",
    "/admin/junk/scan",
    "/admin/junk/stop",
    "/admin/junk/delete",
    "/admin/junk/complete",
    "/admin/similar/decide",
    "/admin/gpu/retry",
})


def wants_json(request) -> bool:
    """请求是否要求 JSON 响应（双模开关）。

    两个信号取其一：
      * `X-Requested-With: fetch`（前端 fetch 发送，junk 四个端点历史上就用它）；
      * `Accept: application/json`（管理台 JSON API 的显式声明）。
    普通表单 POST 两个条件都不满足，仍走旧的 303 流程。
    """
    headers = request.headers
    if headers.get("x-requested-with", "").lower() == "fetch":
        return True
    accept = (headers.get("accept", "") or "").lower()
    return "application/json" in accept


def parse_ids(raw_values) -> list[int]:
    """把 `ids` 字段（可能是重复字段、也可能逗号分隔字符串）归一化为去重整数列表。"""
    out: list[int] = []
    for value in raw_values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
    return list(dict.fromkeys(out))


def safe_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def safe_float(value, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def json_dumps(data) -> str:
    return json.dumps(data, ensure_ascii=False)


__all__ = [
    "JSON_WRITE_PATHS",
    "wants_json",
    "parse_ids",
    "safe_int",
    "safe_float",
    "json_dumps",
]
