"""统一 Web API：图库浏览、TG 登录、TG API 代理服务
合并原 myapi 的图库浏览功能和独立的 TG 扫码/手机号登录功能。
提供 Telegram Bot API 的 HTTP 反向代理。
"""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager, suppress
import atexit
import base64
import io
import logging
import os
import random
import re
import secrets
import shutil
import sqlite3
import threading
import time
import hashlib
import hmac
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
import qrcode
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, field_validator
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    Response,
    RedirectResponse,
)
try:
    from telethon import TelegramClient
    from telethon.errors import (
        SessionPasswordNeededError,
        PhoneCodeExpiredError,
        PhoneCodeInvalidError,
        FloodWaitError,
    )
    from telethon.sessions import StringSession
except ImportError:
    TelegramClient = None  # type: ignore[assignment]
log = logging.getLogger("webapi")
# =========================================================
# 配置常量
# =========================================================
_PUBLIC_KEY_CACHE = {}

def _public_api_key() -> str:
    """Fail closed on disabled, absent or invalid configuration."""
    try:
        import yaml
        path = config_path()
        stat = path.stat()
        signature = (str(path), stat.st_mtime_ns, stat.st_size)
        if _PUBLIC_KEY_CACHE.get('signature') == signature:
            return _PUBLIC_KEY_CACHE['key']
        with path.open(encoding='utf-8') as stream:
            cfg = yaml.safe_load(stream) or {}
        pub = cfg.get('public_api') or {}
        key = str(pub.get('api_key') or '').strip() if pub.get('enabled', True) else ''
        _PUBLIC_KEY_CACHE.update(signature=signature, key=key)
        return key
    except Exception:
        return ''

DEFAULT_PROXY_PORT = 8090
# 图库扩展名白名单见 app/common.py 的 IMAGE_EXTENSIONS（M-28 单一口径）。
# 图库目录（与采集器使用同一个 library）
LIBRARY_DIR = Path(os.getenv("TG_LIBRARY_DIR", os.path.join(
    os.getenv("TG_DATA_DIR", "/data"),
    "library",
))).resolve()

# 缩略图目录（与原图相对路径一致，文件名追加 .webp）
# M-26：唯一口径在 common，批量预热/清理/懒生成三方指向同一目录
from .common import THUMBS_DIR, config_path, is_image_name  # noqa: E402
from . import http_compress  # noqa: E402  # L14：自写白名单压缩中间件，接线在 web_app 创建之后
# 会话存储目录
SESSIONS_DIR = Path(os.getenv("TG_DATA_DIR", "/data")) / "sessions"
# TG API 凭据
TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "")
# TG 登录代理兜底：优先读 config.yaml 的 proxy 段（见 _login_proxy），这里只在
# 什么都没配时生效。默认留空——以前硬编码内网 socks5 地址，换机器/换网络时会
# 静默连不上且看不出原因。
TG_LOGIN_PROXY = os.getenv("TG_LOGIN_PROXY", "")
# 登录状态内存存储 (login_id -> state)
_LOGIN_STATES: dict[str, dict] = {}
_LOGIN_LOCK = threading.Lock()
_LOGIN_TTL = 600


async def _expire_logins():
    cutoff = time.time() - _LOGIN_TTL
    with _LOGIN_LOCK:
        expired = [key for key, state in _LOGIN_STATES.items()
                   if state["created_at"] <= cutoff]
    for login_id in expired:
        await _cleanup_login(login_id)


async def _login_reaper():
    while True:
        await asyncio.sleep(30)
        await _expire_logins()


@asynccontextmanager
async def _lifespan(app):
    reaper = asyncio.create_task(_login_reaper())
    try:
        yield
    finally:
        reaper.cancel()
        with suppress(asyncio.CancelledError):
            await reaper
        with _LOGIN_LOCK:
            login_ids = list(_LOGIN_STATES)
        for login_id in login_ids:
            await _cleanup_login(login_id)

# =========================================================
# FastAPI 应用
# =========================================================
web_app = FastAPI(
    lifespan=_lifespan,
    title="TG 图库 & 登录 API",
    version="2.0",
    docs_url=None,
    redoc_url=None,
)

# L14 传输压缩（批次 7 第 6 项重做，撤回原因见 §16）：不用 starlette 的 GZipMiddleware——
# 镜像 pin 的 0.46.x 只排除 `text/event-stream` 且不接受排除表参数，挂上去会给 1 核容器的
# JPEG/WebP/缩略图/视频白烧 CPU。这里换成自写的 content-type **白名单**中间件（app/http_compress.py），
# 判定不再依赖 Starlette 内部表，因此本机与镜像行为一致；`image/jpeg` 无 `content-encoding`
# 由 tests/test_http_compress.py 直接打真 HTTP 核对，发布时再在候选镜像内复跑一次。
http_compress.install(web_app)


# 入参校验失败统一返回 400 + {detail: 字符串}，兼容前端 `d.detail` 文本契约
# （FastAPI/Pydantic 默认 422 的 detail 是数组，直接抛给前端会显示成 [object Object]）
@web_app.exception_handler(RequestValidationError)
async def _on_validation_error(_request, exc):
    errs = exc.errors()
    first = errs[0] if errs else {}
    loc = ".".join(str(x) for x in first.get("loc", []) if x not in ("body", "query", "path"))
    msg = first.get("msg", "参数校验失败")
    detail = f"{loc}: {msg}" if loc else msg
    return JSONResponse(status_code=400, content={"detail": detail})


# —— 图库写接口请求模型（单一权威，替代散落的 body.get 手动判空） ——
class FavoriteIn(BaseModel):
    id: int = Field(..., description="图片 id")
    favorite: int = Field(1, ge=0, le=1)


class TagsIn(BaseModel):
    id: int = Field(..., description="图片 id")
    tags: str = Field("", max_length=2000, description="逗号分隔的标签")
    # 非 remove 即增量加入 manual 人工标签（保留 ai/rule/legacy 其他来源）；前端历史值 set 同样按添加处理
    mode: str = Field("add", description="add=增量加入人工标签，remove=移除指定标签")


class DeleteIn(BaseModel):
    ids: list[int] = Field(default_factory=list)

    @field_validator("ids")
    @classmethod
    def _dedup_and_cap(cls, value):
        value = list(dict.fromkeys(value))  # 去重保序
        if len(value) > 200:
            raise ValueError("每次最多删除 200 张图片")
        return value


# 默认始终使用随镜像发布的静态文件，避免 /data/static 中的旧副本长期覆盖新 UI。
# 只有显式设置 TG_ADMIN_STATIC_DIR 时才使用外部目录。
ADMIN_STATIC_DIR = os.environ.get('TG_ADMIN_STATIC_DIR') or os.path.join(
    os.path.dirname(__file__), 'static'
)


# M2：静态资产 URL 由内容 hash 版本化（app/static_rev.py），URL 变即内容变，
# 因此可以安全地永久缓存；URL 里的 ?v=hash 就是失效机制
_STATIC_CACHE_HEADERS = {'Cache-Control': 'public, max-age=31536000, immutable'}


def _serve_static(name: str, media_type: str) -> Response:
    _p = os.path.join(ADMIN_STATIC_DIR, name)
    try:
        with open(_p, 'rb') as _f:
            return Response(content=_f.read(), media_type=media_type,
                            headers=_STATIC_CACHE_HEADERS)
    except OSError:
        return Response(content='', media_type=media_type)


@web_app.get('/tokens.css', include_in_schema=False)
def _serve_tokens_css():
    """全站设计令牌（靛夜）：所有页面共享的唯一变量来源。"""
    return _serve_static('tokens.css', 'text/css; charset=utf-8')

@web_app.get('/admin.css', include_in_schema=False)
def _serve_admin_css():
    return _serve_static('admin.css', 'text/css; charset=utf-8')


@web_app.get('/admin.js', include_in_schema=False)
def _serve_admin_js():
    return _serve_static('admin.js', 'application/javascript; charset=utf-8')

