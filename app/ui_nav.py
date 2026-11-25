"""主导航单一来源（frontend.md M27）。

顶栏四枚入口此前在门户/图库写成「工具箱 · 图库 · 控制台 · 相似审核」，
在管理壳层与两个静态页写成「工具箱 · 图库 · 相似审核 · 控制台」——同一组链接两种顺序，
移动端折行后落点还不同。这里只定义一次顺序、图标与「当前页」判定：

- Python 侧页面（门户 / 图库 / 管理壳层）直接调用 :func:`render_nav`；
- 静态 HTML（相似审核 / 回收站）在文件里留 ``<!--UI_NAV-->`` 占位，
  由 :func:`inject_static_nav` 在请求期替换（与 ``static_rev`` 同一时机），
  这样静态页既不引入模板依赖，也不会出现第六份手写副本。

「当前页」按最长前缀命中，整条导航至多一个 ``aria-current="page"``：
``/admin/similar`` 归「相似审核」而不是「控制台」。
"""

from html import escape

NAV_PLACEHOLDER = "<!--UI_NAV-->"

# (href, 显示文案)；顺序即渲染顺序，勿在页面里重排
NAV_ITEMS = (
    ("/", "🧰 工具箱"),
    ("/gallery", "🖼 图库"),
    ("/admin/similar", "🔍 相似审核"),
    ("/admin", "⚙ 控制台"),
)


def current_nav(active: str) -> str:
    """返回 `active` 命中的导航 href；未给 active（如登录页）返回空串，不给「当前页」。"""
    if not active:
        return ""
    key = active.split("?", 1)[0].split("#", 1)[0] or "/"
    best = ""
    for href, _label in NAV_ITEMS:
        matched = key == href if href == "/" else key.startswith(href)
        if matched and len(href) > len(best):
            best = href
    return best


def render_nav(active: str = "") -> str:
    """渲染 `<nav class="ui-nav">` 整块；`active` 为空时不带任何「当前页」语义。"""
    current = current_nav(active)
    links = []
    for href, label in NAV_ITEMS:
        marker = ' aria-current="page"' if href == current else ""
        links.append(f'<a class="ui-nav-link" href="{escape(href, quote=True)}"{marker}>{escape(label)}</a>')
    return '<nav class="ui-nav" aria-label="主导航">' + "".join(links) + "</nav>"


def inject_static_nav(html_text: str, active: str = "") -> str:
    """把静态页里的 ``<!--UI_NAV-->`` 占位换成同一份导航。"""
    return html_text.replace(NAV_PLACEHOLDER, render_nav(active), 1)
