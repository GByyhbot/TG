"""Telegram Bot API 反向代理服务。

将客户端请求转发到 api.telegram.org，隐藏真实 Token。
独立于 webapi 运行在单独端口。
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from pathlib import Path

from .common import config_path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response

try:
    import aiohttp
except ImportError:
    aiohttp = None  # type: ignore[assignment]

try:
    from aiohttp_socks import ProxyConnector, ProxyType
except ImportError:
    ProxyConnector = None  # type: ignore[assignment]
    ProxyType = None  # type: ignore[assignment]

log = logging.getLogger("botproxy")

# =========================================================
# FastAPI 应用
# =========================================================

bot_app = FastAPI(
    title="TG Bot API Proxy",
    version="1.0",
    docs_url=None,
    redoc_url=None,
)


# =========================================================
# TG Bot API 代理路由
# =========================================================

BOT_API_BASE = "https://api.telegram.org"


@bot_app.api_route("/proxy/bot/{token}/{method}", methods=["GET", "POST"])
async def tg_bot_proxy(token: str, method: str, request: Request):
    """旧路径：/proxy/bot/{token}/{method}。"""
    return await _forward(token, method, request)


@bot_app.api_route("/bot{token}/{method}", methods=["GET", "POST"])
async def tg_bot_proxy_standard(token: str, method: str, request: Request):
    """标准 Bot API 路径：/bot{token}/{method}（对应 api.telegram.org 格式）。"""
    return await _forward(token, method, request)


def _parse_proxy_parts(url):
    """解析 socks5://[user:pass@]host:port 形式的代理 URL，返回 (ProxyType, host, port, username, password)。"""
    try:
        from urllib.parse import urlsplit
    except Exception:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme in ("socks5h", "socks5"):
            ptype = ProxyType.SOCKS5
        elif parsed.scheme == "socks4":
            ptype = ProxyType.SOCKS4
        elif parsed.scheme in ("http", "https"):
            ptype = ProxyType.HTTP
        else:
            return None
        return (
            ptype,
            parsed.hostname,
            parsed.port or 1080,
            parsed.username or None,
            parsed.password or None,
        )
    except Exception:
        return None


def _socks_proxy():
    """获取出站 SOCKS 代理：环境变量 TG_SOCKS_PROXY 优先，回退容器内 config.yaml 的 proxy 段。

    返回 (ProxyType, host, port, username, password) 或 None。
    """
    env = os.getenv("TG_SOCKS_PROXY", "").strip()
    if env:
        parts = _parse_proxy_parts(env)
        if parts:
            return parts
    try:
        import yaml
    except ImportError:
        return None
    for path in (config_path(), Path("config.yaml")):
        candidate = Path(path)
        if not candidate.exists():
            continue
        try:
            cfg = yaml.safe_load(candidate.read_text(encoding="utf-8-sig")) or {}
            proxy = cfg.get("proxy") or {}
            if proxy.get("enabled") and str(proxy.get("type", "")).lower() in ("socks5", "socks5h"):
                return (
                    ProxyType.SOCKS5,
                    proxy["host"],
                    int(proxy["port"]),
                    proxy.get("username") or None,
                    proxy.get("password") or None,
                )
        except Exception:
            continue
    return None


import hmac

def _proxy_auth_config():
    """读取 botproxy 鉴权配置，返回 (auth_enabled, auth_token)。
    - auth_enabled：config.yaml botproxy.auth_enabled（默认 true，即配置了密钥就鉴权）
    - auth_token：config.yaml botproxy.auth_token，回退环境变量 TG_BOTPROXY_AUTH
    """
    enabled = True
    token = ""
    try:
        import yaml
        with open(config_path(), encoding="utf-8") as _f:
            cfg = yaml.safe_load(_f) or {}
        bp = cfg.get("botproxy", {}) or {}
        enabled = bool(bp.get("auth_enabled", True))
        token = bp.get("auth_token") or ""
    except Exception:
        pass
    if not token:
        token = os.getenv("TG_BOTPROXY_AUTH", "")
    return enabled, token

