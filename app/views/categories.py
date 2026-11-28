# -*- coding: utf-8 -*-
"""管理台视图层 · 分类配置页（Phase 3 自 admin.py 拆出）。"""

from .shell import _field_mark, esc, render_notice, render_shell



def _rule_value(rules, key):
    value = rules.get(key, "")
    return esc(str(value), quote=True) if value != "" else ""


def _category_row_html(*, index=0, name="", category="", sources=(), enabled=True,
                       rules=None, counts=None, error=""):
    """分类行的唯一 DOM 来源：服务端逐行渲染与 `#category-row-tpl` 空白行共用（M12）。

    以前 addRow() 在 admin.js 里另写一份模板字符串，改一个字段要动两处，两边已经漂了
    （JS 版没有 aria-labelledby、占位写成 `#00`）。`index` 只是初始下标，前端 `renumber()`
    会按实际顺序重写 name 属性与标题 id。

    `error` 是服务端校验文案：能定位到「第 N 行的哪个字段」时，把错误挂到字段上（M36）。
    """
    rules = rules or {}
    counts = counts or {}
    name_attr = esc(str(name), quote=True)
    category_attr = esc(str(category), quote=True)
    raw_sources = [str(s) for s in sources]
    sources_text = esc("\n".join(raw_sources))
    title = name_attr or "未命名分类"
    checked = " checked" if enabled else ""
    state = "监控中" if enabled else "已停用"
    status_class = "on" if enabled else "off"
    inherit_selected = " selected" if "phash_enabled" not in rules else ""
    on_selected = " selected" if rules.get("phash_enabled") is True else ""
    off_selected = " selected" if rules.get("phash_enabled") is False else ""
    details_open = " open" if rules else ""
    rule_badge = f"已覆盖 {len(rules)} 项" if rules else "使用全局设置"
    name_attrs, name_err = _field_mark(index, "name", error)
    category_attrs, category_err = _field_mark(index, "category", error)
    sources_attrs, sources_err = _field_mark(index, "sources", error)
    return f"""

            <section class="category-row" aria-labelledby="category-title-{index}">

              <div class="row-head wide">

                <div class="row-identity"><span class="row-index" aria-hidden="true">#{index + 1:02d}</span><div><h3 class="row-title" id="category-title-{index}">{title}</h3><div class="row-meta"><span class="status {status_class}"><i></i>{state}</span><span class="count">{int(counts.get(str(category), 0))} 张</span><span class="source-count">{len(raw_sources)} 个来源</span></div></div></div>

                <button type="button" class="danger" data-tg-admin-action="remove-row" aria-label="删除分类 {title}">删除</button>

              </div>

              <label class="field"><span>显示名称</span><input class="name-input" name="name_{index}" value="{name_attr}" maxlength="80" autocomplete="off" required{name_attrs}><small>用于控制台与通知显示</small>{name_err}</label>

              <label class="field"><span>存储目录</span><input class="category-input" name="category_{index}" value="{category_attr}" maxlength="80" autocomplete="off" required{category_attrs}><small>图片保存到该分类目录</small>{category_err}</label>

              <label class="switch-field wide"><span><b>启用监控</b><small>关闭后保留配置，但暂停接收新图片</small></span><span class="switch"><input class="enabled-input" type="checkbox" name="enabled_{index}" value="1"{checked}><i aria-hidden="true"></i></span></label>

              <label class="field wide"><span>频道来源</span>

                <textarea class="sources-input" name="sources_{index}" rows="4"{sources_attrs} placeholder="@channel_name&#10;https://t.me/channel_name&#10;-1001234567890">{sources_text}</textarea><div class="sources-actions"><button type="button" class="picker-btn" data-tg-admin-action="open-channel-picker">从我的频道选择</button></div><small>每行一个 @用户名、t.me 链接或频道 ID</small>{sources_err}

              </label>

              <details class="rules wide"{details_open}>

                <summary><span class="rule-summary-copy"><b>分类独立规则</b><small>留空则继承全局设置</small></span><span class="rule-count">{rule_badge}</span><i class="chevron" aria-hidden="true"></i></summary>

                <div class="rule-grid">

                  <label>最小宽度<input type="number" min="0" name="rule_min_width_{index}" value="{_rule_value(rules, 'min_width')}" placeholder="继承"></label>

                  <label>最小高度<input type="number" min="0" name="rule_min_height_{index}" value="{_rule_value(rules, 'min_height')}" placeholder="继承"></label>

                  <label>最小体积 KB<input type="number" min="0" name="rule_min_size_kb_{index}" value="{_rule_value(rules, 'min_size_kb')}" placeholder="继承"></label>

                  <label>最大体积 MB<input type="number" min="0" step="0.1" name="rule_max_size_mb_{index}" value="{_rule_value(rules, 'max_size_mb')}" placeholder="继承"></label>

                  <label>最大像素数<input type="number" min="0" name="rule_max_pixels_{index}" value="{_rule_value(rules, 'max_pixels')}" placeholder="继承"></label>

                  <label>pHash 距离<input type="number" min="0" max="64" name="rule_phash_distance_{index}" value="{_rule_value(rules, 'phash_distance')}" placeholder="继承"></label>
                  <label>dHash 距离<input type="number" min="0" max="64" name="rule_dhash_distance_{index}" value="{_rule_value(rules, 'dhash_distance')}" placeholder="继承"></label>

                  <label>历史补采量<input type="number" min="0" name="rule_history_limit_{index}" value="{_rule_value(rules, 'history_limit')}" placeholder="继承"></label>

                  <label>相似图去重<select name="rule_phash_enabled_{index}"><option value="inherit"{inherit_selected}>继承</option><option value="on"{on_selected}>启用</option><option value="off"{off_selected}>关闭</option></select></label>

                </div>

              </details>

            </section>

            """


