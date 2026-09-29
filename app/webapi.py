"""统一 Web API：图库浏览、TG 登录、TG API 代理服务
合并原 myapi 的图库浏览功能和独立的 TG 扫码/手机号登录功能。
提供 Telegram Bot API 的 HTTP 反向代理。
"""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager, suppress
import base64
import io
import logging
import os
import random
import re
import secrets
import shutil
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
        path = Path(os.getenv('TG_CONFIG', '/app/config.yaml'))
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
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
# 图库目录（与采集器使用同一个 library）
LIBRARY_DIR = Path(os.getenv("TG_LIBRARY_DIR", os.path.join(
    os.getenv("TG_DATA_DIR", "/data"),
    "library",
))).resolve()

# 缩略图目录（与原图相对路径一致，文件名追加 .webp）
THUMBS_DIR = Path(os.getenv("TG_DATA_DIR", "/data")) / "thumbs"
# 会话存储目录
SESSIONS_DIR = Path(os.getenv("TG_DATA_DIR", "/data")) / "sessions"
# TG API 凭据
TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "")
# TG ?????????????????
TG_LOGIN_PROXY = os.getenv("TG_LOGIN_PROXY", "socks5://192.168.31.96:7890")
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


@web_app.get('/admin.css', include_in_schema=False)
def _serve_admin_css():
    _p = os.path.join(ADMIN_STATIC_DIR, 'admin.css')
    try:
        with open(_p, 'rb') as _f:
            return Response(content=_f.read(), media_type='text/css; charset=utf-8')
    except OSError:
        return Response(content='', media_type='text/css')


@web_app.get('/admin.js', include_in_schema=False)
def _serve_admin_js():
    _p = os.path.join(ADMIN_STATIC_DIR, 'admin.js')
    try:
        with open(_p, 'rb') as _f:
            return Response(content=_f.read(), media_type='application/javascript; charset=utf-8')
    except OSError:
        return Response(content='', media_type='application/javascript')

@web_app.get('/admin-theme.js', include_in_schema=False)
def _serve_admin_theme_js():
    _p = os.path.join(ADMIN_STATIC_DIR, 'admin-theme.js')
    try:
        with open(_p, 'rb') as _f:
            return Response(content=_f.read(), media_type='application/javascript; charset=utf-8')
    except OSError:
        return Response(content='', media_type='application/javascript')

# =========================================================
# 认证相关
# =========================================================

def _format_bytes(size: float) -> str:
    if not isinstance(size, (int, float)) or size < 0:
        return "\u2014"
    if size == 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    unit_idx = 0
    while size >= 1024 and unit_idx < len(units) - 1:
        size /= 1024
        unit_idx += 1
    if unit_idx == 0 or size >= 100:
        return f"{int(round(size))} {units[unit_idx]}"
    if size >= 10:
        return f"{size:.1f} {units[unit_idx]}"
    return f"{size:.2f} {units[unit_idx]}"
def _image_files(directory: Path) -> list[str]:
    try:
        files = sorted(
            f for f in os.listdir(directory)
            if os.path.isfile(os.path.join(directory, f))
            and f.lower().endswith(IMAGE_EXTENSIONS)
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
    """???????"""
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
        pass
    return _parse_proxy(TG_LOGIN_PROXY)
def _check_api_key(key: str) -> None:
    if not key or not hmac.compare_digest(key, _public_api_key()):
        raise HTTPException(status_code=403, detail="API Key 错误")
# --- Admin session cookie verification (shared with admin_web.py) ---
SESSION_COOKIE = "tg_admin_session"

def _admin_session_secret() -> bytes:
    password = os.getenv("TG_ADMIN_PASSWORD", "")
    if not password:
        return b""
    return hashlib.sha256(("tgadmin-session:" + password).encode("utf-8")).digest()
def _verify_admin_session(request: Request) -> bool:
    """Check if the request carries a valid admin session cookie."""
    if request is None:
        return False
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        return False
    try:
        payload, sig = token.rsplit(".", 1)
        secret = _admin_session_secret()
        if not secret:
            return False
        expect = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expect):
            return False
        _user, expiry = payload.rsplit(".", 1)
        return int(expiry) >= int(time.time())
    except Exception:
        return False
