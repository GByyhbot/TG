"""Telegram Bot API 反向代理服务。

将客户端请求转发到 api.telegram.org，隐藏真实 Token。
独立于 webapi 运行在单独端口。
"""

from __future__ import annotations

import asyncio
import hmac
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


_CONFIG_CACHE = {"signature": None, "data": ()}
_CONFIG_CACHE_LOCK = threading.Lock()


def _config_candidates():
    """配置文件优先级：新布局 `config/config.yaml`（或 TG_CONFIG）在前，旧单文件在后。"""
    return (config_path(), Path("config.yaml"))


def _cached_configs():
    """按文件签名缓存解析结果（O-03：以前每个请求都要同步读盘解析 YAML 两遍）。

    签名取 (路径, mtime_ns, size)，改完配置下一次请求立刻生效——固定 TTL 会让刚换的
    代理密钥在一个窗口内不生效，那比多读一次盘更糟。返回的是按优先级排好的 dict 元组，
    调用方自己挑需要的段，保持与逐个文件尝试相同的语义。
    """
    signature = []
    for candidate in _config_candidates():
        try:
            stat = candidate.stat()
            signature.append((candidate.as_posix(), stat.st_mtime_ns, stat.st_size))
        except OSError:
            signature.append((candidate.as_posix(), None, None))
    key = tuple(signature)
    with _CONFIG_CACHE_LOCK:
        if _CONFIG_CACHE["signature"] == key:
            return _CONFIG_CACHE["data"]
    try:
        import yaml
    except ImportError:
        return ()
    parsed = []
    for candidate in _config_candidates():
        try:
            loaded = yaml.safe_load(candidate.read_text(encoding="utf-8-sig")) or {}
        except Exception:
            continue
        if isinstance(loaded, dict):
            parsed.append(loaded)
    result = tuple(parsed)
    with _CONFIG_CACHE_LOCK:
        _CONFIG_CACHE["signature"] = key
        _CONFIG_CACHE["data"] = result
    return result


def _socks_proxy():
    """获取出站 SOCKS 代理：环境变量 TG_SOCKS_PROXY 优先，回退容器内 config.yaml 的 proxy 段。

    返回 (ProxyType, host, port, username, password) 或 None。
    """
    env = os.getenv("TG_SOCKS_PROXY", "").strip()
    if env:
        parts = _parse_proxy_parts(env)
        if parts:
            return parts
    for cfg in _cached_configs():
        proxy = cfg.get("proxy") or {}
        if proxy.get("enabled") and str(proxy.get("type", "")).lower() in ("socks5", "socks5h"):
            return (
                ProxyType.SOCKS5,
                proxy["host"],
                int(proxy["port"]),
                proxy.get("username") or None,
                proxy.get("password") or None,
            )
    return None


def _proxy_auth_config():
    """botproxy 鉴权配置，返回 (auth_enabled, auth_token, auth_enabled_declared)。

    - auth_token：config.yaml botproxy.auth_token，回退环境变量 TG_BOTPROXY_AUTH；
    - 第三个值是 `auth_enabled` 这行**在配置里出现过没有**——O-03 要靠它区分
      「忘了填密钥」和「就是不设防」，前者必须 fail-closed，后者是运维留的出口。
    读盘与 `_socks_proxy` 共用 `_cached_configs()`，不再每请求 `yaml.safe_load`。
    """
    enabled, token, declared = True, "", False
    for cfg in _cached_configs():
        botproxy = cfg.get("botproxy")
        if isinstance(botproxy, dict):
            declared = "auth_enabled" in botproxy
            enabled = bool(botproxy.get("auth_enabled", True))
            token = str(botproxy.get("auth_token") or "")
            break
    if not token:
        token = os.getenv("TG_BOTPROXY_AUTH", "")
    return enabled, token, declared


def _check_proxy_auth(request: Request) -> None:
    """代理鉴权（O-03）：没配密钥不再等于不设防，而是直接不服务。

    旧逻辑 `if not enabled or not token: return` 让「auth_token 忘了填」退化成局域网
    公用的 Bot API 跳板；现在只有配置里显式写了 `auth_enabled: false` 才允许无鉴权运行。
    密钥只认 `X-TG-Proxy-Key` 请求头——query 传 key 会进访问日志与浏览器历史。
    """
    enabled, token, declared = _proxy_auth_config()
    if not token:
        if declared and not enabled:
            log.warning("botproxy.auth_token 为空且 auth_enabled=false：代理以无鉴权模式运行")
            return
        raise HTTPException(
            status_code=503,
            detail="未配置代理访问密钥：写入 botproxy.auth_token，"
                   "或明确设置 botproxy.auth_enabled: false 才允许无鉴权运行",
        )
    if not enabled:
        return
    provided = request.headers.get("X-TG-Proxy-Key", "")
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