@web_app.get('/ui-dialog.js', include_in_schema=False)
def _serve_ui_dialog_js():
    """全站统一弹窗组件（替代原生 confirm/alert/prompt）。"""
    return _serve_static('ui-dialog.js', 'application/javascript; charset=utf-8')

@web_app.get('/ui-http.js', include_in_schema=False)
def _serve_ui_http_js():
    """全站共享 fetch 封装与轮询治理（tgFetch / tgPolling）。"""
    return _serve_static('ui-http.js', 'application/javascript; charset=utf-8')

@web_app.get('/ui-theme.js', include_in_schema=False)
def _serve_ui_theme_js():
    """全站主题切换唯一来源（M10）：初始化 data-theme + 接管主题按钮。"""
    return _serve_static('ui-theme.js', 'application/javascript; charset=utf-8')

@web_app.get('/trash.js', include_in_schema=False)
def _serve_trash_js():
    return _serve_static('trash.js', 'application/javascript; charset=utf-8')

# Phase 2（REFACTOR_AND_GPU_PLAN §4.2.3）：前台页资产外移后的配套路由，
# 与既有静态路由同口径：内容 hash 版本化 + immutable 永久缓存 + http_compress gzip。
@web_app.get('/gallery.css', include_in_schema=False)
def _serve_gallery_css():
    """图库页专属样式（瀑布流/筛选/灯箱/选择模式）。"""
    return _serve_static('gallery.css', 'text/css; charset=utf-8')

@web_app.get('/gallery.js', include_in_schema=False)
def _serve_gallery_js():
    """图库页脚本（含 Service Worker 注册与灯箱事件委托）。"""
    return _serve_static('gallery.js', 'application/javascript; charset=utf-8')

@web_app.get('/portal.css', include_in_schema=False)
def _serve_portal_css():
    """门户页专属样式。"""
    return _serve_static('portal.css', 'text/css; charset=utf-8')

@web_app.get('/portal.js', include_in_schema=False)
def _serve_portal_js():
    """门户页脚本（健康探测/概览统计/推理设备展示）。"""
    return _serve_static('portal.js', 'application/javascript; charset=utf-8')

@web_app.get('/auth.css', include_in_schema=False)
def _serve_auth_css():
    """两个登录页共用样式（TG 登录 body.tg-auth / 控制台登录 body.admin-login）。"""
    return _serve_static('auth.css', 'text/css; charset=utf-8')

@web_app.get('/tg-login.js', include_in_schema=False)
def _serve_tg_login_js():
    """TG 登录页脚本（IIFE + data-auth-* 事件委托）。"""
    return _serve_static('tg-login.js', 'application/javascript; charset=utf-8')

@web_app.get('/review.css', include_in_schema=False)
def _serve_review_css():
    """相似审核 + 回收站页共用样式。"""
    return _serve_static('review.css', 'text/css; charset=utf-8')

@web_app.get('/admin-tabs.js', include_in_schema=False)
def _serve_admin_tabs_js():
    """控制台 AI 设置页的子页签切换。"""
    return _serve_static('admin-tabs.js', 'application/javascript; charset=utf-8')

# M11：控制台三个页面的页内脚本外移成静态文件（admin.py 里不再写 <script>），
# 花括号不必再在 f-string 里翻倍，浏览器也能按内容版本缓存。
@web_app.get('/admin-stats.js', include_in_schema=False)
def _serve_admin_stats_js():
    """图库统计页的条形图与趋势 SVG。"""
    return _serve_static('admin-stats.js', 'application/javascript; charset=utf-8')

@web_app.get('/admin-junk.js', include_in_schema=False)
def _serve_admin_junk_js():
    """图库检测页的勾选计数、扫描轮询、相似检测状态与大图灯箱。"""
    return _serve_static('admin-junk.js', 'application/javascript; charset=utf-8')

@web_app.get('/admin-ai.js', include_in_schema=False)
def _serve_admin_ai_js():
    """AI 分类页的复核队列、快捷键与识别反馈。"""
    return _serve_static('admin-ai.js', 'application/javascript; charset=utf-8')

@web_app.get('/ui.css', include_in_schema=False)
def _serve_ui_css():
    """全站共享组件层（ui.css）：统一外壳与基础组件，五页共用。"""
    return _serve_static('ui.css', 'text/css; charset=utf-8')

# =========================================================
# 认证相关
# =========================================================

def _image_files(directory: Path) -> list[str]:
    try:
        files = sorted(
            f for f in os.listdir(directory)
            if os.path.isfile(os.path.join(directory, f))
            and is_image_name(f)
        )
    except OSError:
        files = []
    return files
def _safe_category(name: str) -> str:
    clean = os.path.basename(str(name))
    if not clean or clean.startswith("."):
        raise HTTPException(status_code=400, detail="无效的请求方式")
    return clean
def _parse_proxy(proxy_str: str):
    """把 socks5://host:port 这类代理串解析成 Telethon 需要的三元组；无法识别返回 None。"""
    if not proxy_str:
        return None
    m = re.match(r"(socks5|http|socks4)://([^:]+):(\d+)", str(proxy_str))
    if m:
        return (m.group(1), m.group(2), int(m.group(3)))
    return None
def _login_proxy():
    """与采集器一致的代理配置：优先读 config.yaml(proxy 段)；未配置时回退 TG_LOGIN_PROXY 环境变量。"""
    try:
        from .common import get_proxy, load_config
        proxy = get_proxy(load_config())
        if proxy:
            return proxy
    except Exception:
        log.debug("登录代理读取 config.yaml 失败，改用 TG_LOGIN_PROXY", exc_info=True)
    parsed = _parse_proxy(TG_LOGIN_PROXY)
    if parsed is None:
        # 两处都没配：直连。以前这里藏着内网默认代理，换环境后报的是连接错误而不是「没配代理」
        log.warning("未配置登录代理（config.yaml 的 proxy 段或 TG_LOGIN_PROXY），将直连 Telegram")
    return parsed
# --- 管理台会话 Cookie 校验：实现统一放在 common（与 admin_web 共用） ---
from .common import SESSION_COOKIE  # noqa: E402  # L-06：Cookie 名单源，此处只引用

def _admin_session_secret() -> bytes:
    from .common import admin_session_secret
    return admin_session_secret()

def _verify_admin_session(request: Request) -> bool:
    """Check if the request carries a valid admin session cookie."""
    if request is None:
        return False
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        return False
    from .common import verify_session_token
    return verify_session_token(token)
def _check_auth(key: str, request: Request = None) -> None:
    """Authenticate via admin session cookie or API key (cookie preferred).

    L-14 读取密钥的传递口径：优先 `X-API-Key` 头，查询串 `?key=` 只为 `<img src>`
    这类带不上请求头的场景和既有外链保留——查询串会进 uvicorn/反向代理访问日志与
    浏览器历史。新增接口不要再把 key 做成 Query 参数（护栏测试钉住现有清单）。
    """
    if request is not None and _verify_admin_session(request):
        return
    key = (request.headers.get("X-API-Key", "") if request else "") or key
    if key and hmac.compare_digest(key.encode('utf-8', 'replace'), _public_api_key().encode('utf-8')):
        return
    raise HTTPException(status_code=403, detail="需要登录管理控制台或提供有效 API Key")
def _check_write_auth(request: Request) -> None:
    if not _verify_admin_session(request):
        raise HTTPException(status_code=403, detail='修改图库需要登录管理控制台；API Key 仅限读取')
    origin = request.headers.get('origin')
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(status_code=403, detail='拒绝跨站写入')
    # CSRF 防线：cookie 会话写操作必须携带自定义头。
    # 跨站请求无法在无 CORS 预检的情况下附加自定义头（本服务不开放 CORS），
    # 因此该头等价于 CSRF 令牌，补齐 Origin 头缺失时的保护缺口。
    if request.headers.get('x-requested-with', '') != 'XMLHttpRequest':
        raise HTTPException(status_code=403, detail='缺少写操作安全头，请刷新页面后重试')


_MEDIA_FALLBACK_SECRET = secrets.token_bytes(32)