def _check_auth(key: str, request: Request = None) -> None:
    """Authenticate via admin session cookie or API key (cookie preferred)."""
    if request is not None and _verify_admin_session(request):
        return
    key = key or (request.headers.get("X-API-Key", "") if request else "")
    if key and hmac.compare_digest(key, _public_api_key()):
        return
    raise HTTPException(status_code=403, detail="需要登录管理控制台或提供有效 API Key")
def _check_write_auth(request: Request) -> None:
    if not _verify_admin_session(request):
        raise HTTPException(status_code=403, detail='修改图库需要登录管理控制台；API Key 仅限读取')
    origin = request.headers.get('origin')
    if origin and urlsplit(origin).netloc != request.url.netloc:
        raise HTTPException(status_code=403, detail='拒绝跨站写入')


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


@web_app.middleware('http')
async def protect_media(request: Request, call_next):
    path = request.url.path
    if path.startswith('/api/tg/') and not _verify_admin_session(request):
        return JSONResponse({'detail': 'Telegram 账号管理需要管理员登录'}, status_code=403)
    if path.startswith(('/images/', '/thumbs/')):
        authorized = _verify_admin_session(request)
        if not authorized:
            key = request.query_params.get('key', '') or request.headers.get('X-API-Key', '')
            authorized = bool(key and hmac.compare_digest(key, _public_api_key()))
        if not authorized:
            try:
                expires = int(request.query_params.get('expires', '0'))
                authorized = (int(time.time()) <= expires <= int(time.time()) + 900
                    and hmac.compare_digest(request.query_params.get('sig', ''), _media_signature(path, expires)))
            except (ValueError, OverflowError):
                authorized = False
        if not authorized:
            return JSONResponse({'detail': '图片链接无效或已过期，请重新加载图库'}, status_code=403,
                                headers={'Cache-Control': 'private, no-store'})
    response = await call_next(request)
    if path.startswith(('/images/', '/thumbs/', '/api/', '/admin')):
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Referrer-Policy'] = 'same-origin'
    return response


# =========================================================
@web_app.get('/api/version')
async def api_version(request: Request, key: str = Query('')):
    _check_auth(key, request)
    from .version import build_info
    return build_info()


@web_app.get("/api/health")
async def api_health():
    return JSONResponse({"code": 200, "msg": "图库 API 服务正常"})
@web_app.get("/api/types")
async def api_types(key: str = Query(""), tag: str = Query(""), request: Request = None):
    _check_auth(key, request)
    if tag:
        # 按 AI 标签返回含该标签图片的分类目录
        categories = []
        conn = _db_conn()
        try:
            rows = conn.execute(
                """SELECT DISTINCT i.category
                   FROM image_tag_sources s
                   JOIN images i ON i.id=s.image_id
                   WHERE i.status='active' AND s.tag=? AND i.category!=''
                   ORDER BY i.category""",
                (str(tag),),
            ).fetchall()
            categories = [r[0] for r in rows]
        finally:
            conn.close()
        return JSONResponse({"code": 200, "data": categories})
    categories = []
    try:
        for name in sorted(os.listdir(LIBRARY_DIR)):
            path = LIBRARY_DIR / name
            if not path.is_dir() or name.startswith("."):
                continue
            categories.append(name)
    except OSError:
        pass
    return JSONResponse({"code": 200, "data": categories})
