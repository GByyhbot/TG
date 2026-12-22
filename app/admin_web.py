"""管理台路由层（批次 2~6：Vue 3 + Vite 单页应用接管）。

重构前 `app/admin_web.py`（1,455 行）在 f-string 里拼 9 页 HTML；批次 2 起控制台
9 页与两个登录页全部由 `frontend/` 的 Vue 应用接管，本模块只保留三件事：

  1. **认证门禁与页面壳**（双壳）：页面 GET 请求未登录返回 200 + 登录壳
     （`data-auth="anonymous"`，无会话 Cookie、无业务数据、`private, no-store`），
     已登录返回 200 + 应用壳（`data-auth="session"`）；业务数据由 SPA 调 JSON 接口。
  2. **既有 JSON 端点**（URL 不变、业务逻辑不变）：`/api/status`、
     `/admin/csrf`、`/admin/junk/list`、`/admin/similar/*`、`/admin/trash/list`、
     `/admin/gpu/retry`、`/admin/api/account-channels` 等。
  3. **新增 JSON 读端点**（视图层原注入模板的数据改为 JSON 下发）：
     `/admin/session`、`/admin/api/dashboard`、`/admin/api/channels`、
     `/admin/api/export`、`/admin/api/public-key`、`/admin/api/cleanup`、
     `/admin/api/ai-classify`、`/admin/api/junk`。

CSRF 口径、Cookie 属性、429 锁定与旧表单 POST + 303 行为全部保持不变：
写操作只认 `application/x-www-form-urlencoded` 字段 `csrf`；带
`X-Requested-With: fetch` / `Accept: application/json` 的写请求返回 JSON（双模）。

契约文档：docs/frontend-admin-contract.md
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import logging
import os
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from .admin import MAX_BODY_BYTES, parse_channel_form
from .admin_json import parse_ids as _parse_ids, wants_json as _wants_json
from . import junk_detect as _junk
from . import ai_classify as _ai
from . import ai_validation as _ai_validation
from . import ai_metrics as _ai_metrics
from . import redis_conn as _redis
from .common import SESSION_COOKIE

log = logging.getLogger("admin_web")

SESSION_TTL = 7 * 24 * 3600  # 7 天
# M-09（批次 5 部分）：Secure 由环境变量开，默认关。NAS 上多数是纯 HTTP 直连，
# 写死 secure=True 会让所有人立刻登不上；有 TLS/反代时置 TG_COOKIE_SECURE=1。
COOKIE_SECURE = str(os.getenv("TG_COOKIE_SECURE", "")).strip().lower() in ("1", "true", "yes")

# ── 登录失败锁定（与 AdminServer._auth_blocked 同一套滑动窗口：5 次/5 分钟）──
_LOGIN_LOCK_SECONDS = 300
_LOGIN_BODY_MAX = 16 * 1024

# 管理台页面壳的响应头（与旧 SECURITY_HEADERS 逐字一致：script-src 只有 'self'）。
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
}

# ── 页面壳（Vite 产物） ──────────────────────────────


def _frontend_dist_dir() -> str:
    """与 app/webapi.py 同一口径：TG_FRONTEND_DIST > repo/dist > repo/frontend/dist。"""
    env = os.environ.get("TG_FRONTEND_DIST")
    if env:
        return env
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for candidate in (os.path.join(root, "dist"), os.path.join(root, "frontend", "dist")):
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(root, "dist")


ADMIN_DIST_DIR = _frontend_dist_dir()

# 控制台 9 页 + 登录页共用一份壳（按请求的认证态改写 data-auth）。
# /tg/login 的 tg-login.html 由 webapi.py 的页面路由直接经 _serve_dist_html 提供，不归这里。
_ADMIN_SHELL = "admin.html"


class LoginRequired(Exception):
    """页面未登录，应渲染登录壳。"""


def _secured(response):
    """为响应附加安全头（任何 FastAPI 版本可用）。必须返回 response（历史实现漏写 return）。"""
    try:
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
    except Exception:
        pass  # 安全头是增强项，失败不影响功能
    return response


def _auth_shell(markup: str, *, authenticated: bool) -> HTMLResponse:
    """按认证态决定壳的 data-auth 属性（前端据此决定首屏：登录卡片 or 应用壳）。"""
    state = "session" if authenticated else "anonymous"
    if 'data-auth="' in markup:
        import re as _re

        markup = _re.sub(r'data-auth="[^"]*"', 'data-auth="%s"' % state, markup, count=1)
    else:
        markup = markup.replace("<body", '<body data-auth="%s"' % state, 1)
    return _secured(HTMLResponse(content=markup, status_code=200))


def _read_shell(name: str) -> str:
    path = os.path.join(ADMIN_DIST_DIR, name)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        log.error("前端产物缺失：%s（先执行 frontend/ 的 npm run build）", path)
        raise HTTPException(
            status_code=503,
            detail="前端资源尚未构建（缺少 dist/%s）" % name,
        ) from None


def _admin_login_shell() -> HTMLResponse:
    """未登录时的页面壳：200 + 登录壳（无会话 Cookie、无业务数据、no-store）。"""
    return _auth_shell(_read_shell(_ADMIN_SHELL), authenticated=False)


def _admin_app_shell() -> HTMLResponse:
    """已登录时的页面壳：200 + 应用壳。"""
    return _auth_shell(_read_shell(_ADMIN_SHELL), authenticated=True)


def build_admin_router(server):
    """基于 AdminServer 实例创建 FastAPI APIRouter。"""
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
        # 无凭证访问（页面打开 / 状态轮询 / 过期会话 cookie）不计数，
        # 否则会话过期后一个开着的管理页签会在数分钟内把该 IP 锁死 5 分钟
        if auth:
            server._record_auth_failure(address)
        raise LoginRequired()

    def _auth_or_login(request: Request):
        """页面类端点：认证通过返回 None；否则返回登录壳（200）。"""
        try:
            _require_auth(request)
            return None
        except LoginRequired:
            return _admin_login_shell()

    def _login_required_json(request: Request):
        """JSON 端点/JSON 写请求的未登录出口：401 + {error}。"""
        try:
            _require_auth(request)
            return None
        except LoginRequired:
            return _secured(JSONResponse({"error": "需要登录"}, status_code=401))

    def _csrf(request: Request) -> str:
        """当前会话的 CSRF 令牌（M-09）：cookie 优先，其次是显式 Basic 头。

        两条路径都是「攻击者跨站发得出、但读不到」的材料，所以令牌既绑定会话又不需要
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

    def _json_ok(payload: dict | None = None, status_code: int = 200):
        data = {"ok": True}
        if payload:
            data.update(payload)
        return _secured(JSONResponse(content=data, status_code=status_code))

    def _json_error(error, status_code: int = 400):
        return _secured(JSONResponse(
            content={"ok": False, "error": str(error)}, status_code=status_code))

    # ── 请求体读取（限长） ────────────────────────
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
        # L-18：非法字节变成 U+FFFD，最多是认证失败或字段校验报错
        return parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)

    async def _handle_post(request: Request):
        """读取并解析 urlencoded 表单（M-07 限长）。"""
        body = await _read_body_limited(request, MAX_BODY_BYTES, "表单")
        if not body:
            raise ValueError("请求内容为空。")
        return _parse_form(body)

    def _error_redirect(path: str, error: Exception | str, fragment: str = ""):
        """表单失败后回到原页面（旧非 JSON 路径的 303 语义）。"""
        separator = "&" if "?" in path else "?"
        location = f"{path}{separator}{urlencode({'error': str(error)})}"
        if fragment:
            location += "#" + fragment.lstrip("#")
        return _secured(RedirectResponse(url=location, status_code=303))

    def _make_session_token(srv):
        from .common import make_session_token as _shared_make
        return _shared_make(srv.username, SESSION_TTL)

    def _verify_session_token(srv, token):
        from .common import verify_session_token as _shared_verify
        return _shared_verify(token)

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
            if getattr(d, "megagroup", False):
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
            return _admin_login_shell()
        except HTTPException as exc:
            raise exc
        return _secured(RedirectResponse(url="/admin", status_code=303))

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
            json_mode = _wants_json(request)
            response = _secured(
                JSONResponse({"ok": True, "redirect": "/admin"}, status_code=200)
                if json_mode
                else RedirectResponse(url="/admin", status_code=303)
            )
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
        # 失败：200 + 错误文案（旧行为与 JSON 行为同一份）
        return _secured(JSONResponse(
            content={"ok": False, "error": "用户名或密码错误，请重试。"}, status_code=200))

    @router.post("/admin/logout")
    async def admin_logout(request: Request):
        json_mode = _wants_json(request)
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
        except Exception as error:
            # CSRF 校验失败：拒绝登出（防伪造请求强制登出他人），保留会话
            log.warning("登出请求 CSRF 校验失败")
            if json_mode:
                return _json_error(error, 403)
            return _secured(RedirectResponse(url=f"/admin?error={quote(str(error))}", status_code=303))
        response = _json_ok({"redirect": "/"}) if json_mode else _secured(
            RedirectResponse(url="/", status_code=303))
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    # ── 需认证路由 ────────────────────────────────
    # H-07：下列 GET 处理器体内均为同步调用（server._status()/_run_async 等），
    # 声明为同步 def 后由 FastAPI 线程池执行，不再阻塞 webapi 事件循环。
    @router.get("/api/status")
    def api_status(request: Request):
        try:
            _require_auth(request)
        except LoginRequired:
            return _secured(JSONResponse(content={"error": "需要登录"}, status_code=401))
        return _secured(JSONResponse(content=server._status()))

    @router.get("/admin/session")
    def admin_session(request: Request):
        """SPA 启动探针：登录态 + 版本 + 本会话 CSRF（未登录 401，不泄漏任何数据）。"""
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        from .version import build_info
        return _secured(JSONResponse(content={
            "authenticated": True,
            "version": str((build_info() or {}).get("release") or ""),
            "csrf": _csrf(request),
        }))

    @router.get("/admin/csrf")
    def admin_csrf(request: Request):
        """返回当前 csrf token（前端提交前动态获取，避免长驻页面/容器重启后 token 过期）。"""
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        return _secured(JSONResponse(content={"csrf": _csrf(request)}))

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

    @router.get("/admin/api/account-channels")
    def admin_api_account_channels(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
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

    # ── 页面壳路由（9 个控制台页面 + 登录页保持同一份 SPA 壳） ──
    @router.get("/admin")
    @router.get("/admin/categories")
    @router.get("/admin/stats")
    @router.get("/admin/export")
    @router.get("/admin/api")
    @router.get("/admin/ai-classify")
    @router.get("/admin/junk")
    @router.get("/admin/similar")
    @router.get("/admin/trash")
    def admin_page(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        return _admin_app_shell()

    # ── JSON 读端点（视图层注入数据改 JSON 下发） ──
    @router.get("/admin/api/dashboard")
    def admin_api_dashboard(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        return _secured(JSONResponse(content={
            "status": server._status(),
            "backups": server._backup_names(),
            "csrf": _csrf(request),
        }))

    @router.get("/admin/api/channels")
    def admin_api_channels(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        status = server._status() or {}
        counts = {
            str(item.get("category")): int(item.get("count", 0) or 0)
            for item in (status.get("category_rows") or [])
        }
        return _secured(JSONResponse(content={
            "channels": server._load_channels(),
            "backups": server._backup_names(),
            "counts": counts,
        }))

    @router.get("/admin/api/export")
    def admin_api_export(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        db = server._db()
        cats = db.categories() if db else []

        def _cell(item, key):
            # sqlite3.Row 没有 .get()，只能下标访问；测试替身可能是 dict。
            try:
                return item[key]
            except (KeyError, IndexError, TypeError):
                return None

        rows = [
            {
                "category": str(_cell(c, "category") or "(未分类)"),
                "count": int(_cell(c, "count") or 0),
                "bytes": int(_cell(c, "bytes") or 0),
            }
            for c in (cats or [])
        ]
        return _secured(JSONResponse(content={
            "categories": rows,
            "total": int(sum(r["count"] for r in rows)),
            "total_bytes": int(sum(r["bytes"] for r in rows)),
        }))

    @router.get("/admin/api/public-key")
    def admin_api_public_key(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        from .views.tools import _read_public_api_key
        api_key, enabled = _read_public_api_key()
        return _secured(JSONResponse(content={"api_key": api_key, "enabled": bool(enabled)}))

    @router.get("/admin/api/cleanup")
    def admin_api_cleanup(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        return _secured(JSONResponse(content={"cleanup": server._load_cleanup() or {}}))

    @router.get("/admin/export/csv")
    async def admin_export_csv(request: Request):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            db = server._db()

            def _build_csv():
                rows = db.export_rows() if db else []
                import csv as _csv
                import io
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
            return _json_error(error, 500)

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
            return _json_error(error, 500)

    # ── 写操作（双模：表单 POST + 303 旧行为 / JSON 请求返回 JSON） ──
    @router.post("/admin/save")
    async def admin_save(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            channels = parse_channel_form(form)
            server._save_channels(channels)
            if json_mode:
                return _json_ok({"message": "配置已保存并应用。"})
            return _secured(RedirectResponse(url="/admin/categories?saved=1", status_code=303))
        except Exception as error:
            log.exception("管理页保存操作失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(
                url=f"/admin/categories?error={quote(str(error))}",
                status_code=303,
            ))

    @router.post("/action")
    @router.post("/admin/action")
    async def admin_action(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            action = form.get("action", [""])[0]
            # from=aiclassify：操作完成后回到 AI 分类页而不是控制台首页
            base = "/admin/ai-classify" if form.get("from", [""])[0] == "aiclassify" else "/admin"
            server._action(action)
            if json_mode:
                return _json_ok({"action": action})
            return _secured(RedirectResponse(url=f"{base}?action={action}", status_code=303))
        except Exception as error:
            log.exception("管理页操作失败")
            if json_mode:
                return _json_error(error, 400)
            base = "/admin/ai-classify" if form.get("from", [""])[0] == "aiclassify" else "/admin"
            return _secured(RedirectResponse(url=f"{base}?error={quote(str(error))}", status_code=303))

    @router.post("/admin/tasks/cancel")
    async def admin_task_cancel(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = form.get("label", [""])[0]
            if label and server._request_cancel(label):
                if json_mode:
                    return _json_ok({"label": label})
                return _secured(RedirectResponse(url="/admin?cancel=1", status_code=303))
            raise ValueError("任务不存在或已完成，无法取消。")
        except Exception as error:
            log.exception("后台任务取消失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin?error={quote(str(error))}", status_code=303))

    @router.post("/restore")
    @router.post("/admin/restore")
    async def admin_restore(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            backup = form.get("backup", [""])[0]
            server._restore_backup(backup)
            if json_mode:
                return _json_ok({"message": "配置备份已恢复并应用。"})
            return _secured(RedirectResponse(url="/admin?restored=1", status_code=303))
        except Exception as error:
            log.exception("管理页恢复操作失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin?error={quote(str(error))}", status_code=303))

    @router.post("/api-key")
    @router.post("/admin/api-key")
    async def admin_api_key(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            api_key = form.get("api_key", [""])[0]
            server._save_public_api_key(api_key)
            if json_mode:
                return _json_ok({"message": "API 密钥已保存并生效。"})
            return _secured(RedirectResponse(url="/admin/api?saved=1", status_code=303))
        except Exception as error:
            log.exception("保存公开 API 密钥失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/api?error={quote(str(error))}", status_code=303))

    # ── AI 分类 ───────────────────────────────────
    def _ai_snapshot(label="", after=0):
        cfg = server._load_ai_classify()
        validation_data = _ai_validation.load(server.data_dir)
        status = server._status() or {}
        return {
            "cfg": cfg,
            "status": status.get("ai_classify") or {},
            "validation": _ai_validation.summary(validation_data, cfg),
            "validation_item": _ai_validation.next_item(validation_data, label, after),
            "validation_label": label,
            "evaluation": dict(_ai_validation.EVAL_STATE),
            "metrics24": _ai_metrics.summary(server.data_dir),
            "redis": _redis.status(),
            "inference_backend": status.get("inference_backend"),
            "inference_models": status.get("inference_models"),
        }

    @router.get("/admin/api/ai-classify")
    def admin_api_ai_classify(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        query = request.query_params
        try:
            after = int(query.get("after", "0") or 0)
        except ValueError:
            after = 0
        return _secured(JSONResponse(content=_ai_snapshot(
            label=query.get("label", "") or "", after=after)))

    @router.post("/admin/ai-classify/test")
    async def admin_ai_classify_test(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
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
            if json_mode:
                return _json_ok({"result": result})
            return _secured(RedirectResponse(url="/admin/ai-classify", status_code=303))
        except Exception as error:
            log.exception("单图 AI 诊断失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={quote(str(error))}", status_code=303))

    @router.post("/admin/ai-classify/save")
    async def admin_ai_classify_save(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            warns = []
            server._save_ai_classify(form, warns)
            message = "AI 分类配置已保存，对之后入库的新图立即生效。"
            if warns:
                message += "注意：" + "；".join(warns)
            if json_mode:
                return _json_ok({"message": message, "warns": warns})
            # L-26：把被忽略的阈值行一起带回成功提示
            url = "/admin/ai-classify?saved=1#labels"
            if warns:
                url = f"/admin/ai-classify?saved=1&warn={quote('；'.join(warns))}#labels"
            return _secured(RedirectResponse(url=url, status_code=303))
        except Exception as error:
            log.exception("保存 AI 分类配置失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={quote(str(error))}", status_code=303))

    @router.post("/admin/ai-label/delete")
    async def admin_ai_label_delete(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = form.get("label", [""])[0]
            server._delete_ai_label(label)
            if json_mode:
                return _json_ok({"message": "标签已删除（已打该标签的图片不受影响）。"})
            return _secured(RedirectResponse(url="/admin/ai-classify?deleted=1#labels", status_code=303))
        except Exception as error:
            log.exception("删除 AI 分类标签失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={quote(str(error))}", status_code=303))

    def _validation_payload(label: str, after: int = 0, message: str = "", error: str = ""):
        selected = str(label or "")
        data = _ai_validation.load(server.data_dir)
        return {
            "validation": _ai_validation.summary(data),
            "item": _ai_validation.next_item(data, selected, int(after or 0)),
            "label": selected,
            "message": message,
            "error": error,
        }

    @router.get("/admin/ai-classify/validation/fragment")
    def admin_ai_validation_fragment(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        try:
            label = request.query_params.get("label", "")
            after = int(request.query_params.get("after", "0") or 0)
            return _secured(JSONResponse(content=_validation_payload(label, after)))
        except Exception as error:
            log.exception("读取 AI 人工验证区失败")
            return _json_error(error, 400)

    @router.post("/admin/ai-classify/validation/generate")
    async def admin_ai_validation_generate(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        label = ""
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = (form.get("label") or [""])[0]
            current = _ai_validation.summary(_ai_validation.load(server.data_dir))
            if int(current.get("pending") or 0):
                raise ValueError("请先完成当前待复核样本，再生成下一轮候选。")
            generation = current.get("generation") or {}
            if generation.get("running"):
                raise ValueError("分层候选正在生成，请稍候。")
            server._action("ai_validation_generate", label)
            if json_mode:
                payload = _validation_payload(label, message="已开始在后台生成分层候选。")
                return _json_ok(payload)
            return _secured(RedirectResponse(url="/admin/ai-classify?generating=1#ai-validation", status_code=303))
        except Exception as error:
            log.exception("生成 AI 验证候选失败")
            if json_mode:
                return _json_error(error, 400)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/review")
    async def admin_ai_validation_review(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            label = (form.get("label") or [""])[0]
            filter_label = (form.get("filter_label") or [label])[0]
            image_id = int((form.get("image_id") or ["0"])[0])
            expected = (form.get("expected") or ["0"])[0] == "1"
            _ai_validation.review(server.data_dir, label, image_id, expected)
            if json_mode:
                return _json_ok(_validation_payload(filter_label, image_id, message="复核结果已保存。"))
            return _secured(RedirectResponse(url="/admin/ai-classify?label=" + quote(filter_label) + "#ai-validation", status_code=303))
        except Exception as error:
            log.exception("保存 AI 人工复核失败")
            if json_mode:
                return _json_error(error, 400)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/validation/reset")
    async def admin_ai_validation_reset(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("ai_validation_reset")
            if json_mode:
                return _json_ok(_validation_payload("", message="验证集已重置，已从第一轮重新生成候选。"))
            return _secured(RedirectResponse(url="/admin/ai-classify?reset=1#ai-validation", status_code=303))
        except Exception as error:
            log.exception("重置验证集失败")
            if json_mode:
                return _json_error(error, 400)
            return _error_redirect("/admin/ai-classify", error, "ai-validation")

    @router.post("/admin/ai-classify/validation/evaluate")
    async def admin_ai_validation_evaluate(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            _ai_validation.EVAL_STATE["force_rescore"] = bool((form.get("force") or [""])[0] == "1")
            server._action("ai_validation_evaluate")
            if json_mode:
                return _json_ok({"evaluation": dict(_ai_validation.EVAL_STATE)})
            return _secured(RedirectResponse(url="/admin/ai-classify", status_code=303))
        except Exception as error:
            log.exception("启动 AI 验证评估失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={quote(str(error))}", status_code=303))

    @router.post("/admin/ai-classify/validation/apply-thresholds")
    async def admin_ai_validation_apply_thresholds(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            validation = _ai_validation.summary(_ai_validation.load(server.data_dir), server._load_ai_classify())
            thresholds = {
                str(row.get("label") or ""): float(row.get("suggested_threshold"))
                for row in (validation.get("metrics") or [])
                if row.get("recommendation") == "apply" and row.get("suggested_threshold") is not None
            }
            server._apply_ai_thresholds(thresholds)
            if json_mode:
                return _json_ok({"message": "可靠阈值建议已应用；新入库图片将使用新阈值。",
                                 "applied": len(thresholds)})
            return _secured(RedirectResponse(url="/admin/ai-classify?thresholds=1", status_code=303))
        except Exception as error:
            log.exception("应用 AI 阈值建议失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url=f"/admin/ai-classify?error={quote(str(error))}", status_code=303))

    # ── 磁盘清理 ──────────────────────────────────
    @router.post("/admin/cleanup")
    async def admin_cleanup_save(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            cleanup = server._save_cleanup(form)
            if json_mode:
                return _json_ok({"cleanup": cleanup or {}, "message": "磁盘自动清理配置已保存。"})
            return _secured(RedirectResponse(url="/admin/junk?cleanup_saved=1#disk-cleanup", status_code=303))
        except Exception as error:
            log.exception("保存磁盘清理配置失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url="/admin/junk?" + urlencode({"cleanup_error": str(error)}) + "#disk-cleanup", status_code=303))

    @router.post("/admin/cleanup/run")
    async def admin_cleanup_run(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("run_cleanup")
            if json_mode:
                return _json_ok({"message": "已提交磁盘清理任务，在后台执行。"})
            return _secured(RedirectResponse(url="/admin/junk?cleanup_started=1#disk-cleanup", status_code=303))
        except Exception as error:
            log.exception("立即清理失败")
            if json_mode:
                return _json_error(error, 400)
            return _secured(RedirectResponse(url="/admin/junk?" + urlencode({"cleanup_error": str(error)}) + "#disk-cleanup", status_code=303))

    # ── 图库检测（OCR 截屏/广告识别） ───────────────
    def _junk_pending_items(scan_data):
        """待确认垃圾图列表：主库 junk_review 权威，历史 JSON 兜底。"""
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
                    "thumb": "/images/" + quote(rel, safe="/"),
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
                "thumb": "/images/" + quote(rel, safe="/"),
            })
        return items

    def _junk_payload(items, st, junk_log_view, counts, deleted, db_total=0, unscanned=0):
        log_lines, log_total = junk_log_view
        total = int(st.get("total") or 0)
        scanned = int(st.get("scanned") or 0)
        pct = min(100, (scanned * 100 // total) if total else 0)
        return {
            "items": items,
            "pending_count": len(items),
            "kept_count": counts["kept"],
            "deleted_count": deleted,
            "unscanned": int(unscanned or 0),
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
        }

    async def _collect_junk():
        from starlette.concurrency import run_in_threadpool

        def _collect():
            scan_data = _junk.load_scan(server.data_dir)
            items = _junk_pending_items(scan_data)
            st = _junk.progress_state(_junk.SCAN_STATE, scan_data)
            junk_log_view = _junk.junk_log_view(server.data_dir)
            counts = _junk.scan_counts(server.data_dir)
            deleted = _junk.junk_deleted_count(server.data_dir)
            return items, st, junk_log_view, counts, deleted

        items, st, junk_log_view, counts, deleted = await run_in_threadpool(_collect)

        def _db_counts():
            db_total = 0
            unscanned = 0
            try:
                _dbc = server.db_callback() if server.db_callback else None
                if _dbc is not None:
                    db_total = int(_dbc.count_active_images() or 0)
            except Exception:
                pass
            try:
                _dbc2 = server.db_callback() if server.db_callback else None
                if _dbc2 is not None:
                    unscanned = int(_dbc2.unscanned_count() or 0)
            except Exception:
                pass
            return db_total, unscanned

        db_total, unscanned = await run_in_threadpool(_db_counts)
        return _junk_payload(items, st, junk_log_view, counts, deleted, db_total, unscanned)

    @router.get("/admin/junk/list")
    async def admin_junk_list(request: Request):
        """疑似垃圾图列表 + 扫描状态 + 删除日志（供页面轮询）。"""
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        return _secured(JSONResponse(content=await _collect_junk()))

    @router.get("/admin/api/junk")
    async def admin_api_junk(request: Request):
        """首屏一次取齐：列表 + 清理配置 + 相似检测状态。"""
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        payload = await _collect_junk()
        status = server._status() or {}
        payload.update({
            "cleanup": server._load_cleanup() or {},
            "similar_scan": status.get("similar_scan") or {},
            "background_jobs": status.get("background_jobs") or [],
        })
        return _secured(JSONResponse(content=payload))

    @router.post("/admin/library/action")
    async def admin_library_action(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            action = form.get('action', [''])[0]
            if action not in ('scan_similar', 'rebuild_dhash'):
                raise ValueError('不支持的检测操作')
            server._action(action)
            return _json_ok({"action": action})
        except Exception as exc:
            return _secured(JSONResponse({'ok': False, 'error': str(exc)}, status_code=400))

    @router.post("/admin/junk/scan")
    async def admin_junk_scan(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_scan")
            if json_mode:
                return _json_ok()
            return _secured(RedirectResponse(url="/admin/junk?started=1", status_code=303))
        except Exception as exc:
            log.exception("触发垃圾图扫描失败")
            if json_mode:
                return _json_error(exc, 400)
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/stop")
    async def admin_junk_stop(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_stop")
            if json_mode:
                return _json_ok()
            return _secured(RedirectResponse(url="/admin/junk?stopped=1", status_code=303))
        except Exception as exc:
            log.exception("停止垃圾图扫描失败")
            if json_mode:
                return _json_error(exc, 400)
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/delete")
    async def admin_junk_delete(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            ids = _parse_ids(form.get("ids", []))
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
            if json_mode:
                return _json_ok({"deleted": ids})
            return _secured(RedirectResponse(url="/admin/junk?deleted=1", status_code=303))
        except Exception as exc:
            log.exception("删除垃圾图失败")
            if json_mode:
                return _json_error(exc, 400)
            return _error_redirect("/admin/junk", exc)

    @router.post("/admin/junk/complete")
    async def admin_junk_complete(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            server._action("junk_complete")
            if json_mode:
                return _json_ok()
            return _secured(RedirectResponse(url="/admin/junk?completed=1", status_code=303))
        except Exception as exc:
            log.exception("归档垃圾图批次失败")
            if json_mode:
                return _json_error(exc, 400)
            return _error_redirect("/admin/junk", exc)

    # ── 相似审核 ──────────────────────────────────
    @router.get("/admin/similar/list")
    async def admin_similar_list(request: Request):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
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
                        k: row.get(k) for k in ('width', 'height', 'size_bytes', 'favorite', 'status')
                    } if row else {}
                result[kind] = items
            return result

        return _secured(JSONResponse(await asyncio.to_thread(listing)))

    @router.get("/admin/similar/image/{image_id}")
    def admin_similar_image(request: Request, image_id: int):
        login_resp = _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        from . import similar_review as review
        row = server.db_callback().get_image_full(image_id)
        if not row:
            raise HTTPException(404)
        original, recycled = review.paths(_junk._RUNTIME['library_dir'], server.data_dir, image_id, row['file_path'])
        path = recycled if row['status'] == 'trashed' else original
        if not path.is_file():
            raise HTTPException(404)
        return _secured(FileResponse(path))

    @router.post("/admin/similar/decide")
    async def admin_similar_decide(request: Request):
        json_mode = _wants_json(request)
        login_resp = _login_required_json(request) if json_mode else _auth_or_login(request)
        if login_resp is not None:
            return login_resp
        try:
            form = await _handle_post(request)
            _check_csrf(form, request)
            from . import similar_review as review
            action = form.get('action', [''])[0]
            if action == 'purge-all':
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
            return _secured(JSONResponse(dict(ok=False, error=str(exc)), status_code=400))

    # ── 回收站 ────────────────────────────────────
    @router.get("/admin/trash/list")
    async def admin_trash_list(request: Request, limit: int = 0, offset: int = 0):
        unauth = _login_required_json(request)
        if unauth is not None:
            return unauth
        from . import similar_review as review
        db = server.db_callback()
        # M17：分页返回。默认页大小取 review.TRASH_PAGE_SIZE，上限 200 挡住
        # `?limit=999999`；offset 负数按 0 算，负数 LIMIT 在 SQLite 里是「不限」。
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

    return router


__all__ = ["SECURITY_HEADERS", "ADMIN_DIST_DIR", "build_admin_router"]