def _media_signature(path, expires):
    # Rotation of the administrator password or read key revokes shared links.
    admin_secret, read_key = _admin_session_secret(), _public_api_key()
    material = admin_secret + b':media:' + read_key.encode() if admin_secret or read_key else _MEDIA_FALLBACK_SECRET
    secret = hashlib.sha256(material).digest()
    return hmac.new(secret, f'{path}\n{expires}'.encode(), hashlib.sha256).hexdigest()


def _signed_media_url(url):
    expires = int(time.time()) + 900
    path = unquote(urlsplit(url).path)
    return f'{url}?expires={expires}&sig={_media_signature(path, expires)}'


def _gallery_media_urls(base_url, category, file_path):
    sub = _media_sub(category, file_path)
    quoted = quote(sub, safe='/')
    return (
        _signed_media_url(f"{base_url}/images/{quoted}"),
        _signed_media_url(f"{base_url}/thumbs/{quoted}.webp"),
    )


def _media_sub(category, file_path):
    """file_path 归一化为 /images、/thumbs 使用的相对路径：
    含 / 时直接使用（库内已是 category/xxx.jpg 形式），否则按 category/文件名 拼接（各段 URL 编码）。"""
    fp = str(file_path).replace("\\", "/")
    if "/" in fp:
        return fp
    return f"{quote(str(category), safe='')}/{quote(fp, safe='')}"


_MEDIA_POOL_CACHE = {"ts": 0.0, "pool": []}
_MEDIA_POOL_TTL = 60.0


def _media_pool():
    """全库 (category, filename) 池，60s TTL 缓存。

    目录全量枚举在 NAS 上对数万文件是重 IO，且被 /api/random 与
    /api/wallpaper 每请求触发；缓存 + 线程池执行避免阻塞事件循环。
    同步阻塞函数，调用方需放线程池。"""
    now = time.time()
    if now - _MEDIA_POOL_CACHE["ts"] > _MEDIA_POOL_TTL or not _MEDIA_POOL_CACHE["pool"]:
        pool = []
        try:
            dirs = sorted(d for d in LIBRARY_DIR.iterdir() if d.is_dir() and not d.name.startswith("."))
        except OSError:
            dirs = []
        for d in dirs:
            for fn in _image_files(d):
                pool.append((d.name, fn))
        if pool:
            _MEDIA_POOL_CACHE["ts"] = now
            _MEDIA_POOL_CACHE["pool"] = pool
    return _MEDIA_POOL_CACHE["pool"]


@web_app.middleware('http')
async def protect_media(request: Request, call_next):
    path = request.url.path
    if path.startswith('/api/tg/') and not _verify_admin_session(request):
        return JSONResponse({'detail': 'Telegram 账号管理需要管理员登录'}, status_code=403)
    if path.startswith(('/images/', '/thumbs/')):
        authorized = _verify_admin_session(request)
        if not authorized:
            # L-14：与 _check_auth 同一口径——头优先，查询串只留给 <img src> 与旧外链。
            key = request.headers.get('X-API-Key', '') or request.query_params.get('key', '')
            authorized = bool(key and hmac.compare_digest(key.encode('utf-8', 'replace'), _public_api_key().encode('utf-8')))
        if not authorized:
            try:
                expires = int(request.query_params.get('expires', '0'))
                authorized = (int(time.time()) <= expires <= int(time.time()) + 900
                    and hmac.compare_digest(request.query_params.get('sig', '').encode('utf-8', 'replace'), _media_signature(path, expires).encode('utf-8')))
            except (ValueError, OverflowError):
                authorized = False
        if not authorized:
            return JSONResponse({'detail': '图片链接无效或已过期，请重新加载图库'}, status_code=403,
                                headers={'Cache-Control': 'private, no-store'})
    response = await call_next(request)
    if path.startswith('/thumbs/'):
        # 缩略图内容仅随原图重生成而变（低频），签名 URL 的 expires 使每次页面渲染
        # 都是新地址，浏览器缓存只对同 URL 的翻页/回退/刷新生效。200 允许本地缓存
        # 1h，避免重复拉取与解码；非 200（懒生成失败/过期）不缓存，避免负结果
        # 在修复后仍被浏览器按 3600s 粘住。原图 /images/ 维持 no-store。
        response.headers['Cache-Control'] = ('private, max-age=3600' if response.status_code == 200
                                             else 'private, no-store')
        response.headers['Referrer-Policy'] = 'same-origin'
    elif path.startswith(('/images/', '/api/', '/admin')):
        response.headers['Referrer-Policy'] = 'same-origin'
        # 曾经是「/admin 前缀一律覆写」，把 `_serve_static` 给 /admin.css、/admin.js、
        # /admin-{ai,junk,stats,tabs}.js 声明的 `public, max-age=31536000, immutable` 也盖掉了：
        # 六个按内容 hash 版本化的资源（合计 120,084 字节）在真实 HTTP 上全是 no-store，
        # M2 的永久缓存形同虚设。这里只放过「带 .css/.js 扩展名的 /admin* 静态资源」，
        # 页面（/admin、/admin/xxx）与 /api/、/images/ 的兜底语义一字未动。
        # 护栏见 tests/test_http_compress.py::CompressedHTTPTests。
        versioned_asset = path.startswith('/admin') and os.path.splitext(path)[1] in ('.css', '.js')
        if not versioned_asset:
            response.headers['Cache-Control'] = 'private, no-store'
    return response


# =========================================================
@web_app.get("/api/health")
async def api_health():
    return JSONResponse({"code": 200, "msg": "图库 API 服务正常"})


_TAG_COUNTS_CACHE = {"ts": 0.0, "items": []}
_TAG_COUNTS_TTL = 60.0


def _hidden_gallery_tags():
    """config.yaml gallery_tags.hide 隐藏标签集合（读取失败视为空）。"""
    try:
        import yaml
        with open(config_path(), encoding="utf-8") as _f:
            cfg = yaml.safe_load(_f) or {}
        return set(cfg.get("gallery_tags", {}).get("hide", []) or [])
    except Exception:
        return set()


def _tag_counts():
    """热门 AI 标签计数（60s TTL 缓存）：对 image_tag_sources 做 GROUP BY 聚合
    （每图每标签去重后计图数），按数量降序，已过滤隐藏标签。同步阻塞函数，
    调用方需放线程池。

    口径与旧「images.tags 逗号拆分计数」在当前库快照上逐项一致
    （2026-11-21 对拍 11652 图 / 11 标签 / 17896 计数，scripts/tag_counts_compare.py）；
    SQL 聚合避免把全表 tags 拉进 Python 拆分（大库时是周期性 CPU 尖峰）。
    """
    now = time.time()
    if now - _TAG_COUNTS_CACHE["ts"] > _TAG_COUNTS_TTL:
        conn = _db_conn()
        counter = {}
        try:
            rows = conn.execute(
                "SELECT s.tag AS tag, COUNT(DISTINCT s.image_id) AS n "
                "FROM image_tag_sources s "
                "JOIN images i ON i.id = s.image_id "
                "WHERE i.status='active' AND s.tag != '' "
                "GROUP BY s.tag"
            ).fetchall()
            for row in rows:
                counter[row["tag"]] = int(row["n"])
        finally:
            conn.close()
        items = [{"tag": k, "count": v} for k, v in counter.items()]
        items.sort(key=lambda x: (x["count"], x["tag"]), reverse=True)
        hidden = _hidden_gallery_tags()
        if hidden:
            items = [x for x in items if x["tag"] not in hidden]
        _TAG_COUNTS_CACHE["ts"] = now
        _TAG_COUNTS_CACHE["items"] = items
    return _TAG_COUNTS_CACHE["items"]


@web_app.get("/api/tags")
async def api_tags(limit: int = Query(50, ge=1, le=200), key: str = Query(""), request: Request = None):
    """热门 AI 标签：image_tag_sources 聚合计数（每图每标签去重），按数量降序。"""
    _check_auth(key, request)
    items = await asyncio.to_thread(_tag_counts)
    return JSONResponse({"code": 200, "data": items[:limit]})

