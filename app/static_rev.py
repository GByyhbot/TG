"""静态资源内容版本（M2）：按文件内容 sha256 前 8 位生成版本号。

历史上三轨手工版本常量（admin.py 的 *_VERSION、各页硬编码 ?v=）没人维护，
JS 版本落后文件内容 16 天；`<script src="/ui-dialog.js">` 则完全无版本。
内容 hash 让「文件内容变 → URL 变」自动成立，配合静态路由的
`Cache-Control: public, max-age=31536000, immutable` 头实现永久缓存。

版本在模块导入时预热一次：静态文件随容器镜像发布，进程生命周期内不变；
文件缺失（本地裸跑/目录残缺）时回退 'dev'，URL 仍带参数不阻断渲染。

`apply(html)` 供模板模块导入时统一重写资产 URL：模板里写 `/ui.css`
或带任何旧 `?v=` 都会被替换为当前 hash 版本——新增页面无需再关心版本号。
"""
import hashlib
import os
import re

_STATIC_DIR = (
    os.environ.get("TG_ADMIN_STATIC_DIR")
    or os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
)

# 参与 URL 版本化的静态资产（与 webapi.py 的静态路由一一对应）
_ASSETS = (
    "tokens.css",
    "ui.css",
    "admin.css",
    "gallery.css",
    "portal.css",
    "auth.css",
    "review.css",
    "admin.js",
    "admin-tabs.js",
    "admin-stats.js",
    "admin-junk.js",
    "admin-ai.js",
    "gallery.js",
    "portal.js",
    "tg-login.js",
    "ui-dialog.js",
    "ui-http.js",
    "ui-theme.js",
    "trash.js",
)

_REV_MAP = {}


def _rev_of(name):
    try:
        with open(os.path.join(_STATIC_DIR, name), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()[:8]
    except OSError:
        return "dev"


def rev(name):
    """返回静态资源的当前内容版本（未预热过的文件名实时计算并缓存）。"""
    value = _REV_MAP.get(name)
    if value is None:
        value = _rev_of(name)
        _REV_MAP[name] = value
    return value


def warm():
    """预热全部已知资产的版本（供模块导入时与测试调用）。"""
    for name in _ASSETS:
        rev(name)
    return _REV_MAP


# 匹配 '/ui-dialog.js'、'/ui.css?v=20261121a' 等（含可选旧版本参数），
# 两侧的引号字符原样保留。模板 HTML 属性统一用双引号。
# 名单直接由 _ASSETS 生成，避免加了路由却忘了版本化。
_ASSET_RE = re.compile(
    r'(?P<q>["\'])/(?P<name>'
    + '|'.join(re.escape(name) for name in _ASSETS)
    + r')(?P<ver>\?v=[0-9A-Za-z]+)?(?P=q)'
)


def apply(text):
    """把文本中引用的静态资产 URL 统一重写为当前内容 hash 版本。"""

    def _sub(match):
        name = match.group("name")
        return f'{match.group("q")}/{name}?v={rev(name)}{match.group("q")}'

    return _ASSET_RE.sub(_sub, text)