def _check_proxy_auth(request: Request) -> None:
    """鉴权开关：auth_enabled=false 或无密钥时放行；开启且有密钥时校验请求携带的密钥。"""
    enabled, token = _proxy_auth_config()
    if not enabled or not token:
        return
    provided = request.headers.get("X-TG-Proxy-Key", "")
    if not provided:
        provided = request.query_params.get("proxy_key", "")
    if not provided or not hmac.compare_digest(provided.encode("utf-8", "replace"), token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="未授权：缺少正确的代理访问密钥")

async def _forward(token: str, method: str, request: Request):
    """将 Bot API 请求转发到 api.telegram.org。"""
    _check_proxy_auth(request)

    if aiohttp is None:
        raise HTTPException(status_code=500, detail="aiohttp 未安装，无法代理")

    # Token 格式校验：数字 + 冒号 + 35 位字母数字或下划线/短横线
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{35}", token):
        raise HTTPException(status_code=400, detail="无效的 Bot Token 格式")

    target_url = f"{BOT_API_BASE}/bot{token}/{method}"
    query_params = dict(request.query_params)
    # 请求体上限：Bot API 文件上传最大 50MB，超限直接 413，
    # 防止无鉴权端点被超大请求体打爆容器内存（body 全量读入；额度见 compose mem_limit）
    content_length = int(request.headers.get("content-length") or 0)
    if content_length > 52_428_800:
        raise HTTPException(status_code=413, detail="请求体过大（上限 50MB）")
    body = await request.body()
    if len(body) > 52_428_800:
        raise HTTPException(status_code=413, detail="请求体过大（上限 50MB）")

    # 过滤不需要转发的请求头
    headers = {}
    skip_headers = {
        "host", "connection", "transfer-encoding",
        "content-length", "content-encoding",
    }
    for key, value in request.headers.items():
        if key.lower() not in skip_headers:
            headers[key] = value

    timeout = aiohttp.ClientTimeout(total=60)
    session_kwargs = {"timeout": timeout}
    if ProxyConnector is not None:
        socks = _socks_proxy()
        if socks:
            ptype, host, port, username, password = socks
            try:
                session_kwargs["connector"] = ProxyConnector(
                    proxy_type=ptype,
                    host=host,
                    port=port,
                    username=username,
                    password=password,
                    rdns=True,  # 远程 DNS，避免本地解析被污染
                )
            except Exception:
                log.warning("SOCKS 代理初始化失败，改为直连", exc_info=True)

    try:
        async with aiohttp.ClientSession(**session_kwargs) as session:
            async with session.request(
                method=request.method,
                url=target_url,
                params=query_params if query_params else None,
                data=body if body else None,
                headers=headers,
            ) as resp:
                response_body = await resp.read()
                return Response(
                    content=response_body,
                    status_code=resp.status,
                    headers={
                        "Content-Type": resp.headers.get(
                            "Content-Type", "application/json"
                        ),
                    },
                )
    except aiohttp.ClientError as exc:
        log.error("Bot API 代理请求失败: %s: %r", type(exc).__name__, exc)
        raise HTTPException(status_code=502, detail=f"代理请求失败: {exc}")
    except asyncio.TimeoutError:
        log.error("Bot API 代理请求超时")
        raise HTTPException(status_code=502, detail="代理请求超时")
    except Exception as exc:  # 兜底：避免 500 且无信息
        log.exception("Bot API 代理未预期错误")
        raise HTTPException(status_code=502, detail=f"代理请求异常: {exc}")


# =========================================================
# uvicorn 启动辅助
# =========================================================

def start_botproxy(
    host: str = "0.0.0.0",
    port: int = 8091,
) -> threading.Thread:
    """在独立守护线程中启动 Bot API 代理服务 uvircorn 服务器。"""
    import uvicorn

    config = uvicorn.Config(
        bot_app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)

    thread = threading.Thread(
        target=server.run,
        name="botproxy-uvicorn",
        daemon=True,
    )
    thread.start()
    log.info("Bot API 代理服务已启动: http://%s:%s", host, port)
    return thread