@web_app.get("/api/categories")
async def api_categories(api_key: str = Query(""), request: Request = None):
    """公开分类清单：目录分类 + AI 标签分类（供 sillygirl 等脚本自动适配）。
    每个分类带 kind(category/tag)、count、随机图 url（相对路径，需拼 base_url）。"""
    expected = _public_api_key()
    provided = api_key
    if not provided and request is not None:
        provided = request.headers.get("X-API-Key", "")
    if not provided or not hmac.compare_digest(provided.encode('utf-8', 'replace'), expected.encode('utf-8')):
        raise HTTPException(status_code=403, detail="API Key 错误")
    cats = []
    try:
        for name in sorted(os.listdir(LIBRARY_DIR)):
            p = LIBRARY_DIR / name
            if p.is_dir() and not name.startswith("."):
                cats.append({
                    "name": name,
                    "kind": "category",
                    "count": None,
                    "url": "/api/random?type={}&count=1&format=json".format(quote(name, safe="")),
                })
    except OSError:
        pass
    items = await asyncio.to_thread(_tag_counts)
    # hidden 是 _tag_counts 的局部名，这里必须自己取一次：此前直接引用会 NameError
    hidden = _hidden_gallery_tags()
    for it in items:
        if it["tag"] in hidden:
            continue
        cats.append({
            "name": it["tag"],
            "kind": "tag",
            "count": it["count"],
            "url": "/api/random?tag={}&count=1&format=json".format(quote(it["tag"], safe="")),
        })
    return JSONResponse({"code": 200, "msg": "success", "data": {"categories": cats}})


@web_app.get("/api/stats/analytics")
async def api_stats_analytics(
    days: int = Query(14, ge=1, le=90),
    key: str = Query(""),
    request: Request = None,
):
    """图库统计分析：分类占比 / 每日入库趋势 / 频道热度排行。"""
    _check_auth(key, request)
    # M-29：analytics 含 4 次聚合 + Python 侧标签计数，大库上可达数百 ms，
    # 连接生命周期整体挪进线程池执行，不阻塞 webapi 事件循环
    def _build():
        conn = _db_conn()
        try:
            from .db import Database
            db = Database.from_conn(conn)
            return db.analytics(trend_days=days)
        finally:
            conn.close()
    data = await asyncio.to_thread(_build)
    return JSONResponse(data)



@web_app.get("/api/image")
async def api_image(
    type: str = Query(...),
    key: str = Query(""),
    request: Request = None,
):
    _check_auth(key, request)
    category = _safe_category(type)
    folder = LIBRARY_DIR / category
    if not folder.is_dir():
        return JSONResponse({"code": 404, "msg": "分类不存在"})
    # M-06：目录枚举（listdir + 逐文件 isfile）在线程池执行
    files = await asyncio.to_thread(_image_files, folder)
    if not files:
        return JSONResponse({"code": 404, "msg": "分类没有图片"})
    filename = random.choice(files)
    encoded_type = quote(category, safe="")
    encoded_filename = quote(filename, safe="")
    path = f"/images/{encoded_type}/{encoded_filename}"
    base_url = ""
    if request:
        base_url = str(request.base_url).rstrip("/")
    return JSONResponse({
        "code": 200,
        "msg": "success",
        "data": {
            "type": category,
            "path": _signed_media_url(path),
            "url": _signed_media_url(f"{base_url}{path}"),
        },
    })
# =========================================================

def _random_by_tag(tag: str, category: str = "", exclude_set=None, count: int = 1):
    """按规范化标签来源随机选取图片，返回 [(category, filename), ...]。
    category 非空时限定分类；exclude_set 非空时排除分类（未指定 category 时生效）。
    抽样下沉到 SQL（ORDER BY RANDOM() LIMIT ?）：不再把该标签全部 file_path
    拉进内存后 random.sample（大标签数万行）。调用方须在 to_thread 中执行。"""
    exclude_set = exclude_set or set()
    conn = _db_conn()
    try:
        sql = ("SELECT DISTINCT i.file_path FROM images i "
               "JOIN image_tag_sources s ON s.image_id=i.id "
               "WHERE i.status='active' AND s.tag=?")
        params = [str(tag)]
        if category:
            sql += " AND i.category=?"
            params.append(category)
        elif exclude_set:
            ph = ",".join("?" for _ in exclude_set)
            sql += " AND i.category NOT IN (" + ph + ")"
            params.extend(exclude_set)
        # DISTINCT 保证不重复；随机排序后取前 n 条等价于原 sample(pool, n)
        sql += " ORDER BY RANDOM() LIMIT ?"
        params.append(max(1, int(count or 1)))
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    pool = []
    for (fp,) in rows:
        fp = (fp or "").replace("\\", "/")
        parts = fp.split("/")
        if len(parts) >= 2 and parts[0] and parts[-1]:
            pool.append((parts[0], parts[-1]))
    return pool


_RATE_LIMIT_RATE = 120      # 每分钟最大请求数
_RATE_LIMIT_WINDOW = 60
_RATE_BUCKETS = {}          # ip -> [ts1, ts2, ...]
_RATE_BUCKETS_MAX_KEYS = 10000  # 防止公网刷子撑爆内存：超过后整体重建


def _rate_limit(ip, rate=_RATE_LIMIT_RATE, window=_RATE_LIMIT_WINDOW):
    """滑动窗口限流：超限返回 True。"""
    # 587 行的重建赋值会把 _RATE_BUCKETS 编译为局部名：缺 global 时
    # 首次 len(_RATE_BUCKETS) 即 UnboundLocalError，/api/random 等全部 500
    global _RATE_BUCKETS
    import time as _t
    now = _t.time()
    if len(_RATE_BUCKETS) > _RATE_BUCKETS_MAX_KEYS:
        # 键数超限（疑似被刷）：只保留仍有近期记录的键
        _RATE_BUCKETS = {k: v for k, v in list(_RATE_BUCKETS.items())
                         if v and now - v[-1] < window}
    bucket = [t for t in _RATE_BUCKETS.get(ip, []) if now - t < window]
    if len(bucket) >= rate:
        _RATE_BUCKETS[ip] = bucket
        return True
    bucket.append(now)
    _RATE_BUCKETS[ip] = bucket
    return False


@web_app.get("/api/random")
async def api_random(
    type: str = Query(""),
    api_key: str = Query(""),
    format: str = Query(""),
    count: int = Query(1, ge=1, le=20),
    exclude: str = Query(""),
    tag: str = Query(""),
    request: Request = None,
):
    """公开随机图 API：免登录，凭 api_key 访问。
    默认 302 跳转到随机图片（可直接用于 <img src>）；format=json 返回 JSON；
    count=N 批量（仅 json 生效，最多 20 张）；exclude=a,b 排除分类（未指定 type 时生效）。"""
    expected = _public_api_key()
    provided = api_key
    if not provided and request is not None:
        provided = request.headers.get("X-API-Key", "")
    if not provided or not hmac.compare_digest(provided.encode('utf-8', 'replace'), expected.encode('utf-8')):
        raise HTTPException(status_code=403, detail="API Key 错误")

    # 防刷：同一 IP 每分钟请求数限制
    if request is not None:
        ip = request.client.host if request.client else "unknown"
        if _rate_limit(ip):
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试。")

    exclude_set = set(x.strip() for x in exclude.split(",") if x.strip())

    # 按 AI 标签（DB tags）随机出图：tag 优先走数据库查询，多标签不受目录限制
    if tag:
        # M-06：DB 随机查询整体进线程池
        tag_pool = await asyncio.to_thread(
            _random_by_tag,
            tag,
            category=_safe_category(type) if type else "",
            exclude_set=exclude_set,
            count=count,
        )
        if not tag_pool:
            raise HTTPException(status_code=404, detail="没有匹配该标签的图片")
        base_url = str(request.base_url).rstrip("/") if request else ""
        items = []
        for cat, fn in tag_pool:
            items.append({
                "category": cat,
                "filename": fn,
                "url": _signed_media_url(f"{base_url}/images/{_media_sub(cat, fn)}"),
            })
        if format == "json":
            if len(items) == 1:
                it = items[0]
                return JSONResponse({"code": 200, "msg": "success", "data": {"category": it["category"], "filename": it["filename"], "url": it["url"]}})
            return JSONResponse({"code": 200, "msg": "success", "count": len(items), "data": {"items": items}})
        return RedirectResponse(url=items[0]["url"], status_code=302)


    category = _safe_category(type) if type else ""
    if category:
        folder = LIBRARY_DIR / category
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="分类不存在")
        names = await asyncio.to_thread(_image_files, folder)
        pool = [(category, fn) for fn in names]
    else:
        pool = await asyncio.to_thread(_media_pool)
        if exclude_set:
            pool = [p for p in pool if p[0] not in exclude_set]
        if not pool:
            raise HTTPException(status_code=404, detail="图库中没有图片")
        # 保持「先均匀选目录、再选其中文件」的原有分布语义
        by_dir = {}
        for cat, fn in pool:
            by_dir.setdefault(cat, []).append(fn)
        chosen_dir = random.choice(list(by_dir))
        pool = [(chosen_dir, fn) for fn in by_dir[chosen_dir]]

    if not pool:
        raise HTTPException(status_code=404, detail="分类没有图片")

    n = min(count, len(pool))
    picked = random.sample(pool, n)
    base_url = str(request.base_url).rstrip("/") if request else ""
    items = []
    for cat, fn in picked:
        items.append({
            "category": cat,
            "filename": fn,
            "url": _signed_media_url(f"{base_url}/images/{_media_sub(cat, fn)}"),
        })

    if format == "json":
        if n == 1:
            it = items[0]
            return JSONResponse({"code": 200, "msg": "success", "data": {"category": it["category"], "filename": it["filename"], "url": it["url"]}})
        return JSONResponse({"code": 200, "msg": "success", "count": n, "data": {"items": items}})

    # 302 模式：只跳第一张
    return RedirectResponse(url=items[0]["url"], status_code=302)


