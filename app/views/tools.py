# -*- coding: utf-8 -*-
"""公开图 API 密钥读取（原 app/views/tools.py 的纯函数；批次 2 后旧视图渲染已下线，只留这一条后端还在用的工具）。"""

from ..common import config_path
def _read_public_api_key():
    """读取公开随机图 API 密钥（管理页展示用）。
    读取失败时按"未启用"展示，与 webapi 的 fail-closed 校验口径一致，
    避免把从未生效的默认密钥当作可用凭据渲染出来。"""
    try:
        import yaml
        with open(config_path(), encoding="utf-8") as _f:
            cfg = yaml.safe_load(_f) or {}
        pub = cfg.get("public_api", {}) or {}
        return str(pub.get("api_key") or ""), bool(pub.get("enabled", False))
    except Exception:
        return "", False
