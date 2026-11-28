"""将 AdminServer HTTP 请求处理迁移为 FastAPI 路由。

工厂函数 `build_admin_router(server)` 返回一个
`fastapi.APIRouter`，挂载到 web_app 后即可替换原
`http.server` 独立端口。

认证采用「美化登录页 + 签名 Cookie 会话」：
  - 页面类端点未登录时返回自定义登录页（不再触发浏览器原生 Basic Auth 弹窗）；
  - 提交凭证校验通过后种下 HttpOnly 签名 Cookie；
  - 兼容旧的 Basic Auth header（供脚本/监控访问）。

安全头：不依赖 starlette 的 middleware API（不同版本支持不一），
在构造每个响应后统一附加，保证任何 FastAPI 版本都可用。
"""

from __future__ import annotations

import asyncio

import base64
import hmac
import html
import logging
import os
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .admin import MAX_BODY_BYTES, parse_channel_form, render_page, render_api_page, render_categories_page, render_stats_page, render_tag_rules_page, render_export_page, render_ai_classify_page, render_ai_validation_section, render_junk_page

from . import junk_detect as _junk
from . import ai_classify as _ai
from . import ai_validation as _ai_validation
from . import ai_metrics as _ai_metrics
from . import redis_conn as _redis

log = logging.getLogger("admin_web")

# ── 会话 Cookie ──────────────────────────────────────
# L-06：Cookie 名只在 common.SESSION_COOKIE 定义一份（webapi 同源）
from .common import SESSION_COOKIE  # noqa: E402
SESSION_TTL = 7 * 24 * 3600  # 7 天
# M-09（批次 5 部分）：Secure 由环境变量开，默认关。NAS 上多数是纯 HTTP 直连，
# 写死 secure=True 会让所有人立刻登不上；有 TLS/反代时置 TG_COOKIE_SECURE=1。
COOKIE_SECURE = str(os.getenv("TG_COOKIE_SECURE", "")).strip().lower() in ("1", "true", "yes")

# ── 登录失败锁定（与 AdminServer._auth_blocked 同一套滑动窗口：5 次/5 分钟）──
_LOGIN_LOCK_SECONDS = 300

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
}


class LoginRequired(Exception):
    """页面未登录，应渲染登录页。"""


def _secured(response):
    """为响应附加安全头（最底层操作，任何版本可用）。"""
    try:
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
    except Exception:
        pass  # 安全头是增强项，失败不影响功能
    return response


def _make_session_token(server):
    from .common import make_session_token as _shared_make
    return _shared_make(server.username, SESSION_TTL)


def _verify_session_token(server, token):
    from .common import verify_session_token as _shared_verify
    return _shared_verify(token)


# ── 美化登录页 ───────────────────────────────────────
LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<title>登录 · TG 图库控制台</title>
  <link rel="icon" href="/icon.svg" type="image/svg+xml">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
<script src="/ui-theme.js"></script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<style>
/* 页面专属样式（控制台登录）：纯 CSS 品牌光晕背景，颜色全部来自令牌 */
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:var(--text-main);background:radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 16%,transparent),transparent 60%),radial-gradient(ellipse 50% 40% at 85% 92%,color-mix(in srgb,var(--info) 10%,transparent),transparent 60%),radial-gradient(ellipse 60% 50% at 50% 115%,color-mix(in srgb,var(--chart-6) 12%,transparent),transparent 60%),var(--bg-base);display:flex;align-items:center;justify-content:center;padding:var(--space-5);font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
[data-theme="light"] body{background:radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 8%,transparent),transparent 60%),radial-gradient(ellipse 50% 40% at 85% 92%,color-mix(in srgb,var(--info) 5%,transparent),transparent 60%),var(--bg-base)}
/* M1：卡片外壳取自 ui.css `.ui-card`（border 1px var(--border)、radius-lg、bg-panel 逐字相同），
   页内只留登录卡自己的宽度、内边距、更重的投影与毛玻璃。 */
.login-card{position:relative;width:min(400px,100%);padding:40px 36px 32px;box-shadow:var(--shadow-3);backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px)}
.login-card::before{content:"";position:absolute;inset:-1px;border-radius:var(--radius-lg);pointer-events:none;background:radial-gradient(circle at 85% 0%,color-mix(in srgb,var(--accent) 14%,transparent),transparent 22rem)}
.brand{display:flex;align-items:center;gap:14px;margin-bottom:var(--space-5)}
.brand-mark{width:46px;height:46px;flex:none;display:grid;place-items:center;border-radius:var(--radius-md);background:var(--grad);color:var(--btn-primary-text);font-weight:800;font-size:var(--fs-18)}
.brand h1{margin:0;font-size:var(--fs-20);font-weight:700;letter-spacing:-.01em;color:var(--text-main)}
.brand p{margin:2px 0 0;color:var(--text-sub);font-size:var(--fs-13)}
.field{margin-bottom:var(--space-4)}
.field label{display:block;font-size:var(--fs-13);color:var(--text-sub);margin-bottom:7px}
.field input{width:100%;padding:12px 14px;font-size:var(--fs-14);color:var(--text-main);background:var(--soft);border:1px solid var(--border);border-radius:var(--radius-md);outline:none;transition:border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
.field input:focus{border-color:color-mix(in srgb,var(--accent) 60%,var(--border));box-shadow:0 0 0 3px var(--accent-soft),0 0 18px color-mix(in srgb,var(--accent) 22%,transparent)}
.btn{width:100%;padding:12px;font-size:var(--fs-16);font-weight:700;color:var(--btn-primary-text);background:var(--grad);border:0;border-radius:var(--radius-md);cursor:pointer;transition:filter var(--dur-fast) var(--ease-out),transform var(--dur-fast) var(--ease-out)}
.btn:hover{filter:brightness(1.06);transform:translateY(-1px)}
.btn:active{transform:none}
.error{margin:14px 0 0;padding:10px 12px;font-size:var(--fs-13);color:var(--danger);background:var(--danger-soft);border:1px solid color-mix(in srgb,var(--danger) 30%,transparent);border-radius:var(--radius-md);display:none}
.error.show{display:block;animation:ui-shake 250ms var(--ease-out)}
@keyframes ui-shake{0%,100%{transform:translateX(0)}25%{transform:translateX(-5px)}75%{transform:translateX(5px)}}
.theme-toggle{position:absolute;top:16px;right:16px;width:40px;height:40px;display:grid;place-items:center;color:var(--text-sub);border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer;font-size:var(--fs-16);transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out)}
.theme-toggle:hover{background:var(--soft);color:var(--text-main)}
.foot{margin-top:var(--space-5);text-align:center;font-size:var(--fs-13);color:var(--text-sub)}
.foot a{color:var(--accent);text-decoration:none}
</style>
</head>
<body>
<main class="ui-card login-card ui-auth-shell">
  <button type="button" class="theme-toggle" id="theme-toggle" aria-label="切换深浅主题"><span aria-hidden="true">🌙</span></button>
  <div class="brand"><div class="brand-mark">TG</div><div><h1>TG 图库控制台</h1><p>采集状态、分类规则与维护操作集中管理</p></div></div>
  <form method="post" action="/admin/login" autocomplete="on">
    <div class="field"><label for="username">用户名</label><input id="username" name="username" type="text" autocomplete="username" required autofocus __CRED_ATTRS__></div>
    <div class="field"><label for="password">密码</label><input id="password" name="password" type="password" autocomplete="current-password" required __CRED_ATTRS__></div>
    <button class="btn" type="submit">登 录</button>
    <div class="error __ERROR_CLASS__" id="error" role="alert">__ERROR__</div>
  </form>
  <div class="foot"><a href="/">返回门户</a></div>