def _build_category_rows(channels, status, error=""):
    """生成分类配置行 HTML 列表（供主页与独立分类页复用），逐行委托 `_category_row_html`。"""
    category_counts = {
        str(item.get("category")): int(item.get("count", 0))
        for item in (status or {}).get("category_rows", [])
    }
    return [
        _category_row_html(
            index=index,
            name=channel.get("name", ""),
            category=channel.get("category", ""),
            sources=channel.get("sources", []),
            enabled=bool(channel.get("enabled", True)),
            rules=channel.get("download", {}) or {},
            counts=category_counts,
            error=error,
        )
        for index, channel in enumerate(channels)
    ]


def _render_categories_section(csrf_token, rows):
    """渲染分类配置面板（双列卡片布局），供独立分类页使用。

    面板里同时输出 `#category-row-tpl`：新增行的 DOM 由 `_category_row_html()` 独家提供，
    admin.js 只 clone + `renumber()`，不再另写一份模板字符串（M12 消除双源）。
    """
    return f"""<section class="config-section" id="categories" aria-labelledby="categories-title">

    <div class="config-heading">

      <div><span class="eyebrow">CONFIGURATION</span><h2 id="categories-title">分类监控</h2><p>修改后保存即可热更新，无需重启容器。</p></div>

      <div class="search-box ui-form"><label for="category-search" class="sr-only">搜索分类</label><input type="search" id="category-search" placeholder="搜索名称、目录或来源" autocomplete="off"></div>

    </div>

    <form method="post" action="/admin/save" id="config-form">

      <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">

      <input type="hidden" name="count" id="count" value="{len(rows)}">

      <div class="toolbar">

        <div class="toolbar-meta" aria-live="polite"><span id="result-count">{len(rows)} 个分类</span><span class="dirty-indicator" id="dirty-indicator" hidden>有未保存修改</span></div>

        <div class="toolbar-actions"><button type="button" class="secondary" data-tg-admin-action="batch-enable">全部启用</button><button type="button" class="secondary" data-tg-admin-action="batch-disable">全部停用</button><button type="button" class="secondary" id="toggle-disabled" data-tg-admin-action="toggle-disabled">隐藏停用</button><button type="button" class="secondary" data-tg-admin-action="add-row">＋ 新增分类</button><button type="submit" class="primary">保存并应用</button></div>

      </div>

      <div class="empty-filter" id="empty-filter" hidden>没有匹配的分类，请换一个关键词。</div>

      <div id="rows" class="rows-grid">{''.join(rows)}</div>

      <template id="category-row-tpl">{_category_row_html()}</template>

    </form>

  </section>"""


def render_categories_page(
    channels,
    csrf_token,
    message="",
    error="",
    status=None,
    backups=None,
):
    """渲染「分类配置」独立页面（双列卡片布局）。"""
    rows = _build_category_rows(channels, status, error)
    notice = render_notice(message, error)
    body = f"""
  {notice}
  {_render_categories_section(csrf_token, rows)}"""
    return render_shell(
        title="分类配置 · TG 图库控制台",
        heading="TG 图库控制台",
        subtitle="分类监控与规则配置",
        active="/admin/categories",
        body=body,
        csrf_token=csrf_token,
    )