@web_app.get("/api/tags")
async def api_tags(limit: int = Query(50, ge=1, le=200), key: str = Query(""), request: Request = None):
    """热门 AI 标签：统计 images.tags 逗号拆分后的出现次数，按数量降序。"""
    _check_auth(key, request)
    conn = _db_conn()
    counter = {}
    try:
        rows = conn.execute(
            "SELECT tags FROM images WHERE status='active' AND tags!=''"
        ).fetchall()
        for (tags,) in rows:
            for t in str(tags).split(","):
                t = t.strip()
                if t:
                    counter[t] = counter.get(t, 0) + 1
    finally:
        conn.close()
    items = [{"tag": k, "count": v} for k, v in counter.items()]
    items.sort(key=lambda x: (x["count"], x["tag"]), reverse=True)
    # 过滤 config.yaml gallery_tags.hide 中配置的隐藏标签（画廊菜单不显示）
    try:
        import yaml
        cfg = yaml.safe_load(open(os.getenv("TG_CONFIG", "/app/config.yaml"), encoding="utf-8")) or {}
        hidden = set(cfg.get("gallery_tags", {}).get("hide", []) or [])
        if hidden:
            items = [x for x in items if x["tag"] not in hidden]
    except Exception:
        pass
    return JSONResponse({"code": 200, "data": items[:limit]})

@web_app.get("/api/categories")
async def api_categories(api_key: str = Query(""), request: Request = None):
    """公开分类清单：目录分类 + AI 标签分类（供 sillygirl 等脚本自动适配）。
    每个分类带 kind(category/tag)、count、随机图 url（相对路径，需拼 base_url）。"""
    expected = _public_api_key()
    provided = api_key
    if not provided and request is not None:
        provided = request.headers.get("X-API-Key", "")
    if not provided or not hmac.compare_digest(provided, expected):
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
    conn = _db_conn()
    counter = {}
    try:
        rows = conn.execute(
            "SELECT tags FROM images WHERE status='active' AND tags!=''"
        ).fetchall()
        for (tags,) in rows:
            for t in str(tags).split(","):
                t = t.strip()
                if t:
                    counter[t] = counter.get(t, 0) + 1
    finally:
        conn.close()
    items = [{"tag": k, "count": v} for k, v in counter.items()]
    items.sort(key=lambda x: (x["count"], x["tag"]), reverse=True)
    hidden = set()
    try:
        import yaml
        cfg = yaml.safe_load(open(os.getenv("TG_CONFIG", "/app/config.yaml"), encoding="utf-8")) or {}
        hidden = set(cfg.get("gallery_tags", {}).get("hide", []) or [])
    except Exception:
        pass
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



@web_app.get("/api/stats")
async def api_stats(key: str = Query(""), request: Request = None):
    _check_auth(key, request)
    categories = []
    total_count = 0
    total_size = 0
    try:
        for name in sorted(os.listdir(LIBRARY_DIR)):
            folder = LIBRARY_DIR / name
            if not folder.is_dir() or name.startswith("."):
                continue
            count = 0
            size = 0
            for filename in _image_files(folder):
                file_path = folder / filename
                count += 1
                try:
                    size += file_path.stat().st_size
                except OSError:
                    count -= 1
            categories.append({"name": name, "count": count, "size": size})
            total_count += count
            total_size += size
    except OSError:
        pass
    return JSONResponse({
        "code": 200,
        "data": {
            "categories": categories,
            "total": {"count": total_count, "size": total_size},
        },
    })