@web_app.get("/api/wallpaper")
async def api_wallpaper(request: Request = None):
    """免鉴权随机壁纸（登录页/门户背景）。IP 低限流，防滥用。"""
    ip = request.client.host if request and request.client else "unknown"
    if _rate_limit(ip, 30, 60):
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试。")
    pool = await asyncio.to_thread(_media_pool)
    if not pool:
        raise HTTPException(status_code=404, detail="图库中没有图片")
    cat, fn = random.choice(pool)
    base_url = str(request.base_url).rstrip("/") if request else ""
    url = _signed_media_url(f"{base_url}/images/{_media_sub(cat, fn)}")
    return RedirectResponse(url=url, status_code=302)

# =========================================================
# 图库高级查询（DB 驱动）：搜索 / 高级筛选 / 相册分组
# =========================================================

class _SharedReadConn(sqlite3.Connection):
    """复用的只读连接：调用方的 `conn.close()` 只表示本轮用完（L-23）。

    webapi 的 handler 已落在线程池里跑（H-07），线程数远小于请求数，而以前每个
    请求都要 connect + 4 条 PRAGMA。句柄按线程登记在 _READ_CONNS（见 _db_conn），
    真正关闭发生在库文件被替换、进程退出或测试清理临时库时。
    """

    def close(self):  # noqa: A003 - 语义就是「不关」，句柄由缓存持有
        return None


# thread.ident -> (db 路径, 文件身份, 连接)。用普通字典而不是 threading.local，
# 是因为清理临时库/停机时持有句柄的是线程池里的工作线程，测试与退出流程
# 拿不到它们的线程本地值，只能按登记表逐条关闭。
_READ_CONNS = {}
_READ_CONNS_LOCK = threading.Lock()


def _db_path():
    return os.path.join(os.getenv("TG_DATA_DIR", "/data"), "collector.db")


