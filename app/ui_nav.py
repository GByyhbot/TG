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


# ── 靛夜 2.0 R1：控制台分组侧边栏（单一来源） ──
# 9 个管理页 1:1 无删减；「图库画廊 / 返回门户」由顶栏主导航承接，不再重复。
# active 精确命中一个 href；静态页（mark_current=False）用 .is-context 弱高亮，
# aria-current 仍归顶栏主导航——与 frontend.md M28 的「顶栏唯一当前页」约定一致。
ADMIN_NAV_GROUPS = (
    ("运行与数据", (("/admin", "运行概览"), ("/admin/stats", "图库统计"))),
    ("采集与智能", (("/admin/categories", "分类配置"), ("/admin/tag-rules", "标签规则"), ("/admin/ai-classify", "AI 分类"))),
    ("审核与清理", (("/admin/junk", "图库检测"), ("/admin/similar", "相似审核"), ("/admin/trash", "回收站"))),
    ("系统与开放", (("/admin/api", "API 管理"), ("/admin/export", "数据导出"))),
)

ADMIN_SIDEBAR_PLACEHOLDER = "<!--UI_ADMIN_SIDEBAR-->"


def render_admin_sidebar(active: str, csrf_token: str = "", mark_current: bool = True) -> str:
    """渲染控制台分组侧边栏 `<nav class="ui-sidebar">`（分组标题 + 全部 9 页 + 登出）。"""
    key = (active or "").split("?", 1)[0].split("#", 1)[0]
    groups_html = []
    for title, items in ADMIN_NAV_GROUPS:
        links = []
        for href, label in items:
            if mark_current:
                current = key == href
                css = "nav-link active" if current else "nav-link"
                aria = ' aria-current="page"' if current else ""
            else:
                # 静态页：顶栏已承担 aria-current，这里只做弱高亮定位
                css = "nav-link is-context" if key == href else "nav-link"
                aria = ""
            links.append(f'<a class="{css}" href="{escape(href, quote=True)}"{aria}>{escape(label)}</a>')
        groups_html.append(
            '<div class="ui-sidebar-group">'
            f'<p class="ui-sidebar-heading">{escape(title)}</p>'
            + "".join(links)
            + "</div>"
        )
    csrf_field = f'<input type="hidden" name="csrf" value="{escape(csrf_token, quote=True)}">' if csrf_token else ""
    logout = ('<form method="post" action="/admin/logout" class="logout-form">'
              + csrf_field
              + '<button type="submit" class="nav-link">退出登录</button></form>')
    return ('<nav class="ui-sidebar" aria-label="控制台导航">'
            + '<div class="ui-sidebar-scroll">' + "".join(groups_html) + "</div>"
            + logout
            + "</nav>")


def inject_admin_subnav(html_text: str, active: str, csrf_token: str = "") -> str:
    """把静态页里的 ``<!--UI_ADMIN_SIDEBAR-->`` 占位换成同一份分组侧边栏。"""
    return html_text.replace(
        ADMIN_SIDEBAR_PLACEHOLDER,
        render_admin_sidebar(active, csrf_token, mark_current=False),
        1,
    )