</main>
</body>
</html>"""

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply
from .ui_nav import inject_static_nav

LOGIN_HTML = _static_apply(LOGIN_HTML)


def build_admin_router(server):
    """基于 AdminServer 实例创建 FastAPI APIRouter。

    路由一览：
      - GET  /healthz           (无需认证)
      - GET  /api/status        (需登录)
      - GET  /admin             (需登录，管理页面；未登录返回登录页)
      - GET  /admin/login       (登录页)
      - POST /admin/login       (登录提交)
      - POST /admin/logout      (退出登录)
      - POST /save /admin/save    (需登录 + CSRF)
      - POST /action /admin/action(需登录 + CSRF)
      - POST /restore /admin/restore(需登录 + CSRF)

    旧路径 (/save, /action, /restore) 保留是为了兼容
    admin.py 中 render_page 硬编码的 form action。
    """
    router = APIRouter()

    # ── 鉴权 / CSRF 辅助函数 ──────────────────────
    def _require_auth(request: Request) -> None:
        address = request.client.host if request.client else "unknown"
        if server._auth_blocked(address):
            raise HTTPException(
                status_code=429,
                detail="登录失败次数过多，请 5 分钟后重试",
                headers={"Retry-After": str(_LOGIN_LOCK_SECONDS)},
            )
        cookie = request.cookies.get(SESSION_COOKIE, "")
        if cookie and _verify_session_token(server, cookie):
            server._clear_auth_failures(address)
            return
        auth = request.headers.get("Authorization", "")
        if server._authorized(auth):
            server._clear_auth_failures(address)
            return
        # 登录失败计数：仅统计「提供了 Basic 凭证但不匹配」的真实尝试；
        # 无凭证访问（页面打开 / 15s 状态轮询 / 过期会话 cookie）不计数，
        # 否则会话过期后一个开着的管理页签会在数分钟内把该 IP 锁死 5 分钟
        if auth:
            server._record_auth_failure(address)
        raise LoginRequired()

    def _auth_or_login(request: Request):
        """页面类端点：认证通过返回 None；否则返回登录页。"""
        try:
            _require_auth(request)
            return None
        except LoginRequired:
            return _secured(HTMLResponse(content=_login_page(), status_code=200))

    def _login_page(message: str = "") -> str:
        """登录页统一出口：出错时把顶部告警挂到两个凭证字段上（M36 字段级错误语义）。

        「用户名或密码错误」刻意不区分是哪一个，所以两个字段一起标 invalid，
        说明文字指回顶部 `#error`，读屏用户摸到字段时就能听到同一条原因。
        `show` 由服务端写死：以前靠页内脚本比对 `__ERROR__` 哨兵，而哨兵本身也会被
        替换掉，条件恒假——告警条一直是 `display:none`。
        """
        attrs = 'aria-invalid="true" aria-describedby="error"' if message else ""
        return (
            LOGIN_HTML.replace("__CRED_ATTRS__", attrs)
            .replace("__ERROR_CLASS__", "show" if message else "")
            .replace("__ERROR__", html.escape(message))
        )

    def _login_response_with_error(message: str) -> HTMLResponse:
        return _secured(HTMLResponse(content=_login_page(message), status_code=200))

    def _csrf(request: Request) -> str:
        """当前会话的 CSRF 令牌（M-09）：cookie 优先，其次是显式 Basic 头。

        两条路径都是"攻击者跨站发得出、但读不到"的材料，所以令牌既绑定会话又不需要
        服务端存 session→token 表。没有凭据时返回空串，由 `_check_csrf` fail-closed。
        """
        cookie = request.cookies.get(SESSION_COOKIE, "")
        if cookie and _verify_session_token(server, cookie):
            return server.session_csrf(cookie)
        auth = request.headers.get("Authorization", "")
        return server.session_csrf(auth) if auth else ""

    def _check_csrf(form: dict, request: Request) -> None:
        expected = _csrf(request)
        token = form.get("csrf", [""])[0]
        if not expected or not hmac.compare_digest(token, expected):
            raise ValueError("页面已过期，请刷新后重试。")

    def _render_error(request: Request, error_msg: str) -> HTMLResponse:
        html_text = render_page(
            _csrf(request),
            error=error_msg,
            status=server._status(),
            backups=server._backup_names(),
        )
        return _secured(HTMLResponse(content=html_text, status_code=400))

    def _error_redirect(path: str, error: Exception | str, fragment: str = ""):
        """表单失败后回到原页面，并由页面自己的通知区显示错误。"""
        separator = "&" if "?" in path else "?"
        location = f"{path}{separator}{urlencode({'error': str(error)})}"
        if fragment:
            location += "#" + fragment.lstrip("#")
        return _secured(RedirectResponse(url=location, status_code=303))

    def _wants_validation_fragment(request: Request) -> bool:
        return request.headers.get("X-TG-Fragment", "") == "ai-validation"

    def _render_validation_fragment(label="", after=0, message="", error="", status_code=200, request=None):
        data = _ai_validation.load(server.data_dir)
        content = render_ai_validation_section(
            _csrf(request) if request is not None else "",
            _ai_validation.summary(data),
            _ai_validation.next_item(data, label, after),
            label,
            message=message,
            error=error,
        )
        return _secured(HTMLResponse(content=content, status_code=status_code))

    _ACCOUNT_CHANNELS_CACHE = {"at": 0.0, "items": None}

    async def _collect_account_channels(client):
        out, seen = [], set()
        async for d in client.iter_dialogs(limit=500):
            key = str(getattr(d, "id", ""))
            if key in seen:
                continue
            seen.add(key)
            ent = d.entity
            title = (getattr(d, "name", "") or "").strip()
            username = getattr(ent, "username", None)
            typ = "channel"
            if getattr(ent, "megagroup", False):
                typ = "supergroup"
            elif getattr(d, "is_group", False):
                typ = "group"
            elif getattr(d, "is_bot", False):
                typ = "bot"
            elif getattr(d, "is_user", False):
                typ = "user"
            members = getattr(ent, "participants_count", None)
            try:
                members = int(members) if members else None
            except Exception:
                members = None
            ref = ("@" + username) if username else str(d.id)
            out.append({
                "id": d.id,
                "username": username or None,
                "title": title or str(d.id),
                "type": typ,
                "members": members,
                "ref": ref,
            })
        out.sort(key=lambda x: (x["title"] or "").lower())
        return out

    @router.get("/admin/api/account-channels")
    def admin_api_account_channels(request: Request):
        try:
            _require_auth(request)
        except LoginRequired:
            return JSONResponse({"error": "未登录"}, status_code=401)
        now = time.time()
        refresh = (request.query_params.get("refresh") or "") == "1"
        cached = _ACCOUNT_CHANNELS_CACHE.get("items")
        if not refresh and cached is not None and now - _ACCOUNT_CHANNELS_CACHE.get("at", 0) < 300:
            return JSONResponse(cached)
        items = []
        client_cb = getattr(server, "client_callback", None)
        client = client_cb() if client_cb else None
        loop = getattr(server, "loop", None)
        if client is not None and loop is not None:
            try:
                fut = asyncio.run_coroutine_threadsafe(_collect_account_channels(client), loop)
                items = fut.result(timeout=30)
            except Exception as exc:
                log.warning("拉取账号频道/群列表失败：%s", exc)
        if not items:
            try:
                db = server._db()
                rows = db.channel_health(limit=500) if (db and hasattr(db, "channel_health")) else []
                for row in rows:
                    items.append({
                        "id": None,
                        "username": None,
                        "title": row.get("channel") or row.get("channel_key") or "",
                        "type": "channel",
                        "members": None,
                        "ref": row.get("channel_key") or "",
                    })
            except Exception as exc:
                log.warning("降级读取图库频道列表失败：%s", exc)
        _ACCOUNT_CHANNELS_CACHE.update(at=now, items=items)
        return JSONResponse(items)

    # ── 无需认证 ──────────────────────────────────
    @router.get("/healthz")
    def healthz():
        status = server._health()
        healthy = bool(status.get("healthy"))
        content = {
            "status": "ok" if healthy else "error",
            "telegram": bool(status.get("telegram_connected")),
            "database": bool(status.get("database_ok")),
            "library": bool(status.get("library_writable")),
        }
        return _secured(
            JSONResponse(
                content=content,
                status_code=200 if healthy else 503,
            )
        )

    # ── 登录 / 登出 ────────────────────────────────
    @router.get("/admin/login")
    def admin_login_page(request: Request):
        try:
            _require_auth(request)
        except LoginRequired:
            return _secured(HTMLResponse(content=_login_page(), status_code=200))
        except HTTPException as exc:
            raise exc
        return _secured(RedirectResponse(url="/admin", status_code=303))

    # M-07：流式读取请求体并强制上限。先查 Content-Length（未声明或超限直接
    # 413），再按 chunk 累计、超限即断——避免未登录者用大 body 把 1GiB 容器
    # 先 OOM 再触发大小检查。登录表单很小，16KB 上限足够。
    _LOGIN_BODY_MAX = 16 * 1024

    async def _read_body_limited(request: Request, limit: int, label: str) -> bytes:
        declared = request.headers.get("content-length")
        if declared:
            try:
                if int(declared) > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"{label}过大（上限 {limit} 字节）。",
                    )
            except ValueError:
                pass  # 非法 Content-Length 交给流式累计兑底
        chunks = []
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit:
                raise HTTPException(
                    status_code=413,
                    detail=f"{label}过大（上限 {limit} 字节）。",
                )
            chunks.append(chunk)
        return b"".join(chunks)

    def _parse_form(body: bytes):
        # L-18：非 UTF-8 请求体以前直接抛 UnicodeDecodeError，登录路径没有任何捕获，
        # 页面收到 500。replace 后非法字节变成 U+FFFD，最多是认证失败或字段校验报错，
        # 两者都是用户看得懂的结果。
        return parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)

    @router.post("/admin/login")
    async def admin_login_submit(request: Request):
        # 登录失败锁定：与 Basic Auth 共用 AdminServer 的滑动窗口（5 次/5 分钟）
        ip = request.client.host if request.client else "unknown"
        if server._auth_blocked(ip):
            return _secured(JSONResponse(
                content={"error": "登录尝试过于频繁，请 5 分钟后再试。"},
                status_code=429,
                headers={"Retry-After": str(_LOGIN_LOCK_SECONDS)},
            ))
        # 不用 request.form()（需 python-multipart），改用手动解析 body，零依赖
        body = await _read_body_limited(request, _LOGIN_BODY_MAX, "登录表单")
        form = _parse_form(body) if body else {}
        username = form.get("username", [""])[0]
        password = form.get("password", [""])[0]
        try:
            header = "Basic " + base64.b64encode(
                ("%s:%s" % (username, password)).encode("utf-8")
            ).decode("ascii")
        except Exception:
            header = ""
        if server._authorized(header):
            server._clear_auth_failures(ip)
            response = _secured(RedirectResponse(url="/admin", status_code=303))
            response.set_cookie(
                SESSION_COOKIE,
                _make_session_token(server),
                max_age=SESSION_TTL,
                httponly=True,
                samesite="lax",
                secure=COOKIE_SECURE,
                path="/",
            )
            return response
        server._record_auth_failure(ip)
        return _login_response_with_error("用户名或密码错误，请重试。")

    @router.post("/admin/logout")
    async def admin_logout(request: Request):
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
        except Exception as error:
            # CSRF 校验失败：拒绝登出（防伪造请求强制登出他人），保留会话
            log.warning("登出请求 CSRF 校验失败")
            return _secured(RedirectResponse(url=f"/admin?error={quote(str(error))}", status_code=303))
        response = _secured(RedirectResponse(url="/", status_code=303))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    # ── 需认证路由 ────────────────────────────────
    # H-07：下列 GET 处理器体内均为同步调用（server._status()/_run_async 等），
    # 声明为同步 def 后由 FastAPI 线程池执行，不再阻塞 webapi 事件循环
    # （_run_async 的 future.result 最多等待 60s）。含 await 的处理器保持 async。
    @router.get("/api/status")
    def api_status(request: Request):
        try:
            _require_auth(request)
        except LoginRequired:
            return _secured(JSONResponse(content={"error": "需要登录"}, status_code=401))
        return _secured(JSONResponse(content=server._status()))

    @router.post("/admin/gpu/retry")
    async def admin_gpu_retry(request: Request):
        """Phase 1：重新探测 GPU（清空冷却 + 重建 Core + 立即重探），返回诊断字典。

        管理会话鉴权 + CSRF 校验 + 同源校验（Origin 存在时必须与 Host 一致）；
        探测走线程池，不阻塞事件循环。"""
        try:
            _require_auth(request)
        except LoginRequired:
            return _secured(JSONResponse(content={"error": "需要登录"}, status_code=401))
        origin = request.headers.get("origin", "")
        if origin:
            origin_host = urlsplit(origin).netloc
            if origin_host and origin_host != request.headers.get("host", ""):
                return _secured(JSONResponse(content={"error": "跨源请求被拒绝"}, status_code=403))
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
        except Exception as error:
            return _secured(JSONResponse(
                content={"error": str(error) or "CSRF 校验失败"}, status_code=403))
        from . import model_runtime
        diag = await asyncio.to_thread(model_runtime.reset_gpu_cooldown)
        return _secured(JSONResponse(content={"ok": True, "gpu": diag}))

    @router.get("/admin/categories")
    def admin_categories_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            channels = server._load_channels()
            query = parse_qs(str(request.url.query))
            message = ""
            error = ""
            if query.get("saved") == ["1"]:
                message = "配置已保存并应用。"
            elif query.get("restored") == ["1"]:
                message = "配置备份已恢复并应用。"
            elif query.get("error"):
                error = query.get("error")[0]
            html_text = render_categories_page(
                channels,
                _csrf(request),
                message=message,
                error=error,
                status=server._status(),
                backups=server._backup_names(),
            )
            return _secured(HTMLResponse(content=html_text))
        except Exception as error:
            log.exception("读取分类配置页失败")
            return _render_error(request, str(error))

    @router.get("/admin/stats")
    def admin_stats_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            html_text = render_stats_page(
                _csrf(request),
                status=server._status(),
            )
            return _secured(HTMLResponse(content=html_text))
        except Exception as error:
            log.exception("读取图库统计页失败")
            return _render_error(request, str(error))

    @router.get("/admin/export")
    def admin_export_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            db = server._db()
            cats = db.categories() if db else []
            total = int(sum((c["count"] or 0) for c in cats))
            html_text = render_export_page(
                _csrf(request),
                cats,
                total,
            )
            return _secured(HTMLResponse(content=html_text))
        except Exception as error:
            log.exception("读取数据导出页失败")
            return _render_error(request, str(error))

    @router.get("/admin/export/csv")
    async def admin_export_csv(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            db = server._db()

            def _build_csv():
                rows = db.export_rows() if db else []
                import io
                import csv as _csv
                buf = io.StringIO()
                writer = _csv.writer(buf)
                writer.writerow(["id", "category", "channel_key", "channel_title", "file_path", "width", "height", "size_bytes", "sha256", "phash", "tags", "favorite", "message_id", "message_date", "created_at"])
                for r in rows:
                    writer.writerow([
                        r["id"], r["category"], r["channel_key"], r["channel_title"],
                        r["file_path"], r["width"], r["height"], r["size_bytes"],
                        r["sha256"], r["phash"], r["tags"], r["favorite"],
                        r["message_id"], r["message_date"], r["created_at"],
                    ])
                return buf.getvalue()

            # 全表读取 + CSV 拼装在线程池执行，避免大库阻塞 webapi 事件循环
            content = "\ufeff" + (await asyncio.to_thread(_build_csv))
            return _secured(Response(
                content=content,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="tg_gallery.csv"'},
            ))
        except Exception as error:
            log.exception("导出 CSV 失败")
            return _render_error(request, str(error))

    @router.get("/admin/export/json")
    def admin_export_json(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            db = server._db()
            rows = db.export_rows() if db else []
            data = [dict(r) for r in rows]
            return _secured(JSONResponse(
                content=data,
                headers={"Content-Disposition": 'attachment; filename="tg_gallery.json"'},
            ))
        except Exception as error:
            log.exception("导出 JSON 失败")
            return _render_error(request, str(error))

    @router.get("/admin/api")
    def admin_api_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        query = parse_qs(str(request.url.query))
        message = ""
        error = ""
        if query.get("saved") == ["1"]:
            message = "API 密钥已保存并生效。"
        if query.get("error") == ["1"]:
            error = "保存失败，请重试。"
        elif query.get("error"):
            error = query.get("error")[0]
        html_text = render_api_page(
            _csrf(request),
            message=message,
            error=error,
        )
        return _secured(HTMLResponse(content=html_text, status_code=200))

    @router.get("/admin")
    def admin_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            query = parse_qs(str(request.url.query))
            message = ""
            error = ""
            if query.get("saved") == ["1"]:
                message = "配置已保存并应用。"
            elif query.get("restored") == ["1"]:
                message = "配置备份已恢复并应用。"
            elif query.get("error"):
                error = query.get("error")[0]
            action_msgs = {
                "test_notify": "测试通知已发送。",
                "daily_report": "日报已发送。",
                "resolve_channels": "已开始重新解析频道。",
                "retry_errors": "已开始重试最近失败任务。",
                "run_maintenance": "已开始执行数据库维护。",
                "rebuild_orphan_index": "已开始重建孤儿索引（后台执行）。",
                "rebuild_dhash": "已开始重建感知哈希索引（pHash+dHash，后台执行）。",
                "scan_similar": "已开始扫描相似图（后台执行）。",
                "run_cleanup": "已开始立即清理磁盘（后台执行）。",
            }
            action = query.get("action", [""])[0]
            if action in action_msgs:
                message = action_msgs[action]
            html_text = render_page(
                _csrf(request),
                message=message,
                error=error,
                status=server._status(),
                backups=server._backup_names(),
            )
            return _secured(HTMLResponse(content=html_text))
        except Exception as error:
            log.exception("读取管理页配置失败")
            return _render_error(request, str(error))

    # ── 共享 POST 处理函数 ────────────────────────
    async def _handle_post(request: Request):
        # M-07：上限在流式读取中强制（Content-Length 预检 + 累计截断），
        # 不再把整个 body 读进内存后才检查大小
        body = await _read_body_limited(request, MAX_BODY_BYTES, "表单")
        if not body:
            raise ValueError("请求内容为空。")
        return _parse_form(body)

    @router.post("/admin/save")
    async def admin_save(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            channels = parse_channel_form(form)
            server._save_channels(channels)
            return _secured(RedirectResponse(url="/admin/categories?saved=1", status_code=303))
        except Exception as error:
            log.exception("管理页保存操作失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(
                url=f"/admin/categories?error={_quote(str(error))}",
                status_code=303,
            ))

    @router.post("/action")
    @router.post("/admin/action")
    async def admin_action(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            action = form.get("action", [""])[0]
            # from=aiclassify：操作完成后回到 AI 分类页而不是控制台首页
            base = "/admin/ai-classify" if form.get("from", [""])[0] == "aiclassify" else "/admin"
            server._action(action)
            return _secured(RedirectResponse(url=f"{base}?action={action}", status_code=303))
        except Exception as error:
            log.exception("管理页操作失败")
            from urllib.parse import quote as _quote
            base = "/admin/ai-classify" if form.get("from", [""])[0] == "aiclassify" else "/admin"
            return _secured(RedirectResponse(url=f"{base}?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/tasks/cancel")
    async def admin_task_cancel(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = form.get("label", [""])[0]
            if label and server._request_cancel(label):
                return _secured(RedirectResponse(url="/admin?cancel=1", status_code=303))
            raise ValueError("任务不存在或已完成，无法取消。")
        except Exception as error:
            log.exception("后台任务取消失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin?error={_quote(str(error))}", status_code=303))

    @router.post("/restore")
    @router.post("/admin/restore")
    async def admin_restore(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            backup = form.get("backup", [""])[0]
            server._restore_backup(backup)
            return _secured(RedirectResponse(url="/admin?restored=1", status_code=303))
        except Exception as error:
            log.exception("管理页恢复操作失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin?error={_quote(str(error))}", status_code=303))

    @router.post("/api-key")
    @router.post("/admin/api-key")
    async def admin_api_key(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            api_key = form.get("api_key", [""])[0]
            server._save_public_api_key(api_key)
            return _secured(RedirectResponse(url="/admin/api?saved=1", status_code=303))
        except Exception as error:
            log.exception("保存公开 API 密钥失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/api?error={_quote(str(error))}", status_code=303))


    @router.get("/admin/tag-rules")
    def admin_tag_rules_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        query = parse_qs(str(request.url.query))
        message = ""
        error = ""
        if query.get("saved") == ["1"]:
            message = "规则已保存并生效（对新入库图片生效）。"
        if query.get("deleted") == ["1"]:
            message = "规则已删除。"
        if query.get("applied") == ["1"]:
            message = "已开始将规则应用到现有图库，可稍后在运行概览查看后台任务进度。"
        if query.get("error") == ["1"]:
            error = "操作失败，请检查输入后重试。"
        elif query.get("error"):
            error = query.get("error")[0]
        html_text = render_tag_rules_page(
            _csrf(request),
            server._load_tag_rules(),
            message=message,
            error=error,
        )
        return _secured(HTMLResponse(content=html_text))

    @router.post("/admin/tag-rules/add")
    async def admin_tag_rules_add(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            rules = server._load_tag_rules()
            rule = {k: (form.get(k, [""])[0]) for k in ("name", "category", "channel", "min_width", "max_width", "min_height", "max_height", "min_size_mb", "max_size_mb", "date_from", "date_to", "tags")}
            rule["enabled"] = form.get("enabled", ["1"])[0] == "1"
            if not (rule.get("tags") or "").strip():
                return _secured(RedirectResponse(url="/admin/tag-rules?error=1", status_code=303))
            rules.append(rule)
            server._save_tag_rules(rules)
            return _secured(RedirectResponse(url="/admin/tag-rules?saved=1", status_code=303))
        except Exception as error:
            log.exception("添加标签规则失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/tag-rules?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/tag-rules/save")
    async def admin_tag_rules_save(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            rules = server._load_tag_rules()
            try:
                idx = int(form.get("index", [""])[0])
            except (TypeError, ValueError):
                return _secured(RedirectResponse(url="/admin/tag-rules?error=1", status_code=303))
            if not 0 <= idx < len(rules):
                return _secured(RedirectResponse(url="/admin/tag-rules?error=1", status_code=303))
            rule = {k: (form.get(k, [""])[0]) for k in ("name", "category", "channel", "min_width", "max_width", "min_height", "max_height", "min_size_mb", "max_size_mb", "date_from", "date_to", "tags")}
            rule["enabled"] = form.get("enabled", ["1"])[0] == "1"
            rules[idx] = rule
            server._save_tag_rules(rules)
            return _secured(RedirectResponse(url="/admin/tag-rules?saved=1", status_code=303))
        except Exception as error:
            log.exception("保存标签规则失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/tag-rules?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/tag-rules/delete")
    async def admin_tag_rules_delete(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            rules = server._load_tag_rules()
            try:
                idx = int(form.get("index", [""])[0])
            except (TypeError, ValueError):
                return _secured(RedirectResponse(url="/admin/tag-rules?error=1", status_code=303))
            if 0 <= idx < len(rules):
                rules.pop(idx)
            server._save_tag_rules(rules)
            return _secured(RedirectResponse(url="/admin/tag-rules?deleted=1", status_code=303))
        except Exception as error:
            log.exception("删除标签规则失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/tag-rules?error={_quote(str(error))}", status_code=303))

    @router.get("/admin/ai-classify")
    def admin_ai_classify(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        query = request.query_params
        message = ""
        error = ""
        if query.get("saved") == "1":
            message = "AI 分类配置已保存，对之后入库的新图立即生效。"
            warn = query.get("warn")
            if warn:
                message = f"{message}注意：{warn}"
        if query.get("deleted") == "1":
            message = "标签已删除（已打该标签的图片不受影响）。"
        if query.get("started") == "1":
            message = "已开始全库 AI 分类，可稍后在运行概览查看后台任务进度。"
        if query.get("thresholds") == "1":
            message = "可靠阈值建议已应用；新入库图片将使用新阈值。"
        action_msgs = {
            "ai_classify": "已开始全库 AI 分类，可稍后在运行概览查看后台任务进度。",
            "rebuild_embeddings": "已开始重建标签向量（后台执行）。",
            "reset_ai_classify": "已提交删除分类数据并重新识别（后台执行）。",
        }
        action = query.get("action", "")
        if action in action_msgs:
            message = action_msgs[action]
        if query.get("error") == "1":
            error = "操作失败，请检查输入后重试。"
        elif query.get("error"):
            error = query.get("error")
        validation_data = _ai_validation.load(server.data_dir)
        ai_cfg = server._load_ai_classify()
        html_text = render_ai_classify_page(
            _csrf(request),
            ai_cfg,
            ai_result=(server._status() or {}).get("ai_classify") or {},
            validation=_ai_validation.summary(validation_data, ai_cfg),
            validation_item=_ai_validation.next_item(validation_data, query.get("label", ""), int(query.get("after", "0") or 0)),
            validation_label=query.get("label", ""),
            evaluation=dict(_ai_validation.EVAL_STATE),
            metrics24=_ai_metrics.summary(server.data_dir),
            redis_status=_redis.status(),
            inference_backend=(server._status() or {}).get('inference_backend'),
            message=message,
            error=error,
        )
        return _secured(HTMLResponse(content=html_text))

    @router.post("/admin/ai-classify/test")
    async def admin_ai_classify_test(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            image_id = int((form.get("image_id") or ["0"])[0])
            db = server.db_callback()
            row = db.get_image_full(image_id) if db else None
            if not row:
                raise ValueError("图片 ID 不存在。")
            from pathlib import Path
            path = Path(server.data_dir) / "library" / str(row.get("file_path") or "")
            if not path.is_file():
                raise ValueError("图片文件不存在。")
            cfg = server._load_ai_classify()
            result = await asyncio.to_thread(_ai.clip_analyze, path, cfg)
            result["image_id"] = image_id
            data = _ai_validation.load(server.data_dir)
            return _secured(HTMLResponse(content=render_ai_classify_page(
                _csrf(request), cfg, ai_result=(server._status() or {}).get("ai_classify") or {},
                test_result=result, validation=_ai_validation.summary(data),
                validation_item=_ai_validation.next_item(data), evaluation=dict(_ai_validation.EVAL_STATE),
                metrics24=_ai_metrics.summary(server.data_dir),
                redis_status=_redis.status(),
                inference_backend=(server._status() or {}).get('inference_backend'),
            )))
        except Exception as error:
            log.exception("单图 AI 诊断失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={_quote(str(error))}", status_code=303))

    @router.get("/admin/ai-classify/validation/fragment")
    def admin_ai_validation_fragment(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            label = request.query_params.get("label", "")
            after = int(request.query_params.get("after", "0") or 0)
            return _render_validation_fragment(label, after, request=request)
        except Exception as error:
            log.exception("刷新 AI 人工验证区失败")
            return _render_validation_fragment(error=str(error), status_code=400, request=request)

    @router.post("/admin/ai-classify/validation/generate")
    async def admin_ai_validation_generate(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request); _check_csrf(form, request)
            label = (form.get("label") or [""])[0]
            current = _ai_validation.summary(_ai_validation.load(server.data_dir))
            if int(current.get("pending") or 0):
                raise ValueError("请先完成当前待复核样本，再生成下一轮候选。")
            generation = current.get("generation") or {}
            if generation.get("running"):
                raise ValueError("分层候选正在生成，请稍候。")
            server._action("ai_validation_generate", label)
            if _wants_validation_fragment(request):
                return _render_validation_fragment(label, message="已开始在后台生成分层候选。", request=request)
            return _secured(RedirectResponse(url="/admin/ai-classify?generating=1#ai-validation", status_code=303))
        except Exception as error:
            log.exception("生成 AI 验证候选失败")
            if _wants_validation_fragment(request):
                return _render_validation_fragment(error=str(error), status_code=400, request=request)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/review")
    async def admin_ai_validation_review(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request); _check_csrf(form, request)
            label = (form.get("label") or [""])[0]
            filter_label = (form.get("filter_label") or [label])[0]
            image_id = int((form.get("image_id") or ["0"])[0])
            expected = (form.get("expected") or ["0"])[0] == "1"
            _ai_validation.review(server.data_dir, label, image_id, expected)
            if _wants_validation_fragment(request):
                return _render_validation_fragment(filter_label, image_id, message="复核结果已保存。", request=request)
            from urllib.parse import quote
            return _secured(RedirectResponse(url="/admin/ai-classify?label=" + quote(filter_label) + "#ai-validation", status_code=303))
        except Exception as error:
            log.exception("保存 AI 人工复核失败")
            if _wants_validation_fragment(request):
                return _render_validation_fragment(error=str(error), status_code=400, request=request)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/validation/reset")
    async def admin_ai_validation_reset(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request); _check_csrf(form, request)
            server._action("ai_validation_reset")
            if _wants_validation_fragment(request):
                return _render_validation_fragment(message="验证集已重置，已从第一轮重新生成候选。", request=request)
            return _secured(RedirectResponse(url="/admin/ai-classify?reset=1#ai-validation", status_code=303))
        except Exception as error:
            log.exception("重置验证集失败")
            if _wants_validation_fragment(request):
                return _render_validation_fragment(error=str(error), status_code=400, request=request)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/validation/evaluate")
    async def admin_ai_validation_evaluate(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request); _check_csrf(form, request)
            _ai_validation.EVAL_STATE["force_rescore"] = bool((form.get("force") or [""])[0] == "1")
            server._action("ai_validation_evaluate")
            return _secured(RedirectResponse(url="/admin/ai-classify", status_code=303))
        except Exception as error:
            log.exception("启动 AI 验证评估失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/ai-classify/validation/apply-thresholds")
    async def admin_ai_validation_apply_thresholds(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request); _check_csrf(form, request)
            validation = _ai_validation.summary(_ai_validation.load(server.data_dir), server._load_ai_classify())
            thresholds = {
                str(row.get("label") or ""): float(row.get("suggested_threshold"))
                for row in (validation.get("metrics") or [])
                if row.get("recommendation") == "apply" and row.get("suggested_threshold") is not None
            }
            server._apply_ai_thresholds(thresholds)
            return _secured(RedirectResponse(url="/admin/ai-classify?thresholds=1", status_code=303))
        except Exception as error:
            log.exception("应用 AI 阈值建议失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/ai-classify/save")
    async def admin_ai_classify_save(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            warns = []
            server._save_ai_classify(form, warns)
            # L-26：非法阈值以前静默丢弃，页面只显示「已保存」。现在把被忽略的行
            # 一起带回成功提示，用户知道哪些值没写进去。
            url = "/admin/ai-classify?saved=1#labels"
            if warns:
                url = f"/admin/ai-classify?saved=1&warn={quote('；'.join(warns))}#labels"
            return _secured(RedirectResponse(url=url, status_code=303))
        except Exception as error:
            log.exception("保存 AI 分类配置失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/ai-label/delete")
    async def admin_ai_label_delete(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = form.get("label", [""])[0]
            server._delete_ai_label(label)
            return _secured(RedirectResponse(url="/admin/ai-classify?deleted=1#labels", status_code=303))
        except Exception as error:
            log.exception("删除 AI 分类标签失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/tag-rules/apply")
    async def admin_tag_rules_apply(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("apply_tag_rules")
            return _secured(RedirectResponse(url="/admin/tag-rules?applied=1", status_code=303))
        except Exception as error:
            log.exception("应用标签规则失败")
            from urllib.parse import quote as _quote
            return _secured(RedirectResponse(url=f"/admin/tag-rules?error={_quote(str(error))}", status_code=303))

    @router.post("/admin/cleanup")
    async def admin_cleanup_save(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._save_cleanup(form)
            return _secured(RedirectResponse(url="/admin/junk?cleanup_saved=1#disk-cleanup", status_code=303))
        except Exception as error:
            log.exception("保存磁盘清理配置失败")
            from urllib.parse import urlencode
            return _secured(RedirectResponse(url="/admin/junk?" + urlencode({"cleanup_error": str(error)}) + "#disk-cleanup", status_code=303))

    @router.post("/admin/cleanup/run")
    async def admin_cleanup_run(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("run_cleanup")
            return _secured(RedirectResponse(url="/admin/junk?cleanup_started=1#disk-cleanup", status_code=303))
        except Exception as error:
            log.exception("立即清理失败")
            from urllib.parse import urlencode
            return _secured(RedirectResponse(url="/admin/junk?" + urlencode({"cleanup_error": str(error)}) + "#disk-cleanup", status_code=303))


    # ── 图库检测（OCR 截屏/广告识别）────────────────
    def _junk_pending_items(scan_data):
        """待确认垃圾图列表：主库 junk_review 权威，历史 JSON 兜底（页面首屏与 AJAX 轮询共用同一数据源）。"""
        from urllib.parse import quote as _quote
        items = []
        _jdb = server.db_callback() if server.db_callback else None
        _db_rows = []
        if _jdb is not None:
            try:
                _db_rows = _jdb.junk_review_pending()
            except Exception:
                _db_rows = []
        if _db_rows:
            for r in _db_rows:
                rel = str(r["file_path"] or "")
                items.append({
                    "id": int(r["id"]),
                    "rel": rel,
                    "boxes": int(r["boxes"] or 0),
                    "ratio": float(r["ratio"] or 0),
                    "texts": [str(t) for t in (r["texts"] or "").split(",") if str(t)][:8],
                    "reason": (str(r["reason"]) if "reason" in r.keys() else ""),
                    "thumb": "/images/" + _quote(rel, safe="/"),
                })
            return items
        for it in (scan_data.get("items") or []):
            if it.get("status") in ("deleted", "kept"):
                continue
            rel = str(it.get("file_path") or "")
            items.append({
                "id": int(it.get("id") or 0),
                "rel": rel,
                "boxes": int(it.get("boxes") or 0),
                "ratio": float(it.get("ratio") or 0),
                "texts": [str(t) for t in (it.get("texts") or [])[:8]],
                "reason": str(it.get("reason") or ""),
                "thumb": "/images/" + _quote(rel, safe="/"),
            })
        return items

    @router.get("/admin/junk")
    async def admin_junk_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            query = parse_qs(str(request.url.query))
            message = ""
            error = ""
            if query.get("started") == ["1"]:
                message = "已开始全库垃圾图扫描，页面会自动刷新显示进度。"
            if query.get("deleted") == ["1"]:
                message = "已将选中的垃圾图移入回收站，7 天内可恢复。"
            if query.get("stopped") == ["1"]:
                message = "已停止扫描。"
            if query.get("error") == ["1"]:
                error = "操作失败，请检查输入后重试。"
            elif query.get("error"):
                error = query["error"][0]
            if query.get("cleanup_saved") == ["1"]:
                message = "磁盘自动清理配置已保存。"
            if query.get("cleanup_started") == ["1"]:
                message = "已提交磁盘清理任务，在后台执行。"
            if query.get("cleanup_error"):
                error = query["cleanup_error"][0]
            # M-17：_status()（TTL 未命中时同步等主循环最长 60s）与 junk_scan.json
            # 整份解析等同步 IO 挪进线程池，不在 webapi 事件循环上执行
            def _collect():
                scan_data = _junk.load_scan(server.data_dir)
                junk_log, junk_log_total = _junk.junk_log_view(server.data_dir)
                return {
                    "cleanup": server._load_cleanup(),
                    "status": server._status(),
                    "scan_data": scan_data,
                    "junk_log": junk_log,
                    "junk_log_total": junk_log_total,
                    "deleted_count": _junk.junk_deleted_count(server.data_dir),
                    "kept_count": _junk.scan_counts(server.data_dir)["kept"],
                }
            _sync = await asyncio.to_thread(_collect)
            html_text = render_junk_page(
                _csrf(request),
                cleanup=_sync["cleanup"],
                status=_sync["status"],
                scan_state=_junk.SCAN_STATE,
                scan_data=_sync["scan_data"],
                junk_log=_sync["junk_log"],
                junk_log_total=_sync["junk_log_total"],
                deleted_count=_sync["deleted_count"],
                db_total=(await asyncio.to_thread(
                    lambda: server.db_callback().count_active_images() if server.db_callback else 0
                )),
                kept_count=_sync["kept_count"],
                unscanned=(await asyncio.to_thread(
                    lambda: server.db_callback().unscanned_count() if server.db_callback else 0
                )),
                pending_items=_junk_pending_items(_sync["scan_data"]),
                message=message,
                error=error,
            )
            return _secured(HTMLResponse(content=html_text))
        except Exception as exc:
            log.exception("读取图库检测页失败")
            return _render_error(request, str(exc))

    @router.post("/admin/library/action")
    async def admin_library_action(request: Request):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            action = form.get('action', [''])[0]
            if action not in ('scan_similar', 'rebuild_dhash'):
                raise ValueError('不支持的检测操作')
            server._action(action)
            return _secured(JSONResponse({'ok': True}))
        except Exception as exc:
            return _secured(JSONResponse({'ok': False, 'error': str(exc)},status_code=400))

    @router.post("/admin/junk/scan")
    async def admin_junk_scan(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        is_fetch = request.headers.get("x-requested-with") == "fetch"
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_scan")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": True}))
            return _secured(RedirectResponse(url="/admin/junk?started=1", status_code=303))
        except Exception as exc:
            log.exception("触发垃圾图扫描失败")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": False, "error": str(exc)}))
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/stop")
    async def admin_junk_stop(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        is_fetch = request.headers.get("x-requested-with") == "fetch"
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_stop")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": True}))
            return _secured(RedirectResponse(url="/admin/junk?stopped=1", status_code=303))
        except Exception as exc:
            log.exception("停止垃圾图扫描失败")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": False, "error": str(exc)}))
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/delete")
    async def admin_junk_delete(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        is_fetch = request.headers.get("x-requested-with") == "fetch"
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            raw_ids = form.get("ids", [])
            ids = []
            for v in raw_ids:
                for part in str(v).split(","):
                    part = part.strip()
                    if part.isdigit():
                        ids.append(int(part))
            ids = list(dict.fromkeys(ids))
            if not ids:
                raise ValueError("未选择任何图片。")
            ok, failed = await asyncio.to_thread(
                _junk.delete_junk_items,
                server.db_callback() if server.db_callback else None,
                None,
                server.data_dir,
                ids,
                log=log,
                notifier=None,
            )
            if failed:
                raise RuntimeError("部分删除失败：%s" % str(failed[:5]))
            if is_fetch:
                return _secured(JSONResponse(content={"ok": True, "deleted": ids}))
            return _secured(RedirectResponse(url="/admin/junk?deleted=1", status_code=303))
        except Exception as exc:
            log.exception("删除垃圾图失败")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": False, "error": str(exc)}))
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/complete")
    async def admin_junk_complete(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        is_fetch = request.headers.get("x-requested-with") == "fetch"
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_complete")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": True}))
            return _secured(RedirectResponse(url="/admin/junk?completed=1", status_code=303))
        except Exception as exc:
            log.exception("归档垃圾图批次失败")
            if is_fetch:
                return _secured(JSONResponse(content={"ok": False, "error": str(exc)}))
            return _error_redirect("/admin/junk", exc)

    @router.get("/admin/similar.js")
    def admin_similar_script(request: Request):
        from pathlib import Path
        return _secured(Response((Path(__file__).parent / 'static' / 'similar.js').read_text(encoding='utf-8-sig'), media_type='application/javascript'))

    @router.get("/admin/similar")
    def admin_similar(request: Request):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        from pathlib import Path
        # M2：模板内静态资产 URL 重写为内容 hash 版本（每次服务时执行，开销 <1ms）
        # M27：`<!--UI_NAV-->` 占位换成本页 active 的主导航片段
        return _secured(HTMLResponse(inject_static_nav(_static_apply(
            (Path(__file__).parent / 'static' / 'similar.html').read_text(encoding='utf-8')), '/admin/similar')))

    @router.get("/admin/similar/list")
    async def admin_similar_list(request: Request):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        from . import similar_review as review
        db = server.db_callback()
        def listing():
            result = {}
            for kind in ('candidates', 'trash'):
                items = review.list_items(server.data_dir, kind)
                # 一趟 IN 查询批量取整行，替代逐项 get_image_full N+1
                id_keys = [
                    (idx, key, item[key])
                    for idx, item in enumerate(items)
                    for key in ('drop_id', 'keep_id', 'image_id')
                    if key in item
                ]
                rows = db.get_images_full([i[2] for i in id_keys]) if (id_keys and db) else {}
                for idx, key, image_id in id_keys:
                    row = rows.get(image_id)
                    items[idx][key + '_info'] = {
                        k: row.get(k) for k in ('width','height','size_bytes','favorite','status')
                    } if row else {}
                result[kind] = items
            return result
        return _secured(JSONResponse(await asyncio.to_thread(listing)))

    @router.get("/admin/similar/image/{image_id}")
    def admin_similar_image(request: Request, image_id: int):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        from . import similar_review as review
        from fastapi.responses import FileResponse
        row = server.db_callback().get_image_full(image_id)
        if not row:
            raise HTTPException(404)
        original, recycled = review.paths(_junk._RUNTIME['library_dir'],server.data_dir,image_id,row['file_path'])
        path = recycled if row['status'] == 'trashed' else original
        if not path.is_file():
            raise HTTPException(404)
        return _secured(FileResponse(path))

    @router.post("/admin/similar/decide")
    async def admin_similar_decide(request: Request):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            from . import similar_review as review
            action = form.get('action', [''])[0]
            if action == 'purge-all':
                # 清空回收站：purge_all 仅彻底删除 state='trashed' 的行，
                # moving/restoring 与单张失败一律跳过并在结果里计数。
                result = await asyncio.to_thread(review.purge_all, server.db_callback(),
                    _junk._RUNTIME['library_dir'], server.data_dir)
                log.info("回收站 purge-all：删除 %d 张，释放 %d 字节，跳过 %d 张",
                         result['purged'], result['freed_bytes'], result['skipped'])
                return _secured(JSONResponse(dict(
                    ok=True, done=[], purged=result['purged'],
                    freed_bytes=result['freed_bytes'], skipped=result['skipped'],
                    error='；'.join(result['errors']))))
            ids = list(dict.fromkeys(int(v) for v in form.get('ids', [])))
            if not ids or len(ids) > 100:
                raise ValueError('每次请选择 1 至 100 张图片')
            done, errors = [], []
            totals = {'purged': 0, 'freed_bytes': 0, 'skipped': 0}
            for image_id in ids:
                try:
                    if action == 'purge':
                        result = await asyncio.to_thread(review.purge, server.db_callback(),
                            _junk._RUNTIME['library_dir'], server.data_dir, image_id)
                        for key, value in result.items():
                            if key in totals:
                                totals[key] += value
                        if result['purged']:
                            done.append(image_id)
                        else:
                            errors.append(f"#{image_id}: 已跳过（{result['reason']}）")
                    else:
                        await asyncio.to_thread(review.decide, server.db_callback(),
                            _junk._RUNTIME['library_dir'], server.data_dir, image_id, action)
                        done.append(image_id)
                except Exception as exc:
                    errors.append(f"#{image_id}: {exc}")
            payload = dict(ok=not errors, done=done, error='；'.join(errors))
            if action == 'purge':
                payload.update(totals)
            return _secured(JSONResponse(payload))
        except Exception as exc:
            return _secured(JSONResponse(dict(ok=False,error=str(exc)),status_code=400))

    @router.get("/admin/trash")
    def admin_trash(request: Request):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        from pathlib import Path
        return _secured(HTMLResponse(inject_static_nav(_static_apply(
            (Path(__file__).parent / 'static' / 'trash.html').read_text(encoding='utf-8')), '/admin/trash')))

    @router.get("/admin/trash/list")
    async def admin_trash_list(request: Request, limit: int = 0, offset: int = 0):
        auth = _auth_or_login(request)
        if auth is not None:
            return auth
        from . import similar_review as review
        db = server.db_callback()
        # M17：分页返回。默认页大小取 review.TRASH_PAGE_SIZE，上限 200 挡住
        # `?limit=999999`（那等于把整站 DOM 拉回来）；offset 负数按 0 算，
        # 负数 LIMIT 在 SQLite 里是「不限」，不能透传。
        page_size = max(1, min(int(limit) or review.TRASH_PAGE_SIZE, 200))
        start = max(0, int(offset))

        def listing():
            items = review.list_items(server.data_dir, 'trash', limit=page_size, offset=start)
            rows = db.get_images_full([item['image_id'] for item in items]) if (items and db) else {}
            for item in items:
                row = rows.get(item['image_id'])
                item['image_id_info'] = {
                    k: row.get(k) for k in ('width', 'height', 'size_bytes', 'favorite', 'status',
                                            'file_path', 'category', 'channel_title')
                } if row else {}
            # 顶部「当前 N 张 · 占用约 X」统计全表，不能只算当前页
            total, total_bytes = review.trash_totals(server.data_dir)
            return {'items': items, 'total': total, 'total_bytes': total_bytes,
                    'limit': page_size, 'offset': start,
                    'has_more': start + len(items) < total,
                    'retain_days': review.RETAIN_DAYS}
        return _secured(JSONResponse(await asyncio.to_thread(listing)))

    @router.get("/admin/csrf")
    def admin_csrf(request: Request):
        """返回当前 csrf token（前端 AJAX 提交前动态获取，避免长驻页面/容器重启后 token 过期）。"""
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        return _secured(JSONResponse(content={"csrf": _csrf(request)}))

    @router.get("/admin/junk/list")
    async def admin_junk_list(request: Request):
        """疑似垃圾图列表 + 扫描状态 + 删除日志（供页面 AJAX 局部刷新）。"""
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        # M-17：这是扫描期间的 AJAX 轮询接口——junk_scan.json 整份解析、
        # 删除日志全量读取等同步 IO 全部挪进线程池，不再阻塞 webapi 事件循环
        def _collect():
            scan_data = _junk.load_scan(server.data_dir)
            return (
                _junk_pending_items(scan_data),
                _junk.progress_state(_junk.SCAN_STATE, scan_data),
                _junk.junk_log_view(server.data_dir),
                _junk.scan_counts(server.data_dir),
                _junk.junk_deleted_count(server.data_dir),
            )
        items, st, junk_log_view, _counts, _deleted = await asyncio.to_thread(_collect)
        log_lines, log_total = junk_log_view
        total = int(st.get("total") or 0)
        scanned = int(st.get("scanned") or 0)
        # 图库当前实际总数（实时 DB 统计，避免扫描启动快照与删除后不一致）
        db_total = 0
        try:
            _dbc = server.db_callback() if server.db_callback else None
            if _dbc is not None:
                db_total = int((await asyncio.to_thread(_dbc.count_active_images)) or 0)
        except Exception:
            pass
        pct = min(100, (scanned * 100 // total) if total else 0)
        _unscanned = 0
        try:
            _dbc2 = server.db_callback() if server.db_callback else None
            if _dbc2 is not None:
                _unscanned = int((await asyncio.to_thread(_dbc2.unscanned_count)) or 0)
        except Exception:
            pass
        return _secured(JSONResponse(content={
            "items": items,
            "pending_count": len(items),
            "kept_count": _counts["kept"],
            "deleted_count": _deleted,
            "unscanned": _unscanned,
            "log": log_lines,
            "log_limit": _junk.LOG_LIMIT,
            "log_total": log_total,
            "running": bool(st.get("running")),
            "cancelled": bool(st.get("cancelled")),
            "scanned": scanned,
            "total": total,
            "library_total": db_total,
            "scan_total": total,
            "pct": pct,
            "found": int(st.get("found") or 0),
            "started": st.get("started") or "",
            "finished": st.get("finished") or "",
            "error": st.get("error") or "",
        }))

    return router
