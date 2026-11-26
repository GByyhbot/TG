# -*- coding: utf-8 -*-
"""L14 重做（批次 7 第 6 项）：自写 content-type 白名单的 gzip 中间件。

为什么不用 `starlette.middleware.gzip.GZipMiddleware`（批次 4 撤回 L14 的原因，见 §16）：
批次 4 当时的镜像 pin 是 `fastapi==0.115.12` → starlette 0.46.x，那个版本的
`DEFAULT_EXCLUDED_CONTENT_TYPES` 只有 `("text/event-stream",)`，构造参数也不接受排除表，
判定是 `content_type.startswith(排除表)`。挂上去等于给 1 核容器安排给 JPEG/WebP/缩略图/视频
逐张压缩的活。本机装的 starlette 1.6 有长排除表，所以本地测不出这个问题——这条差异本身就是
「不能拿本机 site-packages 当依据」的实例。

本模块的三条硬要求：

1. **白名单而不是黑名单**：只有明确列出的文本类型才压。将来新增 `video/*`、`font/*`、
   二进制下载都不需要回来改这里，也不会被静默纳入压缩。
2. **不合格的回答原样通过，一次拷贝都不做**（`image/jpeg` 走的是 passthrough 分支，
   不是「压完再丢掉」）。Starlette 的 `BaseHTTPMiddleware` 会把响应体按块转发，本中间件
   直接挂在 ASGI 层，图片路径不缓冲。
3. **缓冲有上限**（`MAX_BUFFER`）：只有准备压的文本响应才进缓冲，超过上限直接原样流出去，
   避免一个异常大的 JSON 把 1 GiB 容器顶到 swap。

实测（2026-11-26，本机 CPython，`gzip.compress` 单轮）：`admin.css` 64237→16646（25.9%，1.0ms）、
画廊 HTML 81477→21620（26.5%，1.7ms）、`admin.js` 28618→8902（31.1%，0.7ms）；
level 9 比 level 6 只多省 0.6 个百分点却慢约 40%，所以取 6。
"""
import gzip

# 明确可压的内容类型前缀。`text/` 覆盖 text/html、text/css、text/csv 与页面脚本；
# 脚本在不同版本里的 MIME 名不一致，三种都列上。
COMPRESSIBLE_PREFIXES = (
    'text/',
    'application/json',
    'application/javascript',
    'application/x-javascript',
    'text/javascript',
    'application/manifest+json',
    'application/xml',
    'text/xml',
    'image/svg+xml',
)
# 前缀命中但仍不能压：SSE 是长连接流，压完会让事件攒在窗口里不到达前端。
COMPRESSIBLE_DENY = ('text/event-stream',)

MINIMUM_SIZE = 1024        # 小于这个尺寸不值得付 CPU（gzip 头本身要 ~20 字节）
MAX_BUFFER = 262144        # 256 KiB：当前最大的文本响应是画廊 HTML（81 KB），留 3 倍余量
COMPRESS_LEVEL = 6

_SKIP_STATUSES = (204, 304)


def _header(headers, name):
    """ASGI 头是 latin-1 的 (bytes, bytes) 列表；同名多头取第一个非空值。"""
    want = name.encode('latin-1')
    for key, value in headers:
        if key.lower() == want:
            return value.decode('latin-1')
    return ''


def wants_gzip(accept_encoding):
    """按 RFC 9110 的 token;q= 规则判定：`gzip;q=0` 与 `*;q=0` 都算不接受。"""
    star = False
    for part in (accept_encoding or '').split(','):
        token, _, params = part.strip().partition(';')
        token = token.strip().lower()
        quality = 1.0
        for item in params.split(';'):
            key, _, value = item.strip().partition('=')
            if key.lower() == 'q':
                try:
                    quality = float(value)
                except ValueError:
                    quality = 1.0
        if token == 'gzip':
            return quality > 0
        if token == '*':
            star = star or quality > 0
    return star