@web_app.get("/api/stats/analytics")
async def api_stats_analytics(
    days: int = Query(14, ge=1, le=90),
    key: str = Query(""),
    request: Request = None,
):
    """图库统计分析：分类占比 / 每日入库趋势 / 频道热度排行。"""
    _check_auth(key, request)
    conn = _db_conn()
    try:
        from .db import Database
        db = Database.from_conn(conn)
        data = db.analytics(trend_days=days)
    finally:
        conn.close()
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
    files = _image_files(folder)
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
    category 非空时限定分类；exclude_set 非空时排除分类（未指定 category 时生效）。"""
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
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    pool = []
    for (fp,) in rows:
        fp = (fp or "").replace("\\", "/")
        parts = fp.split("/")
        if len(parts) >= 2 and parts[0] and parts[-1]:
            pool.append((parts[0], parts[-1]))
    if not pool:
        return []
    n = min(int(count or 1), len(pool))
    return random.sample(pool, n)


_RATE_LIMIT_RATE = 120      # 每分钟最大请求数
_RATE_LIMIT_WINDOW = 60
_RATE_BUCKETS = {}          # ip -> [ts1, ts2, ...]


def _rate_limit(ip, rate=_RATE_LIMIT_RATE, window=_RATE_LIMIT_WINDOW):
    """滑动窗口限流：超限返回 True。"""
    import time as _t
    now = _t.time()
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
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="API Key 错误")

    # 防刷：同一 IP 每分钟请求数限制
    if request is not None:
        ip = request.client.host if request.client else "unknown"
        if _rate_limit(ip):
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试。")

    exclude_set = set(x.strip() for x in exclude.split(",") if x.strip())

    # 按 AI 标签（DB tags）随机出图：tag 优先走数据库查询，多标签不受目录限制
    if tag:
        tag_pool = _random_by_tag(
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
                "url": _signed_media_url(f"{base_url}/images/{quote(cat, safe='')}/{quote(fn, safe='')}"),
            })
        if format == "json":
            if len(items) == 1:
                it = items[0]
                return JSONResponse({"code": 200, "msg": "success", "data": {"category": it["category"], "filename": it["filename"], "url": it["url"]}})
            return JSONResponse({"code": 200, "msg": "success", "count": len(items), "data": {"items": items}})
        return RedirectResponse(url=items[0]["url"], status_code=302)


    category = _safe_category(type) if type else ""
    folders = []
    if category:
        folder = LIBRARY_DIR / category
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="分类不存在")
        folders = [folder]
    else:
        try:
            dirs = sorted(d for d in LIBRARY_DIR.iterdir() if d.is_dir() and not d.name.startswith("."))
        except OSError:
            dirs = []
        for d in random.sample(dirs, len(dirs)):
            if d.name in exclude_set:
                continue
            if _image_files(d):
                folders.append(d)
        if not folders:
            raise HTTPException(status_code=404, detail="图库中没有图片")

    pool = []
    for folder in folders:
        for fn in _image_files(folder):
            pool.append((folder.name, fn))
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
            "url": _signed_media_url(f"{base_url}/images/{quote(cat, safe='')}/{quote(fn, safe='')}"),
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
    try:
        dirs = sorted(d for d in LIBRARY_DIR.iterdir() if d.is_dir() and not d.name.startswith("."))
    except OSError:
        dirs = []
    pool = []
    for d in dirs:
        for fn in _image_files(d):
            pool.append((d.name, fn))
    if not pool:
        raise HTTPException(status_code=404, detail="图库中没有图片")
    cat, fn = random.choice(pool)
    base_url = str(request.base_url).rstrip("/") if request else ""
    url = _signed_media_url(f"{base_url}/images/{quote(cat, safe='')}/{quote(fn, safe='')}")
    return RedirectResponse(url=url, status_code=302)

@web_app.get("/api/list")
async def api_list(
    type: str = Query(""),
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
    key: str = Query(""),
    request: Request = None,
):
    _check_auth(key, request)
    base_url = str(request.base_url).rstrip("/") if request else ""
    if type:
        category = _safe_category(type)
        folders = [category]
    else:
        try:
            folders = sorted(
                name for name in os.listdir(LIBRARY_DIR)
                if (LIBRARY_DIR / name).is_dir() and not name.startswith(".")
            )
        except OSError:
            folders = []
    all_images = []
    for folder_name in folders:
        folder = LIBRARY_DIR / folder_name
        for filename in _image_files(folder):
            file_path = folder / filename
            try:
                file_size = file_path.stat().st_size
            except OSError:
                file_size = 0
            encoded_cat = quote(folder_name, safe="")
            encoded_file = quote(filename, safe="")
            all_images.append({
                "category": folder_name,
                "filename": filename,
                "url": _signed_media_url(f"{base_url}/images/{encoded_cat}/{encoded_file}"),
                "size": file_size,
            })
    total = len(all_images)
    start_pos = (page - 1) * per_page
    page_items = all_images[start_pos:start_pos + per_page]
    return JSONResponse({
        "code": 200,
        "data": {
            "items": page_items,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": max(1, (total + per_page - 1) // per_page) if total else 0,
        },
    })
@web_app.get("/api/images")
async def api_images(
    category: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    key: str = Query(""),
    request: Request = None,
):
    """分页图片列表接口。category 为空时返回全部分类。"""
    _check_auth(key, request)
    base_url = str(request.base_url).rstrip("/") if request else ""
    if category:
        folder_name = _safe_category(category)
        folders = [folder_name]
    else:
        try:
            folders = sorted(
                name for name in os.listdir(LIBRARY_DIR)
                if (LIBRARY_DIR / name).is_dir() and not name.startswith(".")
            )
        except OSError:
            folders = []
    # 先只收集目录项(listdir 开销小)，仅对当前页做 stat 与签名：
    # 避免图库上万张时每翻一页都对全库 stat + 生成签名 URL。
    all_paths = []
    for folder_name in folders:
        for filename in _image_files(LIBRARY_DIR / folder_name):
            all_paths.append((folder_name, filename))
    total = len(all_paths)
    pages = max(1, (total + page_size - 1) // page_size) if total else 0
    start_pos = (page - 1) * page_size
    page_items = []
    for folder_name, filename in all_paths[start_pos:start_pos + page_size]:
        file_path = LIBRARY_DIR / folder_name / filename
        try:
            file_size = file_path.stat().st_size
        except OSError:
            file_size = 0
        encoded_cat = quote(folder_name, safe="")
        encoded_file = quote(filename, safe="")
        file_id = f"{encoded_cat}/{encoded_file}"
        url = _signed_media_url(f"{base_url}/images/{file_id}")
        page_items.append({
            "file_id": file_id,
            "category": folder_name,
            "filename": filename,
            "url": url,
            "thumbnail_url": url,
            "size": file_size,
        })
    return JSONResponse({
        "items": page_items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": pages,
    })
# =========================================================
# 图库高级查询（DB 驱动）：搜索 / 高级筛选 / 相册分组
# =========================================================

def _db_conn():
    """打开只读数据库连接（WAL 模式支持并发读取）。"""
    import sqlite3
    db_path = os.path.join(os.getenv("TG_DATA_DIR", "/data"), "collector.db")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def _db_conn_rw():
    """打开可写数据库连接（收藏/标签等写操作使用）。"""
    import sqlite3
    db_path = os.path.join(os.getenv("TG_DATA_DIR", "/data"), "collector.db")
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


PWA_SW_B64 = "c2VsZi5hZGRFdmVudExpc3RlbmVyKCdpbnN0YWxsJyxlPT5zZWxmLnNraXBXYWl0aW5nKCkpOwpzZWxmLmFkZEV2ZW50TGlzdGVuZXIoJ2FjdGl2YXRlJyxlPT5lLndhaXRVbnRpbChjYWNoZXMua2V5cygpLnRoZW4oa2V5cz0+UHJvbWlzZS5hbGwoa2V5cy5maWx0ZXIoaz0+ay5zdGFydHNXaXRoKCd0Zy1nYWxsZXJ5JykpLm1hcChrPT5jYWNoZXMuZGVsZXRlKGspKSkpLnRoZW4oKCk9PnNlbGYuY2xpZW50cy5jbGFpbSgpKSkpOwovLyBOZXR3b3JrLW9ubHk6IHByb3RlY3RlZCBpbWFnZXMsIEFQSSByZXN1bHRzIGFuZCBhZG1pbiBwYWdlcyBhcmUgbmV2ZXIgY2FjaGVkLgo="

MANIFEST_JSON = {
    "name": "TG 私人图库",
    "short_name": "TG图库",
    "description": "Telegram 图片收藏画廊",
    "start_url": "/gallery",
    "scope": "/",
    "display": "standalone",
    "orientation": "any",
    "theme_color": "#0b0d12",
    "background_color": "#0b0d12",
    "icons": [
        {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}
    ],
}

PWA_ICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" rx="112" fill="#0b0d12"/><rect x="64" y="64" width="384" height="384" rx="84" fill="none" stroke="#f1c453" stroke-width="28"/><text x="256" y="330" font-family="Arial, sans-serif" font-size="230" font-weight="700" fill="#f1c453" text-anchor="middle">TG</text></svg>'


@web_app.get("/manifest.webmanifest")
async def pwa_manifest():
    from fastapi.responses import JSONResponse as _JR
    return _JR(MANIFEST_JSON)


@web_app.get("/sw.js")
async def pwa_sw():
    import base64 as _b64
    from fastapi.responses import Response as _Resp
    return _Resp(
        content=_b64.b64decode(PWA_SW_B64).decode("utf-8"),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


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
    conn = _db_conn()
    try:
        from .db import Database
        db = Database.from_conn(conn)
        items, total = db.gallery_query(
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

    pages = max(1, (total + page_size - 1) // page_size) if total else 0
    out_items = []
    for it in items:
        cat = quote(str(it["category"]), safe="")
        fp = str(it["file_path"]).replace("\\", "/")
        # file_path 形如 category/xxx.jpg，直接用于 /images 路径
        if "/" in fp:
            sub = fp
        else:
            sub = f"{cat}/{quote(fp, safe='')}"
        url = _signed_media_url(f"{base_url}/images/{quote(sub, safe='/')}")
        out_items.append({
            "id": it["id"],
            "file_id": sub,
            "category": it["category"],
            "channel": it["channel"],
            "channel_key": it["channel_key"],
            "filename": fp.rsplit("/", 1)[-1],
            "message_date": it["message_date"],
            "created_at": it["created_at"],
            "width": it["width"],
            "height": it["height"],
            "size": it["size"],
            "url": url,
            "thumbnail_url": _signed_media_url(f"{base_url}/thumbs/{quote(sub, safe='/')}.webp"),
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
            fp = g['cover_file'].replace('\\', '/')
            if "/" in fp:
                sub = fp
            else:
                cat = quote(str(g.get("key") or ""), safe="")
                sub = f"{cat}/{quote(fp, safe='')}"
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
    conn = _db_conn()
    try:
        from .db import Database
        _meta_db = Database.from_conn(conn)
        channels = _meta_db.gallery_meta_channels(category)
        date_row = _meta_db.gallery_meta_date_range(category)
    finally:
        conn.close()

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
                pass
            except Exception:
                pass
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
if LIBRARY_DIR.is_dir():
    try:
        from fastapi.staticfiles import StaticFiles
        web_app.mount(
            "/images",
            StaticFiles(directory=str(LIBRARY_DIR), check_dir=False),
            name="images",
        )
    except Exception:
        log.warning("无法访问图库静态目录: %s", LIBRARY_DIR)


@web_app.get("/thumbs/{thumb_path:path}")
async def gallery_thumbnail(thumb_path: str):
    """缩略图懒生成 + 缓存：/thumbs/<原图相对路径>.webp"""
    from fastapi.responses import FileResponse
    from .thumbs import ensure_thumbnail, original_from_thumb, thumbnail_dst

    src = original_from_thumb(THUMBS_DIR, LIBRARY_DIR, thumb_path)
    if src is None or not os.path.isfile(src):
        raise HTTPException(status_code=404, detail="thumbnail not found")
    dst = thumbnail_dst(THUMBS_DIR, os.path.relpath(src, LIBRARY_DIR))
    if not os.path.isfile(dst):
        dst = await asyncio.to_thread(ensure_thumbnail, src, dst) or dst
        if not os.path.isfile(dst):
            raise HTTPException(status_code=500, detail="thumbnail generate failed")
    return FileResponse(
        dst,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )
@web_app.get("/gallery", response_class=HTMLResponse)
async def gallery_page():
    return HTMLResponse(GALLERY_HTML)
@web_app.get("/tg/login", response_class=HTMLResponse)
async def tg_login_page():
    return HTMLResponse(LOGIN_HTML)
@web_app.get("/", response_class=HTMLResponse)
async def index_page():
    return HTMLResponse(INDEX_HTML)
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
