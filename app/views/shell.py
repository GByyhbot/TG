# -*- coding: utf-8 -*-
"""管理台视图层 · 外壳与共享助手（Phase 3 自 admin.py 拆出）。

render_shell / render_navigation / render_notice / page_script、字段级错误助手
与统一转义辅助 esc（html.escape(value, quote=True) 的直通包装，语义与原
admin.py 内联写法逐字一致）。静态版本号常量也在这里维护。
"""
import html
import re

_FIELD_ERROR_RE = re.compile(r"第 (\d+) 行(名称|目录名|来源)")


_FIELD_ERROR_KEYS = {"名称": "name", "目录名": "category", "来源": "sources"}


def esc(value, quote=True):
    """html.escape 的统一辅助：视图层插值转义唯一入口（默认 quote=True）。"""
    return html.escape(value, quote=quote)


def _confirm_attr(text):
    return esc(str(text), quote=True)


def render_navigation(active, csrf_token=""):
    """Shared navigation for every administrative page.

    输出控制台次级页签的内部内容（链接 + 登出表单）；主题按钮由 render_shell
    移入 ui 顶栏工具区（ui-theme.js 按 #theme-toggle 接管）。"""
    links = (('/admin', '运行概览'), ('/admin/categories', '分类配置'), ('/admin/tag-rules', '标签规则'), ('/admin/ai-classify', 'AI分类'), ('/admin/api', 'API管理'), ('/admin/stats', '图库统计'), ('/admin/export', '数据导出'), ('/admin/junk', '图库检测'), ('/admin/trash', '回收站'), ('/gallery', '图库画廊'), ('/', '返回门户'))
    items = []
    for path, label in links:
        current = path == active
        css = "nav-link active" if current else "nav-link"
        aria = ' aria-current="page"' if current else ""
        items.append(f'<a class="{css}" href="{path}"{aria}>{label}</a>')
    csrf_field = f'<input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">' if csrf_token else ""
    return '<span class="ui-subtabs-links">' + "".join(items) + f'</span><form method="post" action="/admin/logout" class="logout-form">{csrf_field}<button type="submit" class="nav-link">退出登录</button></form>'


# 静态资源版本号：改动 admin.css / admin.js 时同步递增，强制浏览器刷新缓存
# M2：静态版本由文件内容 sha256 前 8 位生成（app/static_rev.py），不再手工维护；
# 文件内容变 → URL 变，配合静态路由的 immutable 缓存头自动失效
from ..static_rev import rev as _static_rev


ADMIN_CSS_VERSION = _static_rev("admin.css")


ADMIN_JS_VERSION = _static_rev("admin.js")


ADMIN_TABS_JS_VERSION = _static_rev("admin-tabs.js")


TOKENS_CSS_VERSION = _static_rev("tokens.css")


UI_CSS_VERSION = _static_rev("ui.css")


UI_THEME_JS_VERSION = _static_rev("ui-theme.js")


ADMIN_DIALOG_JS_VERSION = _static_rev("ui-dialog.js")


UI_HTTP_JS_VERSION = _static_rev("ui-http.js")


def page_script(name):
    """页面专用静态脚本的 `<script src=…>` 标签（M11）：版本同样由文件内容生成。

    必须放在 render_shell 的 `extra_scripts` 槽位——那里在 ui-dialog.js / ui-http.js
    之后执行，页内脚本才能用到 `uiConfirm` / `tgFetch`。
    """
    return f'<script src="/{name}?v={_static_rev(name)}"></script>'


def render_shell(*, title, heading, subtitle, active, body, csrf_token,
                 extra_scripts="", include_admin_js=True, main_class="main"):
    """全部管理页共用的 HTML 外壳：ui 顶栏（四项主导航 + 版本 + 主题）+ 控制台次级页签 + <main>。

    heading/subtitle 参数保留兼容既有调用方（D2 裁决后品牌与副标题由顶栏承接）。"""
    from ..version import build_info
    release_version = esc(build_info()["release"])
    admin_js = (f'<script src="/ui-dialog.js?v={ADMIN_DIALOG_JS_VERSION}"></script>'
                + f'<script src="/ui-http.js?v={UI_HTTP_JS_VERSION}"></script>'
                + (f'<script src="/admin.js?v={ADMIN_JS_VERSION}"></script>' if include_admin_js else ""))
    from ..ui_nav import render_nav
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <title>{esc(title)}</title>
  <link rel="icon" href="/icon.svg" type="image/svg+xml">
  <meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
  <script src="/ui-theme.js?v={UI_THEME_JS_VERSION}"></script>
  <link rel="stylesheet" href="/tokens.css?v={TOKENS_CSS_VERSION}">
  <link rel="stylesheet" href="/ui.css?v={UI_CSS_VERSION}">
  <link rel="stylesheet" href="/admin.css?v={ADMIN_CSS_VERSION}">
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<header class="ui-topbar">
  <div class="ui-topbar-inner">
    <div class="ui-brand"><span class="ui-brand-mark" aria-hidden="true">TG</span><span class="ui-brand-name">TG 图库</span></div>
    {render_nav(active)}
    <div class="ui-topbar-tools">
      <span class="ui-badge accent" title="构建版本">{release_version}</span>
      <button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button>
    </div>
  </div>
</header>
<nav class="ui-subtabs" aria-label="控制台分区">{render_navigation(active, csrf_token)}</nav>
<main id="main-content"{f' class="{main_class}"' if main_class and main_class != "main" else ''}>
{body}
</main>
{admin_js}
<script src="/admin-tabs.js?v={ADMIN_TABS_JS_VERSION}"></script>
{extra_scripts}
</body></html>"""


def render_notice(message="", error="", success_text="操作成功", error_text="操作失败"):
    """表单反馈通知条（成功/失败二选一），全部管理页共用。"""
    if message:
        return f'<div class="notice success" role="status"><span aria-hidden="true">✓</span><div><b>{esc(success_text)}</b><p>{esc(message)}</p></div></div>'
    if error:
        return f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>{esc(error_text)}</b><p>{esc(error)}</p></div></div>'
    return ""


def parse_field_error(error):
    """从校验文案取 `(行号, 字段名)`；取不到就返回 `(None, "")`，只留顶部通知。"""
    match = _FIELD_ERROR_RE.search(error or "")
    if not match:
        return None, ""
    return int(match.group(1)) - 1, _FIELD_ERROR_KEYS.get(match.group(2), "")


def field_error_attrs(field_id, message):
    return f' aria-invalid="true" aria-describedby="err-{field_id}"' if message else ""


def render_field_error(field_id, message):
    """字段下方的错误说明，与 `field_error_attrs` 成对使用。"""
    if not message:
        return ""
    return (
        f'<small class="ui-help ui-field-error" role="alert" id="err-{field_id}">'
        f'{esc(message)}</small>'
    )


def _field_mark(index, field, error):
    """分类行里某个字段的 `(属性, 错误说明)`；不属于它的错误一律不标记。"""
    err_index, err_field = parse_field_error(error)
    message = error if (err_index == index and err_field == field) else ""
    field_id = f"{field}-{index}"
    return field_error_attrs(field_id, message), render_field_error(field_id, message)