def _file_identity(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _open_read_conn(path):
    from .db import configure_conn
    # check_same_thread=False：跨线程误用由 _READ_CONNS 的线程键挡住，
    # 关掉 sqlite 自带的线程检查才能让退出流程/测试从别的线程释放句柄。
    conn = sqlite3.connect(
        f"file:{path}?mode=ro",
        uri=True,
        timeout=10,
        factory=_SharedReadConn,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    configure_conn(conn, readonly=True)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _db_conn():
    """打开或复用当前线程的只读数据库连接（WAL 模式支持并发读取）。"""
    path = _db_path()
    identity = _file_identity(path)
    key = threading.get_ident()
    with _READ_CONNS_LOCK:
        cached = _READ_CONNS.get(key)
        # 缓存键同时看路径：库目录换了（测试临时库 / TG_DATA_DIR 改动）不能继续沿用，
        # 只靠 inode 推断读的是哪个文件太脆。
        if cached is not None and identity is not None and cached[0:2] == (path, identity):
            return cached[2]
        _READ_CONNS.pop(key, None)
    if cached is not None:
        # 本线程的库文件被换过（备份还原/重建）：旧句柄还指向已删除的 inode。
        sqlite3.Connection.close(cached[2])
    conn = _open_read_conn(path)
    with _READ_CONNS_LOCK:
        _READ_CONNS[key] = (path, identity, conn)
    return conn


def close_thread_read_conn():
    """释放本线程缓存的只读句柄；没有可释放的句柄时返回 False。"""
    with _READ_CONNS_LOCK:
        cached = _READ_CONNS.pop(threading.get_ident(), None)
    if cached is None:
        return False
    sqlite3.Connection.close(cached[2])
    return True


def close_all_read_conns():
    """释放全部线程缓存的只读句柄，返回释放条数。

    句柄登记在带线程键的字典里，正是为了让「不是持有者的代码」也能收手：测试删临时库、
    或运维要把 collector.db 整体移走时，工作线程不会再有机会跑到 _db_conn 里去关旧句柄。
    只在没有并发读的时候调用——从别的线程关闭连接会让正在用它的请求报错。
    """
    with _READ_CONNS_LOCK:
        entries = list(_READ_CONNS.items())
        _READ_CONNS.clear()
    for _key, (_path, _identity, conn) in entries:
        try:
            sqlite3.Connection.close(conn)
        except Exception:
            log.debug("只读连接释放失败", exc_info=True)
    return len(entries)


# 与 similar_review._CONN_CACHE 同一口径（M-31）：缓存的连接随进程结束一起关，
# 不靠解释器退出时 GC 顺带处理。
atexit.register(close_all_read_conns)


def _db_conn_rw():
    """打开可写数据库连接（收藏/标签等写操作使用，不做缓存）。"""
    from .db import configure_conn
    conn = sqlite3.connect(_db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    configure_conn(conn)
    return conn


MANIFEST_JSON = {
    "name": "TG 私人图库",
    "short_name": "TG图库",
    "description": "Telegram 图片收藏画廊",
    "start_url": "/gallery",
    "scope": "/",
    "display": "standalone",
    "orientation": "any",
    # M31：原 #0b0d12 是靛夜改版前的近黑底，与 tokens.css 的 --bg-base 不同色；
    # 深浅两套底色的近黑一侧即深色 --bg-base，浅色页由 theme-color meta 接管
    "theme_color": "#0e1024",
    "background_color": "#0e1024",
    "icons": [
        {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}
    ],
}

PWA_ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#818cf8"/>'
    '<stop offset=".55" stop-color="#c084fc"/>'
    '<stop offset="1" stop-color="#22d3ee"/>'
    '</linearGradient></defs>'
    '<rect width="512" height="512" rx="112" fill="url(#g)"/>'
    '<text x="256" y="330" font-family="Inter, Arial, sans-serif" font-size="230"'
    ' font-weight="700" fill="#0e1024" text-anchor="middle">TG</text></svg>'
)


@web_app.get("/manifest.webmanifest")
async def pwa_manifest():
    from fastapi.responses import JSONResponse as _JR
    return _JR(MANIFEST_JSON)


@web_app.get("/sw.js")
async def pwa_sw():
    """Service Worker 脚本（L18 决策：网络优先，只清理遗留缓存）。

    文件在 `app/static/sw.js`，与其它页脚本一样直读可 review。
    缓存头与 `_serve_static` 的 immutable 相反：SW 的注册 URL 固定、不能用内容
    hash 做版本，只能靠 `no-cache` 让浏览器每次导航重新校验，改动才会生效。
    """
    from fastapi.responses import Response as _Resp
    headers = {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"}
    try:
        with open(os.path.join(ADMIN_STATIC_DIR, "sw.js"), "rb") as fh:
            body = fh.read()
    except OSError:
        return _Resp(content="", media_type="application/javascript", headers=headers)
    return _Resp(content=body, media_type="application/javascript; charset=utf-8",
                 headers=headers)


@web_app.get("/icon.svg")
async def pwa_icon():
    from fastapi.responses import Response as _Resp
    return _Resp(content=PWA_ICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})




@web_app.get("/api/gallery")
async def api_gallery(
    category: str = Query(""),
    q: str = Query(""),
    channel: str = Query(""),
    min_width: int = Query(0, ge=0),
    max_width: int = Query(0, ge=0),
    min_height: int = Query(0, ge=0),
    max_height: int = Query(0, ge=0),
    ratio: str = Query(""),
    date_from: str = Query(""),
    date_to: str = Query(""),
    favorite: str = Query(""),
    tag: str = Query(""),
    untagged: int = Query(0),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    key: str = Query(""),
    request: Request = None,
):
    """图库浏览接口（基于 DB，带元数据）：支持关键词/来源频道/尺寸/宽高比/日期筛选。"""
    _check_auth(key, request)
    base_url = str(request.base_url).rstrip("/") if request else ""
    # M-05：COUNT(*) 与分页查询（LIKE '%q%' / 日期 substr 均不可走索引）在
    # 万级图库上单次 50–300ms，连接生命周期整体挪进线程池执行
    def _query():
        conn = _db_conn()
        try:
            from .db import Database
            db = Database.from_conn(conn)
            return db.gallery_query(
                category=category,
                q=q,
                channel=channel,
                min_width=min_width,
                max_width=max_width,
                min_height=min_height,
                max_height=max_height,
                ratio=ratio,
                date_from=date_from,
                date_to=date_to,
                favorite=favorite,
                tag=tag,
                untagged=untagged,
                page=page,
                page_size=page_size,
            )
        finally:
            conn.close()
    items, total = await asyncio.to_thread(_query)

    pages = max(1, (total + page_size - 1) // page_size) if total else 0
    out_items = []
    for it in items:
        url, thumbnail_url = _gallery_media_urls(base_url, it["category"], it["file_path"])
        out_items.append({
            "id": it["id"],
            "file_id": _media_sub(it["category"], it["file_path"]),
            "category": it["category"],
            "channel": it["channel"],
            "channel_key": it["channel_key"],
            "filename": str(it["file_path"]).replace("\\", "/").rsplit("/", 1)[-1],
            "message_date": it["message_date"],
            "created_at": it["created_at"],
            "width": it["width"],
            "height": it["height"],
            "size": it["size"],
            "url": url,
            "thumbnail_url": thumbnail_url,
            "favorite": it["favorite"],
            "tags": it["tags"],
        })
    return JSONResponse({
        "items": out_items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    })


@web_app.get("/api/gallery/media")
async def api_gallery_media(
    id: int = Query(..., ge=1),
    request: Request = None,
):
    """刷新单张图片的签名地址，供停留过久的画廊页面恢复加载。"""
    _check_auth("", request)

    def _query():
        conn = _db_conn()
        try:
            return conn.execute(
                "SELECT category, file_path FROM images WHERE id=?", (id,)
            ).fetchone()
        finally:
            conn.close()

    row = await asyncio.to_thread(_query)
    if row is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    base_url = str(request.base_url).rstrip("/") if request else ""
    url, thumbnail_url = _gallery_media_urls(base_url, row["category"], row["file_path"])
    return JSONResponse({"code": 200, "data": {"url": url, "thumbnail_url": thumbnail_url}})


@web_app.post("/api/gallery/favorite")
async def api_gallery_favorite(payload: FavoriteIn, request: Request):
    """设置/取消收藏：{id, favorite}。需管理员登录。"""
    _check_write_auth(request)
    img_id = payload.id
    fav = payload.favorite
    conn = _db_conn_rw()
    try:
        from .db import Database
        db = Database.from_conn(conn)
        row = db.get_image(img_id)
        if row is None:
            raise HTTPException(status_code=404, detail="图片不存在")
        db.set_favorite(img_id, fav)
        return JSONResponse({"code": 200, "data": {"id": img_id, "favorite": fav}})
    finally:
        conn.close()


@web_app.post("/api/gallery/tags")
async def api_gallery_tags(payload: TagsIn, request: Request):
    """设置图片标签：{id, tags}，tags 为逗号分隔字符串。需管理员登录。"""
    _check_write_auth(request)
    img_id = payload.id
    conn = _db_conn_rw()
    try:
        from .db import Database
        db = Database.from_conn(conn)
        row = db.get_image(img_id)
        if row is None:
            raise HTTPException(status_code=404, detail="图片不存在")
        if payload.mode.strip().lower() == "remove":
            merged = db.remove_tags(img_id, payload.tags)
            return JSONResponse({"code": 200, "data": {"id": img_id, "tags": ",".join(merged)}})
        merged_tags = db.set_tags(img_id, payload.tags)
        return JSONResponse({"code": 200, "data": {"id": img_id, "tags": ",".join(merged_tags or [])}})
    finally:
        conn.close()


@web_app.post("/api/gallery/delete")
async def api_gallery_delete(payload: DeleteIn, request: Request):
    """批量删除图片（移入回收站，7 天内可在管理端恢复）：{ids: [...]}。需管理员登录。"""
    _check_write_auth(request)
    ids = payload.ids
    if not ids:
        raise HTTPException(status_code=400, detail="缺少 ids")
    result = await asyncio.to_thread(_recycle_gallery_images, ids)
    return JSONResponse({'code': 200, 'data': result})


def _recycle_gallery_images(ids):
    from .similar_review import recycle
    from .db import Database
    conn = _db_conn_rw()
    ok_ids, failed = [], []
    try:
        db = Database.from_conn(conn)
        for rid in ids:
            try:
                recycle(db, LIBRARY_DIR, THUMBS_DIR.parent, rid)
                ok_ids.append(rid)
            except Exception as exc:
                log.warning('移入回收站失败 id=%s: %s', rid, exc)
                failed.append({'id': rid, 'error': '移入回收站失败，请查看日志'})
    finally:
        conn.close()
    return {'ok': ok_ids, 'failed': failed}


@web_app.get("/api/gallery/groups")
async def api_gallery_groups(
    category: str = Query(""),
    group_by: str = Query("channel"),
    q: str = Query(""),
    key: str = Query(""),
    request: Request = None,
):
    """相册分组视图：按来源频道或按日期分组。"""
    _check_auth(key, request)
    base_url = str(request.base_url).rstrip("/") if request else ""
    conn = _db_conn()
    try:
        from .db import Database
        db = Database.from_conn(conn)
        groups = db.gallery_groups(category=category, group_by=group_by, q=q)
    finally:
        conn.close()

    out = []
    for g in groups:
        cover = ""
        if g["cover_file"]:
            sub = _media_sub(g.get("key") or "", g["cover_file"])
            cover = _signed_media_url(f"{base_url}/thumbs/{quote(sub, safe='/')}.webp")
        out.append({
            "key": g["key"],
            "name": g["name"],
            "count": g["count"],
            "cover": cover,
            "group_by": group_by,
        })
    return JSONResponse({"groups": out, "group_by": group_by})


@web_app.get("/api/gallery/meta")
async def api_gallery_meta(
    category: str = Query(""),
    key: str = Query(""),
    request: Request = None,
):
    """画廊元数据：可用来源频道列表、日期范围（供搜索/筛选控件使用）。"""
    _check_auth(key, request)
    # M-29：MIN/MAX(COALESCE(...)) 全表扫描在线程池执行
    def _build():
        conn = _db_conn()
        try:
            from .db import Database
            _meta_db = Database.from_conn(conn)
            return (
                _meta_db.gallery_meta_channels(category),
                _meta_db.gallery_meta_date_range(category),
            )
        finally:
            conn.close()
    channels, date_row = await asyncio.to_thread(_build)

    return JSONResponse({
        "channels": [
            {"key": r["key"], "name": r["title"] or r["key"], "count": int(r["count"])}
            for r in channels
        ],
        "date_min": date_row["dmin"][:10] if date_row and date_row["dmin"] else "",
        "date_max": date_row["dmax"][:10] if date_row and date_row["dmax"] else "",
    })


# TG 登录 API
# =========================================================
_SESSION_APPLIED_CALLBACK = None

def set_session_applied_callback(callback):
    global _SESSION_APPLIED_CALLBACK
    _SESSION_APPLIED_CALLBACK = callback
async def _apply_session_to_collector(login_id: str) -> bool:
    """登录成功后，把登录 session 文件复制为采集器 session 文件，并通知回调。"""
    try:
        src = SESSIONS_DIR / f"login_{login_id}.session"
        dst = SESSIONS_DIR / "tgcollector.session"
        if not src.exists():
            log.error("登录 session 文件不存在: %s", src)
            return False
        # 原子复制：先写临时文件再替换，避免读到半截 session 文件
        tmp = dst.with_suffix(".session.tmp")
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        log.warning("采集器 session 已复制: %s", dst)
    except Exception:
        log.exception("复制采集器 session 失败")
        return False
    if _SESSION_APPLIED_CALLBACK is not None:
        try:
            _SESSION_APPLIED_CALLBACK()
        except Exception:
            log.exception("触发 session 更新回调失败")
    return True
def _create_tg_client(session_name: str = "") -> "TelegramClient | None":
    if TelegramClient is None:
        return None
    if not TG_API_ID or not TG_API_HASH:
        return None
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    if session_name:
        session_path = str(SESSIONS_DIR / f"login_{session_name}")
    else:
        session_path = str(SESSIONS_DIR / f"login_{secrets.token_hex(8)}")
    proxy = _login_proxy()
    client = TelegramClient(
        session_path,
        TG_API_ID,
        TG_API_HASH,
        proxy=proxy,
        connection_retries=8,
        retry_delay=2,
    )
    return client
@web_app.get("/api/tg/login/qr")
async def tg_login_qr():
    if TelegramClient is None:
        raise HTTPException(status_code=500, detail="Telethon 未安装")
    if not TG_API_ID or not TG_API_HASH:
        raise HTTPException(status_code=500, detail="TG_API_ID / TG_API_HASH 未配置")
    login_id = secrets.token_hex(16)
    client = _create_tg_client(login_id)
    if client is None:
        raise HTTPException(status_code=500, detail="无法创建 TG 客户端")
    try:
        await client.connect()
        try:
            qr_login = await client.qr_login()
        except AttributeError:
            await _cleanup_login(login_id, client)
            raise HTTPException(
                status_code=500,
                detail="当前 telethon 版本不支持 QR 登录，请升级到 >=1.38",
            )
        qr_url = qr_login.url if hasattr(qr_login, "url") else str(qr_login)
        img = qrcode.make(qr_url)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        qr_b64 = base64.b64encode(buf.read()).decode()
        with _LOGIN_LOCK:
            _LOGIN_STATES[login_id] = {
                "client": client,
                "qr_login": qr_login,
                "type": "qr",
                "created_at": time.time(),
            }
        return JSONResponse({
            "code": 200,
            "data": {
                "login_id": login_id,
                "qr": f"data:image/png;base64,{qr_b64}",
            },
        })
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("QR 登录初始化失败")
        await _cleanup_login(login_id, client)
        raise HTTPException(status_code=500, detail=f"QR 登录失败: {exc}")
@web_app.get("/api/tg/login/qr/status")
async def tg_login_qr_status(login_id: str = Query(...)):
    await _expire_logins()
    with _LOGIN_LOCK:
        state = _LOGIN_STATES.get(login_id)
    if state is None:
        return JSONResponse({"code": 200, "data": {"status": "expired"}})
    client: TelegramClient = state["client"]
    if state["type"] != "qr":
        raise HTTPException(status_code=400, detail="登录类型不匹配")
    qr_login = state["qr_login"]
    try:
        if hasattr(qr_login, "expired") and qr_login.expired():
            await _cleanup_login(login_id)
            return JSONResponse({"code": 200, "data": {"status": "expired"}})
        if hasattr(qr_login, "wait"):
            try:
                user = await asyncio.wait_for(qr_login.wait(), timeout=0.5)
                if user:
                    session_str = StringSession.save(client.session)
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                    applied = await _apply_session_to_collector(login_id)
                    await _cleanup_login(login_id, remove_files=applied)
                    return JSONResponse({
                        "code": 200,
                        "data": {
                            "status": "success",
                            "session": _mask_session(session_str),
                            "user": str(user),
                            "applied": applied,
                        },
                    })
            except asyncio.TimeoutError:
                pass  # 0.5 秒内没人扫码是常态，下一轮继续报 waiting
            except Exception as exc:
                # L-01：非超时的 wait() 异常（二维码被撤销、授权被拒、连接断开）
                # 以前整吞并持续返回 waiting，用户只能看「等待扫码」到 600 秒过期。
                # 登录页已支持 status:error；同一 login_id 只记一次日志，
                # 免得 2 秒一轮的轮询把异常刷满容器日志。
                if not state.get("qr_wait_error"):
                    state["qr_wait_error"] = str(exc)
                    log.warning("QR 等待异常（login_id=%s）：%r", login_id, exc, exc_info=True)
                return JSONResponse({"code": 200, "data": {"status": "error", "msg": str(exc)}})
        return JSONResponse({"code": 200, "data": {"status": "waiting"}})
    except Exception as exc:
        log.exception("QR 状态查询失败")
        return JSONResponse({"code": 200, "data": {"status": "error", "msg": str(exc)}})
@web_app.post("/api/tg/login/phone")
async def tg_login_phone(phone: str = Query(...)):
    if TelegramClient is None:
        raise HTTPException(status_code=500, detail="Telethon 未安装")
    if not TG_API_ID or not TG_API_HASH:
        raise HTTPException(status_code=500, detail="TG_API_ID / TG_API_HASH 未配置")
    phone = re.sub(r"[^\d+]", "", phone)
    if not phone.startswith("+"):
        phone = "+" + phone
    login_id = secrets.token_hex(16)
    client = _create_tg_client(login_id)
    if client is None:
        raise HTTPException(status_code=500, detail="无法创建 TG 客户端")
    try:
        await client.connect()
        result = await client.send_code_request(phone)
        with _LOGIN_LOCK:
            _LOGIN_STATES[login_id] = {
                "client": client,
                "phone": phone,
                "phone_code_hash": result.phone_code_hash,
                "type": "phone",
                "created_at": time.time(),
            }
        return JSONResponse({
            "code": 200,
            "data": {
                "login_id": login_id,
                "phone": _mask_phone(phone),
                "timeout": getattr(result, "timeout", 120),
            },
        })
    except FloodWaitError as exc:
        await _cleanup_login(login_id, client)
        raise HTTPException(
            status_code=429,
            detail=f"请求频率过高，请等待 {exc.seconds} 秒",
        )
    except Exception as exc:
        log.exception("手机号登录发送失败")
        await _cleanup_login(login_id, client)
        raise HTTPException(status_code=500, detail=f"发送验证码失败: {exc}")
@web_app.post("/api/tg/login/verify")
async def tg_login_verify(
    login_id: str = Query(...),
    code: str = Query(...),
    password: str = Query(""),
):
    await _expire_logins()
    with _LOGIN_LOCK:
        state = _LOGIN_STATES.get(login_id)
    if state is None:
        raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
    if state["type"] != "phone":
        raise HTTPException(status_code=400, detail="登录类型不匹配")
    client: TelegramClient = state["client"]
    phone = state["phone"]
    phone_code_hash = state["phone_code_hash"]
    try:
        await client.connect()
        try:
            await client.sign_in(
                phone,
                code.strip(),
                phone_code_hash=phone_code_hash,
            )
        except SessionPasswordNeededError:
            if not password:
                raise HTTPException(
                    status_code=401,
                    detail="此账号已启用两步验证，请输入两步验证密码",
                )
            await client.sign_in(password=password)
        except PhoneCodeExpiredError:
            raise HTTPException(status_code=410, detail="验证码已过期，请重新获取")
        except PhoneCodeInvalidError:
            raise HTTPException(status_code=400, detail="验证码错误")
        session_str = StringSession.save(client.session)
        try:
            await client.disconnect()
        except Exception:
            pass
        applied = await _apply_session_to_collector(login_id)
        await _cleanup_login(login_id, remove_files=applied)
        return JSONResponse({
            "code": 200,
            "data": {
                "status": "success",
                "session": _mask_session(session_str),
                "applied": applied,
            },
        })
    except HTTPException:
        raise
    except FloodWaitError as exc:
        raise HTTPException(
            status_code=429,
            detail=f"请求频率过高，请等待 {exc.seconds} 秒",
        )
    except Exception as exc:
        log.exception("验证码验证失败")
        raise HTTPException(status_code=500, detail=f"登录失败: {exc}")
@web_app.post("/api/tg/login/cancel")
async def tg_login_cancel(login_id: str = Query(...)):
    await _cleanup_login(login_id)
    return JSONResponse({"code": 200, "msg": "已取消登录"})
async def _cleanup_login(login_id: str, client=None, *, remove_files=True) -> None:
    with _LOGIN_LOCK:
        state = _LOGIN_STATES.pop(login_id, None)
    client = state.get("client") if state else client
    if client is None:
        return
    try:
        await asyncio.wait_for(client.disconnect(), timeout=5)
        client.session.close()
    except Exception:
        log.warning("登录连接清理失败", exc_info=True)
        return
    # Only remove temporary sessions created by this login flow.
    if remove_files and re.fullmatch(r"[0-9a-f]{32}", login_id):
        for suffix in (".session", ".session-journal", ".session-wal", ".session-shm"):
            try:
                (SESSIONS_DIR / f"login_{login_id}{suffix}").unlink(missing_ok=True)
            except OSError:
                log.warning("临时登录文件清理失败", exc_info=True)

def _mask_session(session: str) -> str:
    if len(session) <= 16:
        return session[:4] + "****"
    return session[:8] + "****" + session[-4:]
def _mask_phone(phone: str) -> str:
    if len(phone) <= 5:
        return phone[:2] + "***"
    return phone[:3] + "****" + phone[-3:]
# =========================================================
# 会话信息
# =========================================================

@web_app.get("/api/tg/session/info")
async def tg_session_info():
    info = {
        "api_id": TG_API_ID,
        "api_hash_configured": bool(TG_API_HASH),
        "session_dir": str(SESSIONS_DIR),
    }
    return JSONResponse({"code": 200, "data": info})
# =========================================================
# 静态文件服务
# =========================================================
from .gallery_html import GALLERY_HTML
from .login_html import LOGIN_HTML
from .index_html import INDEX_HTML
def _library_static_files():
    """`/images` 的静态服务：非白名单扩展名一律 404（M-28）。

    图库目录是 NAS 共享盘，任何人都可能往里落一个 `.html`；默认 StaticFiles 会按扩展名
    推断 Content-Type 原样吐出去，图库域名就变成同源 XSS 面。404 而不是 200+文本，是
    为了让这种文件对外完全不存在的形态出现。
    """
    from fastapi import HTTPException
    from fastapi.staticfiles import StaticFiles

    class LibraryStaticFiles(StaticFiles):
        async def get_response(self, path, scope):
            if not is_image_name(path):
                raise HTTPException(status_code=404)
            return await super().get_response(path, scope)

    return LibraryStaticFiles(directory=str(LIBRARY_DIR), check_dir=False)


if LIBRARY_DIR.is_dir():
    try:
        web_app.mount(
            "/images",
            _library_static_files(),
            name="images",
        )
    except Exception:
        log.warning("无法访问图库静态目录: %s", LIBRARY_DIR)


@web_app.get("/thumbs/{thumb_path:path}")
async def gallery_thumbnail(thumb_path: str):
    """缩略图懒生成 + 缓存：/thumbs/<原图相对路径>.webp"""
    from fastapi.responses import FileResponse
    from .thumbs import (
        LAZY_THUMB_TIMEOUT,
        original_from_thumb,
        request_lazy_thumbnail,
        thumbnail_dst,
    )

    src = original_from_thumb(THUMBS_DIR, LIBRARY_DIR, thumb_path)
    if src is None or not os.path.isfile(src):
        raise HTTPException(status_code=404, detail="thumbnail not found")
    dst = thumbnail_dst(THUMBS_DIR, os.path.relpath(src, LIBRARY_DIR))
    failed_marker = dst + ".failed"
    if not os.path.isfile(dst):
        # 负缓存：曾生成失败的源图（损坏/不支持）不再每次访问重跑解码，
        # 源图 mtime 变化（被替换/修复）后标记自动失效重试
        if os.path.isfile(failed_marker):
            try:
                if os.path.getmtime(failed_marker) >= os.path.getmtime(src):
                    raise HTTPException(status_code=404, detail="thumbnail unavailable")
            except OSError:
                pass
        # M-18：懒生成走独立有界通道（专用线程池 + 槽位信号量），不再压事件循环
        # 默认执行器；通道满或解码超时快速失败回 503 + Retry-After，让浏览器稍后
        # 重试，而不是把请求挂在一个不知何时开始的解码上。
        queued = request_lazy_thumbnail(src, dst)
        if queued is None:
            raise HTTPException(
                status_code=503,
                detail="thumbnail lane saturated",
                headers={"Retry-After": "2"},
            )
        future, lane = queued
        try:
            try:
                await asyncio.wait_for(asyncio.wrap_future(future), timeout=LAZY_THUMB_TIMEOUT)
            except asyncio.TimeoutError:
                future.cancel()
                raise HTTPException(
                    status_code=503,
                    detail="thumbnail generate timeout",
                    headers={"Retry-After": "5"},
                ) from None
        finally:
            lane.release()
        if not os.path.isfile(dst):
            try:
                with open(failed_marker, "w") as _f:
                    pass
            except OSError:
                pass
            raise HTTPException(status_code=500, detail="thumbnail generate failed")
    return FileResponse(
        dst,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=3600"},
    )
@web_app.get("/gallery", response_class=HTMLResponse)
async def gallery_page():
    return _public_html(GALLERY_HTML)

@web_app.get("/tg/login", response_class=HTMLResponse)
async def tg_login_page():
    return _public_html(LOGIN_HTML)

@web_app.get("/", response_class=HTMLResponse)
async def index_page():
    return _public_html(INDEX_HTML)
# Phase 2（REFACTOR_AND_GPU_PLAN §4.2.4）：门户 / 图库 / TG 登录三个公开页
# 原先裸 HTMLResponse 无任何安全头；现与控制台登录页（admin_web.SECURITY_HEADERS）
# 同一口径。script-src 'self' 是硬边界——三个页面的内联脚本/内联事件处理器
# 已在本阶段全部外移或改事件委托；style-src 保留 'unsafe-inline' 与管理页一致。
_PUBLIC_PAGE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
}


def _public_html(markup: str) -> HTMLResponse:
    return HTMLResponse(markup, headers=_PUBLIC_PAGE_HEADERS)


# =========================================================
# uvicorn 启动辅助
# =========================================================

def mount_admin_router(admin_server):
    """将 AdminServer 路由挂载到 web_app。"""
    from .admin_web import build_admin_router
    admin_router = build_admin_router(admin_server)
    web_app.include_router(admin_router)
def start_webapi(
    host: str = "0.0.0.0",
    port: int = DEFAULT_PROXY_PORT,
    on_session_updated=None,
) -> threading.Thread:
    """在独立后台线程中启动 uvicorn 服务器。"""
    if on_session_updated is not None:
        set_session_applied_callback(on_session_updated)
    import uvicorn
    config = uvicorn.Config(
        web_app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        name="webapi-uvicorn",
        daemon=True,
    )
    thread.start()
    log.info("Web API 服务已启动: http://%s:%s", host, port)
    return thread