def is_compressible(content_type):
    """去掉 `; charset=` 之后的 MIME 主体是否在白名单里。"""
    base = (content_type or '').split(';')[0].strip().lower()
    if not base or base in COMPRESSIBLE_DENY:
        return False
    return base.startswith(COMPRESSIBLE_PREFIXES)


def _replace_header(headers, name, value):
    """原地替换同名头（保持位置），没有则追加。"""
    want = name.lower().encode('latin-1')
    encoded = (name.encode('latin-1'), value.encode('latin-1'))
    out = []
    replaced = False
    for key, raw in headers:
        if key.lower() == want:
            if not replaced:
                out.append(encoded)
                replaced = True
            continue
        out.append((key, raw))
    if not replaced:
        out.append(encoded)
    return out


def _merge_vary(headers, extra='Accept-Encoding'):
    existing = _header(headers, 'vary')
    if not existing:
        return _replace_header(headers, 'vary', extra)
    parts = [p.strip() for p in existing.split(',')]
    if any(p.lower() == 'accept-encoding' or p == '*' for p in parts):
        return list(headers)
    return _replace_header(headers, 'vary', existing.rstrip() + ', ' + extra)


class TextCompressionMiddleware:
    """纯 ASGI 中间件：白名单内的文本响应改走 gzip，其余原样透传。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not wants_gzip(_header(scope.get('headers', []), 'accept-encoding')):
            await self.app(scope, receive, send)
            return

        state = {'start': None, 'buffering': False, 'chunks': [], 'size': 0}

        async def send_wrapper(message):
            kind = message['type']
            if kind == 'http.response.start':
                headers = list(message.get('headers') or [])
                status = int(message.get('status') or 0)
                content_type = _header(headers, 'content-type')
                eligible = (status not in _SKIP_STATUSES
                            and not _header(headers, 'content-encoding')
                            and not _header(headers, 'content-range')
                            and is_compressible(content_type))
                state['start'] = message
                state['buffering'] = eligible
                if not eligible:
                    await send(message)          # 图片/视频/已编码：一个字节都不碰
                return

            if kind != 'http.response.body' or not state['buffering']:
                await send(message)
                return

            chunk = message.get('body') or b''
            last = not message.get('more_body', False)
            state['chunks'].append(chunk)
            state['size'] += len(chunk)

            if state['size'] > MAX_BUFFER:
                # 缓冲超上限：原样放行。声明过的 Content-Length 与逐块转发的字节仍然一致。
                state['buffering'] = False
                parts, state['chunks'] = state['chunks'], []
                await send(dict(state['start']))
                for index, part in enumerate(parts):
                    more = (index < len(parts) - 1) or not last
                    await send({'type': 'http.response.body', 'body': part, 'more_body': more})
                return

            if not last:
                return                            # 等完整响应体再决定压不压

            raw = b''.join(state['chunks'])
            start = dict(state['start'])
            if len(raw) < MINIMUM_SIZE:
                await send(start)
                await send({'type': 'http.response.body', 'body': raw, 'more_body': False})
                return
            packed = gzip.compress(raw, compresslevel=COMPRESS_LEVEL, mtime=0)
            if len(packed) >= len(raw):
                await send(start)
                await send({'type': 'http.response.body', 'body': raw, 'more_body': False})
                return
            headers = _replace_header(list(start.get('headers') or []), 'content-encoding', 'gzip')
            headers = _replace_header(headers, 'content-length', str(len(packed)))
            start['headers'] = _merge_vary(headers)
            await send(start)
            await send({'type': 'http.response.body', 'body': packed, 'more_body': False})

        await self.app(scope, receive, send_wrapper)


def install(app):
    """把中间件挂到 FastAPI/Starlette 应用上（`add_middleware` 必须在首次请求之前调用）。"""
    app.add_middleware(TextCompressionMiddleware)
    return app
