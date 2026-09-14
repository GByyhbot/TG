import asyncio

import base64

import binascii

import hmac

import html

import json

import logging

import os

import re

import secrets

import shutil

import threading

import time

from datetime import datetime

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pathlib import Path

from urllib.parse import parse_qs, urlsplit

log = logging.getLogger("admin")

MAX_BODY_BYTES = 128 * 1024

MAX_GROUPS = 100

MAX_SOURCES_PER_GROUP = 100

DOWNLOAD_NUMBER_FIELDS = {

    "min_width": (int, 0, 100000),

    "min_height": (int, 0, 100000),

    "min_size_kb": (int, 0, 1048576),

    "max_size_mb": (float, 0, 10240),

    "max_pixels": (int, 0, 1000000000),

    "phash_distance": (int, 0, 64),

    "dhash_distance": (int, 0, 64),

    "history_limit": (int, 0, 1000000),

}


def parse_channel_form(form):

    try:

        count = int(form.get("count", ["0"])[0])

    except (TypeError, ValueError) as exc:

        raise ValueError("分类数量无效。") from exc

    if not 0 <= count <= MAX_GROUPS:

        raise ValueError(f"分类数量必须在 0 到 {MAX_GROUPS} 之间。")

    channels = []

    enabled_sources = {}

    for index in range(count):

        name = form.get(f"name_{index}", [""])[0].strip()

        category = form.get(f"category_{index}", [""])[0].strip()

        enabled = f"enabled_{index}" in form

        source_text = form.get(f"sources_{index}", [""])[0]

        sources = []

        for raw_source in source_text.splitlines():

            source = raw_source.strip()

            if source and source not in sources:

                sources.append(source)

        if not name and not category and not sources:

            continue

        if not name or len(name) > 80:

            raise ValueError(f"第 {index + 1} 行名称为空或超过 80 个字符。")

        if (

            not category

            or len(category) > 80

            or not re.fullmatch(r"[\w.-]+", category, flags=re.UNICODE)

            or category.startswith(".")

            or ".." in category

        ):

            raise ValueError(

                f"第 {index + 1} 行目录名无效，只能使用文字、数字、下划线、点和短横线。"

            )

        if len(sources) > MAX_SOURCES_PER_GROUP:

            raise ValueError(

                f"第 {index + 1} 行来源超过 {MAX_SOURCES_PER_GROUP} 个。"

            )

        if any(len(source) > 200 for source in sources):

            raise ValueError(f"第 {index + 1} 行存在超过 200 字符的来源。")

        if enabled and not sources:

            raise ValueError(f"第 {index + 1} 行已启用，但没有频道来源。")

        if enabled:

            for source in sources:

                source_key = re.sub(

                    r"^https?://t\.me/",

                    "",

                    source.strip(),

                    flags=re.I,

                ).split("?", 1)[0].strip("/@").casefold()

                if source_key in enabled_sources:

                    raise ValueError(

                        f"第 {index + 1} 行与第 {enabled_sources[source_key]} 行使用了相同频道来源。"

                    )

                enabled_sources[source_key] = index + 1

        download = {}

        for key, (converter, minimum, maximum) in DOWNLOAD_NUMBER_FIELDS.items():

            raw_value = form.get(f"rule_{key}_{index}", [""])[0].strip()

            if not raw_value:

                continue

            try:

                value = converter(raw_value)

            except (TypeError, ValueError) as exc:

                raise ValueError(

                    f"第 {index + 1} 行的 {key} 必须是数字。"

                ) from exc

            if not minimum <= value <= maximum:

                raise ValueError(

                    f"第 {index + 1} 行的 {key} 必须在 {minimum} 到 {maximum} 之间。"

                )

            download[key] = value

        phash_mode = form.get(f"rule_phash_enabled_{index}", [""])[0]

        if phash_mode == "on":

            download["phash_enabled"] = True

        elif phash_mode == "off":

            download["phash_enabled"] = False

        elif phash_mode not in ("", "inherit"):

            raise ValueError(f"第 {index + 1} 行的 pHash 设置无效。")

        channel = {

            "name": name,

            "category": category,

            "enabled": enabled,

            "sources": sources,

        }

        if download:

            channel["download"] = download

        channels.append(channel)

    return channels

def _rule_value(rules, key):

    value = rules.get(key, "")

    return html.escape(str(value), quote=True) if value != "" else ""

def _render_dashboard(status, csrf_token, backups=None, cleanup=None):

    if not status:

        return ""

    healthy = bool(status.get("healthy"))

    state_text = "运行正常" if healthy else "需要检查"

    state_class = "on" if healthy else "bad"

    telegram_text = "已连接" if status.get("telegram_connected") else "重连中"

    telegram_class = "good" if status.get("telegram_connected") else "warn"

    failure_class = "danger-card" if int(status.get("today_failed", 0)) else ""

    memory_percent = status.get("memory_percent")

    memory_class = (

        "danger-card"

        if memory_percent is not None and memory_percent >= 90

        else "warn"

        if memory_percent is not None and memory_percent >= 80

        else ""

    )

    disk_percent = status.get("disk_free_percent")

    disk_class = (

        "danger-card"

        if disk_percent is not None and disk_percent <= 8

        else "warn"

        if disk_percent is not None and disk_percent <= 15

        else ""

    )

    memory_detail = (

        f"{memory_percent:.1f}% / {status.get('memory_limit')}"

        if memory_percent is not None and status.get("memory_limit")

        else ""

    )

    disk_detail = f"剩余 {disk_percent:.1f}%" if disk_percent is not None else ""

    error_html = "".join(

        "<li><code>{}</code> · {}<small>{}</small></li>".format(

            html.escape(str(row.get("time", ""))),

            html.escape(str(row.get("reason", "未知错误"))),

            html.escape(

                f"频道 {row.get('channel_key', '')} / 消息 {row.get('message_id', '')}"

            ),

        )

        for row in (status.get("recent_errors", []) or [])

    ) or '<li class="muted">最近没有错误</li>'

    status_labels = {
        "error": ("失败", "err"),
        "skipped": ("跳过", "skip"),
        "duplicate": ("重复", "dup"),
    }

    events_html = "".join(
        "<li class='ev-{2}'><code>{0}</code><span class='ev-badge'>{1}</span> {3}<small>{4}</small></li>".format(
            html.escape(str(row.get("time", ""))),
            html.escape(status_labels.get(row.get("status"), ("其他", "oth"))[0]),
            html.escape(status_labels.get(row.get("status"), ("其他", "oth"))[1]),
            html.escape(str(row.get("reason", ""))),
            html.escape(f"频道 {row.get('channel_key', '')} / 消息 {row.get('message_id', '')}"),
        )
        for row in (status.get("recent_events", []) or [])
    ) or '<li class="muted">暂无处理记录</li>'

    def _health_dot(cls):
        return f'<span class="health-dot {cls}"></span>'

    channel_health_html = "".join(
        "<tr class='h-{1}'><td>{4}{0}</td><td>{2}</td><td class='num'>{3}</td></tr>".format(
            html.escape(str(row.get("channel", "未知频道"))),
            html.escape(str(row.get("status", "ok"))),
            html.escape(str(row.get("status_text", ""))),
            int(row.get("today_count", 0)),
            _health_dot("down" if row.get("status") == "down" else "warn" if row.get("status") in ("warn", "idle", "empty") else "ok"),
        )
        for row in (status.get("channel_health", []) or [])
    ) or '<tr><td colspan="3" class="muted">暂无频道数据</td></tr>'

    job_states = {

        "running": "执行中",

        "ok": "已完成",

        "error": "失败",

        "cancelled": "已取消",

        "queued": "排队中",

        "cancelling": "取消中",

        "interrupted": "已中断",
        "partial": "部分失败",
        "paused": "已暂停",

    }

    def _job_cancel_button(job):
        if job.get("state") not in ("running", "queued", "cancelling"):
            return ""
        safe_label = html.escape(str(job.get("label", "")), quote=True)
        return (
            ' <form method="post" action="/admin/tasks/cancel" class="job-cancel-form" '
            'onsubmit="return confirm(\'确定取消任务「%s」？\');">'
            '<input type="hidden" name="csrf" value="%s">'
            '<input type="hidden" name="label" value="%s">'
            '<button type="submit" class="job-cancel-btn">取消</button></form>'
            % (safe_label, html.escape(csrf_token, quote=True), safe_label)
        )

    jobs_html = "".join(

        "<li><b>{}</b> · {}{}<small>{} · {}</small></li>".format(

            html.escape(str(job.get("label", "后台任务"))),

            html.escape(job_states.get(job.get("state"), "未知")),

            _job_cancel_button(job),

            html.escape(str(job.get("time", ""))),

            html.escape(str(job.get("detail", ""))),

        )

        for job in (status.get("background_jobs", []) or [])

    ) or '<li class="muted">暂无手动后台任务</li>'

    last_image = status.get("last_image") or {}

    if last_image:

        last_image_html = (

            '<p class="last-image" id="last-image"><b>最近入库</b> '

            f'<span>{html.escape(str(last_image.get("time", "")))} · '

            f'{html.escape(str(last_image.get("channel", "未知频道")))} · '

            f'{html.escape(str(last_image.get("path", "")))}</span></p>'

        )

    else:

        last_image_html = '<p class="last-image muted" id="last-image"><b>最近入库</b> <span>尚无入库图片</span></p>'

    token = html.escape(csrf_token, quote=True)

    backup_options = "".join(

        f'<option value="{html.escape(name, quote=True)}">{html.escape(name)}</option>'

        for name in (backups or [])

    )

    restore_html = ""

    if backup_options:
        restore_html = f"""

        <div class="backup-panel">

          <div><b>配置备份</b><small>恢复前会再备份一次当前配置</small></div>

          <form method="post" action="/restore" class="restore" onsubmit="return confirm('恢复后将覆盖当前配置，确认继续？')">

            <input type="hidden" name="csrf" value="{token}">

            <label class="sr-only" for="backup-select">选择配置备份</label>

            <select id="backup-select" name="backup" required>{backup_options}</select>

            <button type="submit" class="warning">恢复配置备份</button>

          </form>

        </div>

        """

    return f"""

    <section class="dashboard" id="overview" aria-labelledby="overview-title">

      <div class="dashboard-head"><div><span class="eyebrow">OVERVIEW</span><div class="heading-line"><h2 id="overview-title">运行状态</h2><span class="status {state_class}" id="system-status" aria-live="polite"><i></i>{state_text}</span></div></div><div class="status-tools"><span class="uptime" id="uptime">↻ 已运行 {html.escape(str(status.get('uptime', '-')))}</span><button type="button" class="refresh-button" id="refresh-status" title="立即刷新运行状态"><i aria-hidden="true">↻</i><span id="refresh-label">自动刷新</span></button></div></div>

      <div class="quickhead"><div class="section-title">快捷操作</div><div class="meta"><span>任务提交后在后台执行，不会阻塞采集。</span></div></div>

      <div class="action-title">

      <form method="post" action="/action" class="actions">

        <input type="hidden" name="csrf" value="{token}">

        <button type="submit" name="action" value="test_notify" class="secondary">测试通知</button>

        <button type="submit" name="action" value="daily_report" class="secondary">发送日报</button>

        <button type="submit" name="action" value="resolve_channels" class="secondary">解析频道</button>

        <button type="submit" name="action" value="retry_errors" class="secondary">重试失败</button>

        <button type="submit" name="action" value="run_maintenance" class="secondary">立即维护</button>



        <button type="submit" name="action" value="rebuild_orphan_index" class="secondary">重建孤儿索引</button>

        <button type="submit" name="action" value="generate_thumbs" class="secondary">生成缩略图</button>

        <button type="submit" name="action" value="repair_thumbs" class="secondary">修复缩略图</button>

      </form>

      </div>

      <div class="cards">

        <article class="{telegram_class}" data-metric="telegram"><i aria-hidden="true">TG</i><div><span>Telegram</span><strong>{telegram_text}</strong><small></small></div></article>

        <article class="good" data-metric="today_saved"><i aria-hidden="true">＋</i><div><span>今日新增</span><strong>{int(status.get('today_saved', 0))} 张</strong><small></small></div></article>

        <article class="{failure_class}" data-metric="today_failed"><i aria-hidden="true">!</i><div><span>今日失败</span><strong>{int(status.get('today_failed', 0))} 条</strong><small></small></div></article>

        <article data-metric="today_duplicate"><i aria-hidden="true">≈</i><div><span>今日重复</span><strong>{int(status.get('today_duplicate', 0))} 张</strong><small></small></div></article>

        <article data-metric="today_skipped"><i aria-hidden="true">↷</i><div><span>今日跳过</span><strong>{int(status.get('today_skipped', 0))} 条</strong><small></small></div></article>

        <article class="accent" data-metric="total_images"><i aria-hidden="true">▧</i><div><span>图库总量</span><strong>{int(status.get('total_images', 0))} 张</strong><small></small></div></article>

        <article data-metric="total_size"><i aria-hidden="true">◫</i><div><span>图库容量</span><strong>{html.escape(str(status.get('total_size', '0 B')))}</strong><small></small></div></article>

        <article class="{disk_class}" data-metric="disk_free"><i aria-hidden="true">○</i><div><span>可用空间</span><strong>{html.escape(str(status.get('disk_free', '-')))}</strong><small>{html.escape(disk_detail)}</small></div></article>

        <article class="{memory_class}" data-metric="memory"><i aria-hidden="true">⌁</i><div><span>当前内存</span><strong>{html.escape(str(status.get('memory', '-')))}</strong><small>{html.escape(memory_detail)}</small></div></article>

        <article class="accent" data-metric="monitored_channels"><i aria-hidden="true">◎</i><div><span>监控频道</span><strong>{int(status.get('monitored_channels', 0))} 个</strong><small></small></div></article>

        <article data-metric="database_size"><i aria-hidden="true">DB</i><div><span>数据库大小</span><strong>{html.escape(str(status.get('database_size', '0 B')))}</strong><small></small></div></article>

        <article data-metric="database_backups"><i aria-hidden="true">↺</i><div><span>数据库备份</span><strong>{int(status.get('database_backups', 0))} 份</strong><small></small></div></article>

      </div>

      {last_image_html}

      {restore_html}


      <div class="dashboard-grid">

        <section><div class="subhead"><h3>最近错误</h3><span>最新记录</span></div><ul class="errors" id="recent-errors">{error_html}</ul></section>

        <section><div class="subhead"><h3>最近处理记录</h3><span>失败 / 跳过 / 重复</span></div><ul class="errors events" id="recent-events">{events_html}</ul></section>

        <section class="health-col"><div class="subhead"><h3>频道健康</h3><span>最后更新 / 今日入库</span></div><div class="table-wrap"><table><thead><tr><th>频道</th><th>状态</th><th>今日</th></tr></thead><tbody id="channel-health">{channel_health_html}</tbody></table></div></section>

        <section><div class="subhead"><h3>后台任务</h3><span>手动操作</span></div><ul class="errors" id="background-jobs">{jobs_html}</ul></section>

      </div>

    </section>

    """

def _read_public_api_key():
    """读取公开随机图 API 秘钥（管理页展示用）。"""
    try:
        import yaml
        cfg = yaml.safe_load(open(os.getenv("TG_CONFIG", "/app/config.yaml"), encoding="utf-8")) or {}
        pub = cfg.get("public_api", {}) or {}
        return str(pub.get("api_key") or "123456"), bool(pub.get("enabled", True))
    except Exception:
        return "123456", True

def _render_api_panel(csrf_token, pub_key, pub_enabled):
    """渲染公开随机图 API 配置面板（供独立页面与主页复用）。"""
    badge = "on" if pub_enabled else "off"
    status = "已启用" if pub_enabled else "未启用"
    return f"""<section class="config-section" id="public-api" aria-labelledby="public-api-title">

    <div class="config-heading">

      <div><span class="eyebrow">API MANAGEMENT</span><h2 id="public-api-title">API 管理</h2><p>管理公开随机图片接口的启用状态与访问秘钥，修改后立即生效。</p></div>

      <span class="api-badge {badge}"><i></i>{status}</span>

    </div>

    <div class="api-panel">

      <div class="api-card api-setup">

        <div class="api-card-head"><b>接口秘钥</b></div>

        <form method="post" action="/admin/api-key" class="api-key-form">

          <input type="hidden" name="csrf" value="{html.escape(csrf_token, quote=True)}">

          <div class="api-key-row">

            <input id="api-key-input" type="text" name="api_key" value="{pub_key}" maxlength="64" required pattern="[A-Za-z0-9_\\-]{{4,64}}" autocomplete="off" spellcheck="false">

            <button type="submit" class="primary">保存秘钥</button>

          </div>

          <small class="api-hint">仅字母 / 数字 / 下划线 / 短横线（4-64 位），保存后立即生效，无需重启。</small>

        </form>

      </div>

      <div class="api-card api-examples">

        <div class="api-card-head"><b>用法示例</b><span class="api-examples-hint">点击复制</span></div>

        <div class="code-line"><span class="code-tag">随机图</span><code>/api/random?api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?api_key={pub_key}">复制</button></div>

        <div class="code-line"><span class="code-tag">指定分类</span><code>/api/random?type=coser&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?type=coser&amp;api_key={pub_key}">复制</button></div>

        <div class="code-line"><span class="code-tag">批量 N 张</span><code>/api/random?count=10&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?count=10&amp;api_key={pub_key}">复制</button></div>

        <div class="code-line"><span class="code-tag">返回 JSON</span><code>/api/random?format=json&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?format=json&amp;api_key={pub_key}">复制</button></div>

      </div>

    </div>

  </section>"""


def _build_category_rows(channels, status):
    """生成分类配置行 HTML 列表（供主页与独立分类页复用）。"""
    category_counts = {

        str(item.get("category")): int(item.get("count", 0))

        for item in (status or {}).get("category_rows", [])

    }

    rows = []

    for index, channel in enumerate(channels):

        raw_name = str(channel.get("name", ""))

        name = html.escape(raw_name, quote=True)

        raw_category = str(channel.get("category", ""))

        category = html.escape(raw_category, quote=True)

        raw_sources = [str(source) for source in channel.get("sources", [])]

        sources = html.escape("\n".join(raw_sources))

        checked = " checked" if channel.get("enabled", True) else ""

        state = "监控中" if checked else "已停用"

        status_class = "on" if checked else "off"

        rules = channel.get("download", {}) or {}

        inherit_selected = " selected" if "phash_enabled" not in rules else ""

        on_selected = " selected" if rules.get("phash_enabled") is True else ""

        off_selected = " selected" if rules.get("phash_enabled") is False else ""

        details_open = " open" if rules else ""

        rule_badge = f"已覆盖 {len(rules)} 项" if rules else "使用全局设置"

        rows.append(

            f"""

            <section class="category-row" aria-labelledby="category-title-{index}">

              <div class="row-head wide">

                <div class="row-identity"><span class="row-index" aria-hidden="true">#{index + 1:02d}</span><div><h3 class="row-title" id="category-title-{index}">{name or '未命名分类'}</h3><div class="row-meta"><span class="status {status_class}"><i></i>{state}</span><span class="count">{category_counts.get(raw_category, 0)} 张</span><span class="source-count">{len(raw_sources)} 个来源</span></div></div></div>

                <button type="button" class="danger" onclick="removeRow(this)" aria-label="删除分类 {name}">删除</button>

              </div>

              <label class="field"><span>显示名称</span><input class="name-input" name="name_{index}" value="{name}" maxlength="80" autocomplete="off" required><small>用于控制台与通知显示</small></label>

              <label class="field"><span>存储目录</span><input class="category-input" name="category_{index}" value="{category}" maxlength="80" autocomplete="off" required><small>图片保存到该分类目录</small></label>

              <label class="switch-field wide"><span><b>启用监控</b><small>关闭后保留配置，但暂停接收新图片</small></span><span class="switch"><input class="enabled-input" type="checkbox" name="enabled_{index}" value="1"{checked}><i aria-hidden="true"></i></span></label>

              <label class="field wide"><span>频道来源</span>

                <textarea class="sources-input" name="sources_{index}" rows="4" placeholder="@channel_name&#10;https://t.me/channel_name&#10;-1001234567890">{sources}</textarea><div class="sources-actions"><button type="button" class="picker-btn" onclick="openChannelPicker(this)">从我的频道选择</button></div><small>每行一个 @用户名、t.me 链接或频道 ID</small>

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

        )

    return rows


def _render_categories_section(csrf_token, rows):
    """渲染分类配置面板（双列卡片布局），供独立分类页使用。"""
    return f"""<section class="config-section" id="categories" aria-labelledby="categories-title">

    <div class="config-heading">

      <div><span class="eyebrow">CONFIGURATION</span><h2 id="categories-title">分类监控</h2><p>修改后保存即可热更新，无需重启容器。</p></div>

      <div class="search-box"><label for="category-search" class="sr-only">搜索分类</label><input type="search" id="category-search" placeholder="搜索名称、目录或来源" autocomplete="off"></div>

    </div>

    <form method="post" action="/admin/save" id="config-form">

      <input type="hidden" name="csrf" value="{html.escape(csrf_token, quote=True)}">

      <input type="hidden" name="count" id="count" value="{len(rows)}">

      <div class="toolbar">

        <div class="toolbar-meta" aria-live="polite"><span id="result-count">{len(rows)} 个分类</span><span class="dirty-indicator" id="dirty-indicator" hidden>有未保存修改</span></div>

        <div class="toolbar-actions"><button type="button" class="secondary" onclick="batchToggle(true)">全部启用</button><button type="button" class="secondary" onclick="batchToggle(false)">全部停用</button><button type="button" class="secondary" id="toggle-disabled" onclick="toggleShowDisabled()">隐藏停用</button><button type="button" class="secondary" onclick="addRow()">＋ 新增分类</button><button type="submit" class="primary">保存并应用</button></div>

      </div>

      <div class="empty-filter" id="empty-filter" hidden>没有匹配的分类，请换一个关键词。</div>

      <div id="rows" class="rows-grid">{''.join(rows)}</div>

    </form>

  </section>"""


def render_page(

    channels,

    csrf_token,

    message="",

    error="",

    status=None,

    backups=None,

    cleanup=None,

):

    from .version import build_info
    release_version = html.escape(build_info()["release"])
    _pub_key, _pub_enabled = _read_public_api_key()

    _pub_badge = "on" if _pub_enabled else "off"

    _pub_status = "已启用" if _pub_enabled else "未启用"

    rows = _build_category_rows(channels, status)
    notice = ""

    if message:

        notice = f'<div class="notice success" role="status"><span aria-hidden="true">✓</span><div><b>操作成功</b><p>{html.escape(message)}</p></div></div>'

    elif error:

        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{html.escape(error)}</p></div></div>'

    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>采集状态、分类规则与维护操作集中管理 · {release_version}</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link active" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content">

  {notice}

  {_render_dashboard(status or {}, csrf_token, backups, cleanup)}



</main>

<script src="/admin.js?v=20260912"></script></body></html>"""


def render_stats_page(
    csrf_token,
    status=None,
):
    """渲染「图库统计」独立页面：分类占比 / 入库趋势 / 频道排行（原生 SVG）。"""
    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>图库统计 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>图库数据统计分析</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link active" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content" class="stats-main">

  <div class="stats-head">

    <div class="section-title">图库统计</div>

    <div class="meta" id="stats-meta">加载中…</div>

    <label class="days-picker">趋势天数

      <select id="trend-days">

        <option value="7">7 天</option>

        <option value="14" selected>14 天</option>

        <option value="30">30 天</option>

      </select>

    </label>

  </div>

  <div class="stats-grid">

    <section class="stats-card">

      <h2 class="stats-title">分类占比</h2>

      <div id="chart-categories" class="chart-box"><p class="chart-empty">加载中…</p></div>

    </section>

    <section class="stats-card">

      <h2 class="stats-title">每日入库趋势</h2>

      <div id="chart-trend" class="chart-box"><p class="chart-empty">加载中…</p></div>

    </section>

    <section class="stats-card">

      <h2 class="stats-title">AI 标签占比（Top 20）</h2>

      <div id="chart-tags" class="chart-box"><p class="chart-empty">加载中…</p></div>

    </section>

    <section class="stats-card wide">

      <h2 class="stats-title">频道热度排行（Top 20）</h2>

      <div id="chart-channels" class="chart-box"><p class="chart-empty">加载中…</p></div>

    </section>

  </div>

</main>

<script src="/admin.js?v=20260912"></script>

<script>

(function(){{
  var box = document.getElementById('chart-categories');
  function esc(s){{ return String(s==null?'':s).replace(/[&<>"']/g,function(c){{return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c];}}); }}
  function fmtSize(b){{ b=Number(b||0); if(b>=1073741824)return (b/1073741824).toFixed(2)+' GB'; if(b>=1048576)return (b/1048576).toFixed(1)+' MB'; if(b>=1024)return (b/1024).toFixed(0)+' KB'; return b+' B'; }}
  var colors=['#5067f2','#0a8f5b','#d33f49','#9a5b00','#8b5cf6','#0e7490','#ca8a04','#be185d','#15803d','#c2410c','#4f46e5','#059669'];

  function barChart(el, items, opts){{
    opts=opts||{{}};
    var max=Math.max.apply(null, items.map(function(x){{return x.value||0;}}))||1;
    var html='<div class="hbar-wrap">';
    items.forEach(function(it,i){{
      var pct=Math.round((it.value/max)*100);
      html+='<div class="hbar-row"><span class="hbar-label" title="'+esc(it.name)+'">'+esc(it.name)+'</span><span class="hbar-track"><span class="hbar-fill" style="width:'+pct+'%;background:'+colors[i%colors.length]+'"></span></span><span class="hbar-val">'+it.value+(opts.suffix?opts.suffix:'')+'</span></div>';
    }});
    html+='</div>';
    el.innerHTML=html;
  }}

  function trendChart(el, items){{
    if(!items||!items.length){{ el.innerHTML='<p class="chart-empty">暂无数据</p>'; return; }}
    var max=Math.max.apply(null, items.map(function(x){{return x.count;}}))||1;
    var w=620, h=220, padL=34, padB=26, padT=14, padR=10;
    var iw=w-padL-padR, ih=h-padT-padB;
    var bw=iw/items.length;
    var pts=[];
    var bars='';
    items.forEach(function(it,i){{
      var x=padL+i*bw+bw*0.25, y=padT+ih-(it.count/max)*ih;
      var bw2=bw*0.5;
      bars+='<rect x="'+x+'" y="'+y+'" width="'+bw2+'" height="'+(padT+ih-y)+'" rx="3" fill="'+colors[i%colors.length]+'" opacity="0.85"><title>'+esc(it.day)+'：'+it.count+' 张</title></rect>';
      pts.push([x+bw2/2, y]);
    }});
    var grid='';
    for(var g=0; g<=4; g++){{
      var gy=padT+ih-(ih*g/4);
      grid+='<line x1="'+padL+'" y1="'+gy+'" x2="'+(w-padR)+'" y2="'+gy+'" stroke="var(--line)" stroke-width="1"/>';
      grid+='<text x="'+(padL-6)+'" y="'+(gy+4)+'" text-anchor="end" class="axis-label">'+Math.round(max*g/4)+'</text>';
    }}
    var line='<polyline points="'+pts.map(function(p){{return p[0]+','+p[1];}}).join(' ')+'" fill="none" stroke="#5067f2" stroke-width="2"/>';
    var labels='';
    var step=Math.max(1, Math.round(items.length/8));
    items.forEach(function(it,i){{
      if(i%step===0||i===items.length-1){{
        var x=padL+i*bw+bw/2;
        labels+='<text x="'+x+'" y="'+(h-padB+14)+'" text-anchor="middle" class="axis-label">'+esc(it.day.slice(5))+'</text>';
      }}
    }});
    el.innerHTML='<svg viewBox="0 0 '+w+' '+h+'" style="width:100%;height:auto">'+grid+line+bars+labels+'</svg>';
  }}

  function load(){{
    var days=document.getElementById('trend-days').value;
    fetch('/api/stats/analytics?days='+days,{{headers:{{'Accept':'application/json'}}}})
      .then(function(r){{ if(!r.ok)throw new Error(r.status); return r.json(); }})
      .then(function(d){{
        var total=d.categories.reduce(function(a,b){{return a+b.count;}},0);
        document.getElementById('stats-meta').textContent='共 '+total+' 张 · 分类 '+d.categories.length+' 个 · 频道 '+d.channels.length+' 个';
        barChart(document.getElementById('chart-categories'), d.categories.map(function(c){{return {{name:c.name,value:c.count,suffix:''}};}}));
        trendChart(document.getElementById('chart-trend'), d.trend);
        barChart(document.getElementById('chart-channels'), d.channels.map(function(c){{return {{name:c.name,value:c.count,suffix:''}};}}));
        barChart(document.getElementById('chart-tags'), (d.tags||[]).slice(0,20).map(function(t){{return {{name:t.name,value:t.count,suffix:''}};}}));
        var noTag = (d.tags||[]).length===0;
        if(noTag) document.getElementById('chart-tags').innerHTML='<p class="chart-empty">暂无标签数据（可先在 AI 分类或标签规则中打标）</p>';
      }})
      .catch(function(e){{
        document.getElementById('stats-meta').textContent='加载失败';
        var els=document.querySelectorAll('.chart-box');
        for(var i=0;i<els.length;i++)els[i].innerHTML='<p class="chart-empty">数据加载失败，请检查登录状态</p>';
      }});
  }}

  document.getElementById('trend-days').addEventListener('change', load);
  load();
}})();
</script>

</body>

</html>"""


def render_categories_page(
    channels,
    csrf_token,
    message="",
    error="",
    status=None,
    backups=None,
):
    """渲染「分类配置」独立页面（双列卡片布局）。"""
    rows = _build_category_rows(channels, status)
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{html.escape(error)}</p></div></div>'
    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>分类配置 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>分类监控与规则配置</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link active" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content">

  {notice}

  {_render_categories_section(csrf_token, rows)}

</main>

<script src="/admin.js?v=20260912"></script></body></html>"""


def render_api_page(
    csrf_token,
    message="",
    error="",
):
    """渲染「公开随机图 API」独立配置页面。"""
    _pub_key, _pub_enabled = _read_public_api_key()
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{html.escape(error)}</p></div></div>'
    panel = _render_api_panel(csrf_token, _pub_key, _pub_enabled)
    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>API 管理 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>API 接口与访问秘钥管理</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link active" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content">

  {notice}

  {panel}

</main>

<script>

(function () {{
  var tb = document.getElementById('theme-toggle');
  function updateThemeButton() {{
    var dark = document.documentElement.dataset.theme === 'dark';
    tb.querySelector('.theme-icon').textContent = dark ? '\u2600' : '🌙';
    tb.querySelector('.theme-label').textContent = dark ? '浅色模式' : '深色模式';
    tb.setAttribute('aria-pressed', String(dark));
  }}
  tb.addEventListener('click', function () {{
    var next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {{ localStorage.setItem('tg-theme', next); }} catch (_) {{}}
    updateThemeButton();
  }});
  updateThemeButton();
}})();
document.addEventListener('click', function (e) {{
  var t = e.target;
  var btn = t && t.closest ? t.closest('.copy-btn') : null;
  if (!btn) return;
  var text = btn.getAttribute('data-copy') || '';
  if (!text) return;
  function fallback(txt) {{
    var ta = document.createElement('textarea');
    ta.value = txt; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try {{ document.execCommand('copy'); }} catch (_) {{}}
    document.body.removeChild(ta);
  }}
  function done() {{
    btn.classList.add('copied'); btn.textContent = '已复制';
    setTimeout(function () {{ btn.classList.remove('copied'); btn.textContent = '复制'; }}, 1200);
  }}
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(text).then(done, function () {{ fallback(text); done(); }});
  }} else {{ fallback(text); done(); }}
}});
</script>

</body></html>"""


def render_export_page(
    csrf_token,
    categories,
    total,
    message="",
    error="",
):
    """渲染「数据导出」独立页面：分类清单 + CSV/JSON 下载。"""
    import html as _html
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{_html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{_html.escape(error)}</p></div></div>'

    rows = []
    total_bytes = 0
    for c in categories or []:
        cat = _html.escape(str(c["category"] or "(未分类)"))
        cnt = int(c["count"] or 0)
        b = int(c["bytes"] or 0)
        total_bytes += b
        rows.append(
            f'<tr><td>{cat}</td><td style="text-align:right">{cnt:,}</td><td style="text-align:right">{b / 1048576:.1f} MB</td></tr>'
        )
    if not rows:
        rows.append('<tr><td colspan="3">图库为空。</td></tr>')
    rows_block = "".join(rows)

    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>数据导出 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>图库元数据分类清单与导出</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link active" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content" class="page-main">

  {notice}

  <section class="config-section">

    <div class="section-head"><div><span class="eyebrow">EXPORT</span><h2>元数据导出</h2><p>导出全库图片元数据（分类 / 频道 / 尺寸 / 体积 / 标签 / 收藏 / 时间等）。</p></div></div>

    <div class="export-actions" style="display:flex;gap:14px;flex-wrap:wrap;margin:18px 0 6px">
      <a class="export-card csv" href="/admin/export/csv">
        <span class="export-icon" aria-hidden="true">&#11015;</span>
        <span class="export-main"><b>下载 CSV</b><small>Excel / 表格软件可直接打开</small></span>
      </a>
      <a class="export-card json" href="/admin/export/json">
        <span class="export-icon" aria-hidden="true">&#11015;</span>
        <span class="export-main"><b>下载 JSON</b><small>保留全字段的结构化数据</small></span>
      </a>
    </div>

    <div class="section-head" style="margin-top:8px"><div><span class="eyebrow">CATEGORIES</span><h2>分类清单</h2><p>共 {len(categories or [])} 个分类，图片 {total:,} 张，占用 {total_bytes / 1048576:.1f} MB。</p></div></div>

    <div style="overflow-x:auto">
      <table class="stat-table" style="width:100%;border-collapse:collapse;table-layout:fixed">
        <thead><tr><th style="text-align:left;padding:10px;width:45%">分类</th><th style="text-align:right;padding:10px;width:25%">图片数</th><th style="text-align:right;padding:10px;width:30%">占用</th></tr></thead>
        <tbody>{rows_block}</tbody>
      </table>
    </div>

  </section>

</main>

<script src="/admin.js?v=20260912"></script>

</body>

</html>
"""


def render_tag_rules_page(
    csrf_token,
    rules,
    message="",
    error="",
):
    """渲染「标签规则」独立页面：自动化打标签规则配置。"""
    import html as _html
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{_html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{_html.escape(error)}</p></div></div>'

    rows_html = []
    for idx, r in enumerate(rules):
        if not isinstance(r, dict):
            continue
        name = _html.escape(str(r.get("name") or ""))
        category = _html.escape(str(r.get("category") or ""))
        channel = _html.escape(str(r.get("channel") or ""))
        tags = _html.escape(str(r.get("tags") or ""))
        enabled = bool(r.get("enabled", True))
        rows_html.append(
            f'<form method="post" action="/admin/tag-rules/save" class="rule-row">'
            f'<input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">'
            f'<input type="hidden" name="index" value="{idx}">'
            f'<div class="field"><label>规则名</label><input type="text" name="name" value="{name}" placeholder="例如：高清精选"></div>'
            f'<div class="field"><label>分类（留空=全部）</label><input type="text" name="category" value="{category}" placeholder="全部"></div>'
            f'<div class="field"><label>频道（留空=全部）</label><input type="text" name="channel" value="{channel}" placeholder="全部"></div>'
            f'<div class="field"><label>最小宽</label><input type="number" min="0" name="min_width" value="{r.get("min_width") or 0}"></div>'
            f'<div class="field"><label>最大宽</label><input type="number" min="0" name="max_width" value="{r.get("max_width") or 0}"></div>'
            f'<div class="field"><label>最小高</label><input type="number" min="0" name="min_height" value="{r.get("min_height") or 0}"></div>'
            f'<div class="field"><label>最大高</label><input type="number" min="0" name="max_height" value="{r.get("max_height") or 0}"></div>'
            f'<div class="field"><label>最小体积(MB)</label><input type="number" min="0" step="0.1" name="min_size_mb" value="{r.get("min_size_mb") or 0}"></div>'
            f'<div class="field"><label>最大体积(MB)</label><input type="number" min="0" step="0.1" name="max_size_mb" value="{r.get("max_size_mb") or 0}"></div>'
            f'<div class="field"><label>日期起(YYYY-MM-DD)</label><input type="date" name="date_from" value="{_html.escape(str(r.get("date_from") or ""))}"></div>'
            f'<div class="field"><label>日期止</label><input type="date" name="date_to" value="{_html.escape(str(r.get("date_to") or ""))}"></div>'
            f'<div class="field"><label>自动标签（逗号分隔）*</label><input type="text" name="tags" value="{tags}" required placeholder="精选,高清"></div>'
            f'<div class="field check"><label class="check-label"><input type="checkbox" name="enabled" value="1" {"checked" if enabled else ""}> 启用</label></div>'
            f'<div class="rule-actions"><button type="submit" class="btn primary">保存</button>'
            f'<button type="submit" formaction="/admin/tag-rules/delete" class="btn danger" formnovalidate>删除</button></div>'
            f'</form>'
        )
    if not rows_html:
        rows_html.append('<p class="empty-note">还没有标签规则。新增一条规则后，入库图片将按规则自动打标签。</p>')

    rows_block = "".join(rows_html)

    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>标签规则 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

<a href="#main-content" class="skip-link">跳到主要内容</a>

<header class="hero">

  <div class="hero-inner">

    <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>自动化标签规则</p></div></div>

    <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link active" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

  </div>

</header>

<main id="main-content">

  {notice}

  <section class="config-section">

    <div class="section-head"><div><span class="eyebrow">AUTOMATION</span><h2>自动标签规则</h2><p>按来源 / 尺寸 / 体积 / 时间匹配，命中后为入库图片自动打标签。新规则对新入库图片生效。</p></div></div>

    <div class="rules-grid">

      {rows_block}

    </div>

  </section>

  <section class="config-section">

    <div class="section-head"><div><span class="eyebrow">NEW RULE</span><h2>新增规则</h2><p>留空的匹配条件表示不限制。标签用逗号分隔。</p></div></div>

    <form method="post" action="/admin/tag-rules/add" class="rule-row rule-new">

      <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">

      <div class="field"><label>规则名</label><input type="text" name="name" placeholder="例如：超清横图"></div>

      <div class="field"><label>分类（留空=全部）</label><input type="text" name="category" placeholder="全部"></div>

      <div class="field"><label>频道（留空=全部）</label><input type="text" name="channel" placeholder="全部"></div>

      <div class="field"><label>最小宽</label><input type="number" min="0" name="min_width" value="0"></div>

      <div class="field"><label>最大宽</label><input type="number" min="0" name="max_width" value="0"></div>

      <div class="field"><label>最小高</label><input type="number" min="0" name="min_height" value="0"></div>

      <div class="field"><label>最大高</label><input type="number" min="0" name="max_height" value="0"></div>

      <div class="field"><label>最小体积(MB)</label><input type="number" min="0" step="0.1" name="min_size_mb" value="0"></div>

      <div class="field"><label>最大体积(MB)</label><input type="number" min="0" step="0.1" name="max_size_mb" value="0"></div>

      <div class="field"><label>日期起</label><input type="date" name="date_from"></div>

      <div class="field"><label>日期止</label><input type="date" name="date_to"></div>

      <div class="field"><label>自动标签（逗号分隔）*</label><input type="text" name="tags" required placeholder="精选,高清"></div>

      <div class="field check"><label class="check-label"><input type="checkbox" name="enabled" value="1" checked> 启用</label></div>

      <div class="rule-actions"><button type="submit" class="btn primary">添加规则</button></div>

    </form>

  </section>

  <section class="config-section">

    <div class="section-head"><div><span class="eyebrow">APPLY</span><h2>应用到现有图库</h2><p>将当前规则立即应用到库中所有图片（后台执行，数量大时耗时较长）。</p></div></div>

    <form method="post" action="/admin/tag-rules/apply" style="display:inline"><input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}"><button type="submit" class="btn primary">开始应用</button></form>

  </section>

</main>

<script>

(function () {{
  var tb = document.getElementById('theme-toggle');
  function updateThemeButton() {{
    var dark = document.documentElement.dataset.theme === 'dark';
    tb.querySelector('.theme-icon').textContent = dark ? '\u2600' : '🌙';
    tb.querySelector('.theme-label').textContent = dark ? '浅色模式' : '深色模式';
  }}
  tb.addEventListener('click', function () {{
    var next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try {{ localStorage.setItem('tg-theme', next); }} catch (_) {{}}
    updateThemeButton();
  }});
  updateThemeButton();
}})();
</script>

</body></html>"""


def render_ai_validation_section(
    csrf_token,
    validation=None,
    validation_item=None,
    validation_label="",
    message="",
    error="",
):
    """渲染 AI 人工验证区，既可嵌入整页，也可由前端单独替换。"""
    import html as _html
    from urllib.parse import quote as _quote

    validation = validation or {}
    selected_label = str(validation_label or "")
    total = int(validation.get("total") or 0)
    reviewed = int(validation.get("reviewed") or 0)
    pending = int(validation.get("pending") or 0)
    rounds = int(validation.get("rounds") or (1 if total else 0))
    scarce_labels = [x for x in (validation.get("label_stats") or []) if int(x.get("positive") or 0) < 10]
    generation = validation.get("generation") or {}
    generation_running = bool(generation.get("running"))
    generation_done = int(generation.get("done") or 0)
    generation_total = int(generation.get("total") or 0)
    progress = round(reviewed / total * 100) if total else 0
    filter_options = '<option value="">全部标签</option>' + "".join(
        f'<option value="{_html.escape(str(x.get("label") or ""), quote=True)}" '
        f'{"selected" if str(x.get("label") or "") == selected_label else ""}>'
        f'{_html.escape(str(x.get("label") or ""))}（{int(x.get("reviewed") or 0)}/{int(x.get("total") or 0)}）</option>'
        for x in (validation.get("label_stats") or [])
    )
    feedback = ""
    if message:
        feedback = f'<div class="validation-feedback success" role="status">{_html.escape(message)}</div>'
    elif error:
        feedback = f'<div class="validation-feedback error" role="alert">{_html.escape(error)}</div>'
    elif generation_running:
        progress_text = f"{generation_done}/{generation_total}" if generation_total else "正在准备样本池"
        feedback = f'<div class="validation-feedback success" role="status">正在后台分析候选：{progress_text}</div>'
    elif generation.get("error"):
        feedback = f'<div class="validation-feedback error" role="alert">{_html.escape(str(generation.get("error")))}</div>'
    if generation_running:
        generate_text = f"分层候选生成中 {generation_done}/{generation_total}" if generation_total else "正在准备分层候选"
        generate_disabled = " disabled"
    elif pending:
        generate_text = f"先完成当前 {pending} 张"
        generate_disabled = " disabled"
    elif total:
        generate_text = f"生成第 {rounds + 1} 轮分层候选（高频 + {len(scarce_labels)} 个稀缺标签）"
        generate_disabled = ""
    else:
        generate_text = "生成第一轮验证候选"
        generate_disabled = ""

    review_html = '''<div class="ai-review-empty">
      <b>当前筛选下没有待复核样本</b>
      <p>可以切换标签，或重新生成验证候选。</p>
    </div>'''
    if validation_item:
        rel = str(validation_item.get("file_path") or "")
        label = str(validation_item.get("label") or "")
        image_id = int(validation_item.get("image_id") or 0)
        source_names = {
            "high_score_candidate": "高分命中样本",
            "boundary_candidate": "阈值附近样本",
            "hard_negative_candidate": "阈值下方难例",
            "model_positive_candidate": "模型命中样本",
            "contrast_candidate": "对照负样本",
            "discovery_candidate": "待发现样本",
            "historical_tag_candidate": "历史标签样本",
        }
        suggestion = source_names.get(str(validation_item.get("source") or ""), (
            "模型命中样本" if validation_item.get("suggested") is True
            else ("未命中候选" if validation_item.get("suggested") is False else "待发现样本")
        ))
        label_query = ("&label=" + _quote(selected_label)) if selected_label else ""
        fallback_url = f"/admin/ai-classify?after={image_id}{label_query}#ai-validation"
        fragment_url = f"/admin/ai-classify/validation/fragment?after={image_id}{label_query}"
        review_html = f'''<div class="ai-review-card">
          <figure class="ai-review-media">
            <div class="ai-review-frame"><img src="/images/{_quote(rel, safe='/')}" alt="待复核图片"></div>
            <figcaption>图片 #{image_id}</figcaption>
          </figure>
          <div class="ai-review-content">
            <span class="ai-review-kicker">当前判断目标</span>
            <h3>{_html.escape(label)}</h3>
            <dl class="ai-review-meta"><div><dt>候选来源</dt><dd>{suggestion}</dd></div><div><dt>操作方式</dt><dd>判断图片是否符合目标标签</dd></div></dl>
            <form id="ai-review-form" method="post" action="/admin/ai-classify/review" class="ai-review-actions">
              <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
              <input type="hidden" name="label" value="{_html.escape(label, quote=True)}">
              <input type="hidden" name="filter_label" value="{_html.escape(selected_label, quote=True)}">
              <input type="hidden" name="image_id" value="{image_id}">
              <button id="review-positive" class="btn primary" name="expected" value="1"><kbd>1</kbd> 符合标签</button>
              <button id="review-negative" class="btn" name="expected" value="0"><kbd>2</kbd> 不符合</button>
              <a id="review-skip" class="btn" href="{fallback_url}" data-fragment-url="{fragment_url}"><kbd>S</kbd> 暂时跳过</a>
            </form>
            <p class="ai-review-hint">支持键盘快捷键 1、2、S。操作后只更新此验证区。</p>
          </div>
        </div>'''

    return f'''<div id="ai-validation" class="task-output ai-validation-panel" data-label="{_html.escape(selected_label, quote=True)}" data-generating="{1 if generation_running else 0}">
      <div class="ai-validation-head">
        <div><span class="eyebrow">VALIDATION</span><h2>人工验证集</h2><p>人工结果用于计算指标和调整每个标签的识别阈值。</p></div>
        <div class="ai-validation-progress" aria-label="已完成 {progress}%"><strong>{progress}%</strong><span>复核进度</span></div>
      </div>
      <div class="ai-validation-stats">
        <article><span>候选总数</span><strong>{total}</strong></article>
        <article><span>已经复核</span><strong>{reviewed}</strong></article>
        <article><span>等待复核</span><strong>{pending}</strong></article>
      </div>
      <div class="ai-validation-toolbar">
        <form id="ai-validation-filter" method="get" action="/admin/ai-classify#ai-validation">
          <label for="ai-validation-label">查看标签</label>
          <select id="ai-validation-label" name="label">{filter_options}</select>
          <noscript><button class="btn">筛选</button></noscript>
        </form>
        <form id="ai-validation-generate" method="post" action="/admin/ai-classify/validation/generate">
          <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
          <input type="hidden" name="label" value="{_html.escape(selected_label, quote=True)}">
          <button class="btn"{generate_disabled}>{generate_text}</button>
        </form>
        <form id="ai-validation-reset" method="post" action="/admin/ai-classify/validation/reset"
              onsubmit="return confirm('将删除全部 {reviewed} 条复核记录并重新生成第一轮候选（旧数据自动备份为 archive），确定继续？')">
          <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
          <button class="btn danger" {' disabled' if generation_running else ''}>重置验证集重新开始</button>
        </form>
      </div>
      {feedback}
      <div class="ai-validation-body">{review_html}</div>
    </div>'''


def render_ai_classify_page(
    csrf_token,
    cfg,
    ai_result=None,
    test_result=None,
    validation=None,
    validation_item=None,
    validation_label="",
    evaluation=None,
    metrics24=None,

    redis_status=None,
    message="",
    error="",
):
    """渲染「AI 自动分类」独立页面：本地视觉+关键词分类 / 标签与阈值配置。"""
    import html as _html
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{_html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{_html.escape(error)}</p></div></div>'

    cfg = cfg or {}
    enabled = "checked" if bool(cfg.get("enabled", True)) else ""
    keywords = cfg.get("keywords") or []
    kw_text = "\n".join(
        f"{str(k.get('keyword') or '')}:{str(k.get('tag') or '')}"
        for k in keywords if isinstance(k, dict)
    )
    model = cfg.get("model") or {}
    model_on = "checked" if bool(model.get("enabled", False)) else ""
    model_max_tags = max(1, min(8, int(model.get("max_tags_per_image") or 3)))
    model_path = _html.escape(str(model.get("model_path") or ""))
    # 标签管理：labels 列表 + 每标签严格阈值
    labels = cfg.get("labels") or []
    strict = model.get("strict_thresholds") or {}
    if not isinstance(strict, dict):
        strict = {}
    strict_count = sum(1 for v in strict.values() if v is not None and str(v) != "")
    label_rows = ""
    for it in labels:
        if not isinstance(it, dict):
            continue
        n = str(it.get("name") or "").strip()
        if not n:
            continue
        p = str(it.get("prompt") or "").strip()
        th = strict.get(n, "")
        label_rows += (
            "<tr>"
            f'<td style="padding:6px"><input type="text" name="label_name" value="{_html.escape(n)}" style="width:100%"></td>'
            f'<td><textarea class="ai-prompt" name="label_prompt" rows="2" placeholder="使用具体中文描述，重建向量后生效">{_html.escape(p)}</textarea></td>'
            f'<td><input class="ai-threshold" type="number" step="0.01" min="0" max="1" name="label_threshold" value="{_html.escape(str(th))}" placeholder="阈值（缺失用 0.42）"></td>'
            f'<td><button type="submit" formaction="/admin/ai-label/delete" formnovalidate name="label" value="{_html.escape(n, quote=True)}" class="btn danger" onclick="return confirm(\'确定删除标签「{_html.escape(n)}」？已打该标签的图片不受影响，但后续不再识别该标签。\')">删除</button></td>'
            "</tr>"
        )

    ai_result = ai_result or {}
    res_running = bool(ai_result.get("running"))
    res_scanned = int(ai_result.get("scanned") or 0)
    res_total = int(ai_result.get("total") or 0)
    res_pct = max(0, min(100, int(ai_result.get("pct") or 0)))
    raw_detail = str(ai_result.get("detail") or "").strip()
    raw_time = str(ai_result.get("time") or "").strip()
    res_detail = _html.escape(raw_detail if raw_detail and raw_detail != "尚未运行" else "暂无运行中任务")
    res_time = _html.escape(raw_time or "-")
    if res_running:
        res_detail = f"执行中：已分类 {res_scanned}/{res_total} 张（{res_pct}%）"
    res_progress = ""
    if res_running and res_total:
        res_progress = (
            f'<div style="height:8px;background:#e4e3dd;border-radius:4px;overflow:hidden;'
            f'max-width:480px;margin-top:10px"><div style="height:100%;width:{res_pct}%;'
            f'background:#9eacea;transition:width .3s"></div></div>'
        )
    has_run = bool(ai_result.get("scanned")) or (raw_time not in ("", "-")) or (raw_detail not in ("", "尚未运行"))
    res_btn_disabled = " disabled" if res_running else ""
    stop_btn = (
        '<button type="submit" name="action" value="ai_classify_stop" class="btn warning">停止识别</button>'
        if res_running
        else ""
    )
    model_state = "已启用" if model_on else "未启用"
    label_count = len([item for item in labels if isinstance(item, dict) and item.get("name")])
    if res_running or has_run:
        telemetry = (
            "本次任务：" +
            f"平均 {float(ai_result.get('avg_ms') or 0):.0f} ms · P95 {float(ai_result.get('p95_ms') or 0):.0f} ms · "
            f"无命中 {int(ai_result.get('no_hits') or 0)} · 失败 {int(ai_result.get('failures') or 0)} · "
            f"峰值内存 {float(ai_result.get('peak_memory') or 0) / 1024 / 1024:.1f} MB"
        )
    else:
        telemetry = "本次任务暂无统计（下方为近 24 小时汇总）"
    test_html = ""
    if test_result:
        rows = "".join(
            f"<tr><td>{_html.escape(str(x.get('tag') or ''))}</td><td>{float(x.get('score') or 0):.4f}</td>"
            f"<td>{float(x.get('threshold') or 0):.4f}</td><td>{'命中' if x.get('selected') else _html.escape(str(x.get('reason') or '未命中'))}</td></tr>"
            for x in (test_result.get("scores") or [])[:5]
        )
        tags = "、".join(test_result.get("tags") or []) or "无命中"
        test_html = (
            f'<div class="task-output ai-diagnostic"><b>图片 #{int(test_result.get("image_id") or 0)}：{_html.escape(tags)}</b>'
            f'<p>耗时 {float(test_result.get("latency_ms") or 0):.0f} ms · '
            f'{"低置信度，建议人工复核" if test_result.get("uncertain") else "置信度正常"}</p>'
            f'<table class="ai-label-table"><tr><th>Top 5</th><th>分数</th><th>阈值</th><th>最终判断</th></tr>{rows}</table></div>'
        )
    validation = validation or {}
    evaluation = evaluation or {}
    metrics24 = metrics24 or {}
    redis_status = redis_status or {}
    hourly_rows = metrics24.get("hourly") or []
    _hmax = max((int(x.get("scanned") or 0) for x in hourly_rows), default=0) or 1
    hourly_html = "".join(
        f'<div class="hour-cell{" dim" if int(x.get("scanned") or 0) <= 0 else ""}" title="{x.get("h")}:00 扫描 {int(x.get("scanned") or 0)} 张">'
        f'<i style="height:{max(2, round(56 * int(x.get("scanned") or 0) / _hmax))}px"></i>'
        f'<small>{x.get("h")}</small></div>'
        for x in hourly_rows
    ) or '<div class="muted">暂无运行数据</div>'
    redis_badge = (
        f'<span class="redis-ok">Redis 正常</span>' if redis_status.get("ok") else 
        f'<span class="redis-down">Redis 降级（{int(redis_status.get("degraded_count") or 0)} 次 · {_html.escape(str(redis_status.get("last_degraded") or "-"))}）</span>'
    )
    telemetry24 = (
        f"24小时：{int(metrics24.get('runs') or 0)} 次任务 · {int(metrics24.get('scanned') or 0)} 张 · "
        f"平均 {float(metrics24.get('avg_ms') or 0):.0f} ms · P50 {float(metrics24.get('p50_ms') or 0):.0f} ms · P95峰值 {float(metrics24.get('p95_ms') or 0):.0f} ms · "
        f"失败 {int(metrics24.get('failures') or 0)} · 无命中 {int(metrics24.get('no_hits') or 0)} · {redis_badge}"
    )
    hourly_block = (
        f'<div class="hourly-chart"><span class="hourly-title">近 24 小时扫描量（每小时）</span>'
        f'<div class="hour-bars">{hourly_html}</div></div>'
        if hourly_rows else ""
    )
    validation_html = render_ai_validation_section(
        csrf_token, validation, validation_item, validation_label
    )
    def _render_calib_curve(x):
        """逐标签校准曲线：precision / recall vs 阈值（0.30-0.60），标注当前与建议阈值。"""
        curve = x.get("curve") or []
        if not curve:
            return ""
        W, H, PL, PR, PT, PB = 620, 132, 40, 12, 12, 18
        iw, ih = W - PL - PR, H - PT - PB

        def px(t):
            return PL + (float(t) - 0.30) / 0.30 * iw

        def py(v):
            return PT + (1.0 - max(0.0, min(1.0, float(v)))) * ih

        grid = ""
        for v in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = py(v)
            grid += (
                '<line x1="' + str(PL) + '" y1="' + f"{y:.1f}" + '" x2="' + str(W - PR)
                + '" y2="' + f"{y:.1f}" + '" stroke="rgba(128,128,128,0.16)"/>'
                '<text x="' + str(PL - 5) + '" y="' + f"{y + 3:.1f}" + '" class="cv-t">' + f"{v:.2f}" + "</text>"
            )
        for t in (0.30, 0.40, 0.50, 0.60):
            xv = px(t)
            grid += (
                '<line x1="' + f"{xv:.1f}" + '" y1="' + str(PT) + '" x2="' + f"{xv:.1f}"
                + '" y2="' + str(H - PB) + '" stroke="rgba(128,128,128,0.14)"/>'
                '<text x="' + f"{xv - 8:.1f}" + '" y="' + str(H - 4) + '" class="cv-t">' + f"{t:.2f}" + "</text>"
            )
        pts_p = " ".join(f"{px(p['t']):.1f},{py(p['p']):.1f}" for p in curve)
        pts_r = " ".join(f"{px(p['t']):.1f},{py(p['r']):.1f}" for p in curve)
        cur_t = float(x.get("threshold") or 0.42)
        sug_t = float(x.get("suggested_threshold") or cur_t)
        marks = ""
        if 0.30 <= cur_t <= 0.60:
            marks += (
                '<line x1="' + f"{px(cur_t):.1f}" + '" y1="' + str(PT) + '" x2="' + f"{px(cur_t):.1f}"
                + '" y2="' + str(H - PB) + '" stroke="#9EACEA" stroke-width="1.4" stroke-dasharray="4,3"/>'
                '<text x="' + f"{px(cur_t) - 22:.1f}" + '" y="' + str(PT + 10) + '" class="cv-t" fill="#9EACEA">当前 ' + f"{cur_t:.2f}" + "</text>"
            )
        if 0.30 <= sug_t <= 0.60:
            marks += (
                '<line x1="' + f"{px(sug_t):.1f}" + '" y1="' + str(PT) + '" x2="' + f"{px(sug_t):.1f}"
                + '" y2="' + str(H - PB) + '" stroke="#52C41A" stroke-width="1.4" stroke-dasharray="6,3"/>'
                '<text x="' + f"{px(sug_t) + 4:.1f}" + '" y="' + str(PT + 10) + '" class="cv-t" fill="#52C41A">建议 ' + f"{sug_t:.2f}" + "</text>"
            )
        return (
            '<svg class="ai-calib" viewBox="0 0 ' + str(W) + " " + str(H) + '" role="img" aria-label="标签 ' + str(x.get("label") or "")
            + ' 校准曲线">' + grid + '<polyline points="' + pts_p + '" fill="none" stroke="#8BC8EA" stroke-width="2"/>'
            + '<polyline points="' + pts_r + '" fill="none" stroke="#F4B393" stroke-width="2"/>' + marks
            + '<text x="' + str(PL) + '" y="' + str(H - 4) + '" class="calib-legend" fill="#8BC8EA">— 精确率</text>'
            + '<text x="' + str(PL + 80) + '" y="' + str(H - 4) + '" class="calib-legend" fill="#F4B393">— 召回率</text>'
            + "</svg>"
        )

    def _metric_row_short(x, csrf):
        rec = str(x.get("recommendation") or "collect")
        label = str(x.get("label") or "")
        base_cells = (
            "<td>" + str(int(x.get('samples') or 0)) + "<small>正 " + str(int(x.get('positive') or 0))
            + " / 负 " + str(int(x.get('negative') or 0)) + "</small></td>"
        )
        if rec == "collect":
            cells = "<td>—</td><td>—</td><td>—</td><td>—</td>"
            thresh = "<td>" + format(float(x.get('threshold') or 0), '.3f') + "<small>样本不足，不应用</small></td>"
            action = (
                '<form method="post" action="/admin/ai-classify/validation/generate" class="rule-actions" style="margin-top:6px">'
                '<input type="hidden" name="csrf" value="' + str(csrf) + '">'
                '<input type="hidden" name="label" value="' + str(label) + '">'
                '<button class="btn small">补充正负样本</button></form>')
        else:
            cells = (
                "<td>" + format(float(x.get('precision') or 0), '.1%') + "</td>"
                + "<td>" + format(float(x.get('recall') or 0), '.1%') + "</td>"
                + "<td>" + format(float(x.get('f1') or 0), '.1%') + "</td>"
                + "<td>" + format(float(x.get('f05') or 0), '.1%') + "</td>"
            )
            thresh = (
                "<td>" + format(float(x.get('threshold') or 0), '.3f') + " → "
                + format(float(x.get('suggested_threshold') or 0), '.3f')
                + "<small>建议 F0.5 " + format(float(x.get('suggested_f05') or 0), '.1%') + "</small></td>"
            )
            action = ""
        curve_row = ""
        curve_svg = _render_calib_curve(x)
        if curve_svg:
            curve_row = '<tr class="metric-curve-row"><td colspan="7">' + curve_svg + "</td></tr>"
        return (
            '<tr class="metric-' + rec + '">'
            + "<td><b>" + str(label) + "</b><small>" + str(x.get('recommendation_text') or '')
            + "</small>" + action + "</td>"
            + base_cells + cells + thresh + "</tr>" + curve_row
        )
    metric_rows = "".join(
        _metric_row_short(x, csrf_token) for x in (validation.get("metrics") or [])
    )

    applicable_thresholds = int(validation.get("applicable_thresholds") or 0)
    apply_threshold_button = (
        f'<form method="post" action="/admin/ai-classify/validation/apply-thresholds" class="rule-actions">'
        f'<input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">'
        f'<button class="btn" onclick="return confirm(\'仅应用样本充分、建议精确率至少 80%、召回率至少 25% 且 F0.5 明显提升的 {applicable_thresholds} 个阈值，确认继续？\')">应用 {applicable_thresholds} 个可靠建议</button></form>'
        if applicable_thresholds else ""
    )

    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>AI 分类 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

  <header class="hero">

    <div class="hero-inner">

      <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>AI 自动分类</p></div></div>

      <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link active" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

    </div>

  </header>

  <main class="page-main">

    {notice}

    <div class="section-head"><div><span class="eyebrow">AI</span><h2>AI 自动分类</h2><p>图像内容识别自动打标签（不移动文件 / 不改分类目录）。本地视觉特征 + 关键词语义零依赖实时分类。入库新图自动叠加本地分类。</p></div></div>

    <div class="ai-tabs" role="tablist" aria-label="AI 分类功能区">
      <button type="button" class="ai-tab-btn active" data-pane="overview">概览</button>
      <button type="button" class="ai-tab-btn" data-pane="labels">标签配置</button>
      <button type="button" class="ai-tab-btn" data-pane="validation">验证评估</button>
    </div>

    <div class="ai-pane active" data-pane="overview">

    <div class="ai-overview" aria-label="AI 分类配置概览">
      <article><span>本地 CLIP</span><strong>{model_state}</strong><small>Chinese-CLIP · CPU</small></article>
      <article><span>识别标签</span><strong>{label_count} 个</strong><small>每张最多 {model_max_tags} 个</small></article>
      <article><span>逐标签阈值</span><strong>{strict_count} 个</strong><small>缺失标签用 0.42 兜底</small></article>
    </div>

    <div class="section-head task-output" style="margin-top:20px"><div><span class="eyebrow">TASK</span><h2>分类任务</h2><p>{res_detail}<br><small>时间：{res_time}<br>{telemetry}<br>{telemetry24}</small></p>{res_progress}{hourly_block}
      <form method="post" action="/admin/action?from=aiclassify" class="rule-actions" style="margin-top:14px;max-width:760px">
        <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
        <button type="submit" name="action" value="ai_classify" class="btn primary"{res_btn_disabled}>开始全库分类</button>
        {stop_btn}
        <button type="submit" name="action" value="rebuild_embeddings" class="btn">重建标签向量</button>
        <button type="submit" name="action" value="reset_ai_classify" class="btn danger" onclick="return confirm('将删除全部已分类数据并重新识别全库，确定执行？')">删除分类数据重新识别</button>
      </form>
    </div></div>

    </div>

    <form method="post" action="/admin/ai-classify/save" class="rule-row rule-new ai-config">
      <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">

      <div class="ai-pane" data-pane="labels">

      <div class="field check" style="flex:1 1 100%"><label class="check-label"><input type="checkbox" name="enabled" value="1" {enabled}> 启用 AI 自动分类</label></div>

      <div class="field" style="flex:1 1 100%"><label>本地关键词规则（每行：关键词:标签，命中文件名 / 频道名自动打标签）</label><textarea class="kw-text" name="keywords" rows="7" placeholder="cos:cosplay&#10;jk:jk&#10;丝袜:丝袜&#10;写真:写真">{_html.escape(kw_text)}</textarea></div>

      <div class="field" style="flex:1 1 100%;margin-top:8px;padding-top:12px;border-top:1px solid var(--border-color)"><label><b>本地 CLIP 模型（可选，ONNX · CPU 运行 · 识别服装/风格）</b></label></div>

      <div class="field check" style="flex:1 1 22%"><label class="check-label"><input type="checkbox" name="model_enabled" value="1" {model_on}> 启用本地 CLIP</label></div>

      <div class="field" style="flex:1 1 46%"><label>模型文件（部署时固定）</label><input type="text" value="{model_path}" disabled placeholder="/data/model/cn_clip_visual.onnx"></div>


      <div class="field" style="flex:1 1 18%"><label>每张最多标签</label><input type="number" min="1" max="8" name="model_max_tags" value="{model_max_tags}"></div>

      <div class="field" style="flex:1 1 100%;margin-top:8px;padding-top:12px;border-top:1px solid var(--border-color)"><label><b>标签管理（AI 输出标签，可增删改；点「保存配置」生效，新增 / 修改识别词后点「重建标签向量」）</b></label></div>

      <div class="field ai-table-wrap">
        <table class="ai-label-table">
          <tr style="background:var(--card-color)">
            <th style="text-align:left;padding:6px;width:18%">标签名</th>
            <th style="text-align:left;padding:6px;width:52%">CLIP 识别词</th>
            <th style="text-align:left;padding:6px;width:14%">严格阈值</th>
            <th style="text-align:left;padding:6px;width:16%">操作</th>
          </tr>
          {label_rows}
          <tr>
            <td style="padding:6px"><input type="text" name="new_label_name" placeholder="新标签名" style="width:100%"></td>
            <td><textarea class="ai-prompt" name="new_label_prompt" rows="2" placeholder="具体描述人物、服装、颜色与可见特征"></textarea></td>
            <td><input class="ai-threshold" type="number" step="0.01" min="0" max="1" name="new_label_threshold" placeholder="全局"></td>
            <td style="padding:6px"><span style="color:var(--text-secondary);font-size:12px">填这三格保存即新增</span></td>
          </tr>
        </table>
      </div>

    </div>

      <div class="rule-actions" style="flex:1 1 100%">
        <button type="submit" class="btn primary">保存配置</button>
      </div>

    </form>

    <div class="ai-pane" data-pane="validation">

    <section class="ai-tools-grid">
      <div class="task-output"><span class="eyebrow">DIAGNOSE</span><h2>单图识别诊断</h2><p>输入图库图片 ID，显示 Top 5 分数、实际阈值和互斥/数量规则。</p><form method="post" action="/admin/ai-classify/test" class="rule-actions"><input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}"><input name="image_id" type="number" min="1" required placeholder="图片 ID"><button class="btn primary">开始测试</button></form>{test_html}</div>
      {validation_html}
    </section>

    <div class="task-output ai-evaluation" style="margin-top:20px"><span class="eyebrow">EVALUATION</span><h2>逐标签评估与阈值建议</h2><p>{'评估中：' + str(int(evaluation.get('done') or 0)) + '/' + str(int(evaluation.get('total') or 0)) + ('（复用已有分数 ' + str(int(evaluation.get('reused') or 0)) + ' · 重新识别 ' + str(int(evaluation.get('computed') or 0)) + '）' if not evaluation.get('force_rescore') else '（强制全量重算）') if evaluation.get('running') else ('上次评估：' + str(evaluation.get('time') or validation.get('updated_at') or '尚未运行') + ('（复用 ' + str(int(evaluation.get('reused') or 0)) + ' · 重算 ' + str(int(evaluation.get('computed') or 0)) + '）' if evaluation.get('time') else ''))}。评估使用人工复核为正/负的样本按当前模型计算分数，得出各标签精确率/召回率与建议阈值；可信建议（每类至少 10 正 10 负、建议精确率≥80%、召回率≥25%、F0.5 提升）可一键应用。</p><div class="evaluation-actions"><form method="post" action="/admin/ai-classify/validation/evaluate" class="rule-actions"><input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}"><label class="check-label" style="font-size:12px"><input type="checkbox" name="force" value="1"> 强制重新识别全部样本分数（模型/识别词刚改动后勾选，较慢）</label><button class="btn primary" {'disabled' if evaluation.get('running') else ''}>重新计算指标</button></form>{apply_threshold_button}</div><div class="ai-table-wrap"><table class="ai-label-table"><tr><th>标签 / 结论</th><th>样本分布</th><th>精确率</th><th>召回率</th><th>F1</th><th>F0.5</th><th>当前 → 建议阈值</th></tr>{metric_rows}</table></div></div>

    </div>

  </main>

  <script src="/admin-theme.js?v=1"></script>

  <script>
  function bindAiValidation() {{
    var section = document.getElementById('ai-validation');
    if (!section || section.dataset.bound === '1') return;
    section.dataset.bound = '1';
    var feedbackTimer = null;
    function showError(message) {{
      var box = section.querySelector('.validation-feedback');
      if (!box) {{
        box = document.createElement('div');
        box.className = 'validation-feedback error';
        box.setAttribute('role', 'alert');
        section.querySelector('.ai-validation-body').before(box);
      }}
      box.className = 'validation-feedback error';
      box.textContent = message;
      clearTimeout(feedbackTimer);
      feedbackTimer = setTimeout(function () {{ box.remove(); }}, 5000);
    }}
    async function replaceSection(url, options) {{
      section.classList.add('is-loading');
      section.setAttribute('aria-busy', 'true');
      try {{
        options = options || {{}};
        options.credentials = 'same-origin';
        options.cache = 'no-store';
        options.headers = Object.assign({{'Accept':'text/html','X-TG-Fragment':'ai-validation'}}, options.headers || {{}});
        var response = await fetch(url, options);
        var text = await response.text();
        var template = document.createElement('template');
        template.innerHTML = text.trim();
        var next = template.content.querySelector('#ai-validation');
        if (!next) throw new Error('登录状态或页面已过期，请刷新页面。');
        section.replaceWith(next);
        bindAiValidation();
        return response.ok;
      }} catch (error) {{
        section.classList.remove('is-loading');
        section.removeAttribute('aria-busy');
        showError(error.message || '网络请求失败，请重试。');
        return false;
      }}
    }}
    async function postSection(form, submitter) {{
      if (section.classList.contains('is-loading')) return false;
      section.classList.add('is-loading');
      section.setAttribute('aria-busy', 'true');
      try {{
        var csrfResponse = await fetch('/admin/csrf', {{
          headers: {{'Accept':'application/json'}}, credentials:'same-origin', cache:'no-store'
        }});
        if (!csrfResponse.ok) throw new Error('登录状态已过期，请刷新页面。');
        var csrfData = await csrfResponse.json();
        var csrfInput = form.querySelector('input[name="csrf"]');
        if (!csrfInput || !csrfData.csrf) throw new Error('无法获取最新页面令牌，请刷新后重试。');
        csrfInput.value = csrfData.csrf;
        var data = new URLSearchParams();
        new FormData(form).forEach(function (value, key) {{ data.append(key, String(value)); }});
        if (submitter && submitter.name) data.set(submitter.name, submitter.value);
        return replaceSection(form.action, {{method:'POST', body:data}});
      }} catch (error) {{
        section.classList.remove('is-loading');
        section.removeAttribute('aria-busy');
        showError(error.message || '网络请求失败，请重试。');
        return false;
      }}
    }}
    var filter = section.querySelector('#ai-validation-label');
    if (filter) filter.addEventListener('change', function () {{
      var label = filter.value;
      var url = '/admin/ai-classify/validation/fragment?label=' + encodeURIComponent(label);
      replaceSection(url).then(function (ok) {{
        if (ok) history.replaceState(null, '', '/admin/ai-classify' + (label ? '?label=' + encodeURIComponent(label) : '') + '#ai-validation');
      }});
    }});
    var reviewForm = section.querySelector('#ai-review-form');
    if (reviewForm) reviewForm.addEventListener('submit', function (event) {{
      event.preventDefault();
      var submitter = event.submitter;
      postSection(reviewForm, submitter);
    }});
    var skip = section.querySelector('#review-skip');
    if (skip) skip.addEventListener('click', function (event) {{
      event.preventDefault();
      replaceSection(skip.dataset.fragmentUrl);
    }});
    var generate = section.querySelector('#ai-validation-generate');
    if (generate) generate.addEventListener('submit', function (event) {{
      event.preventDefault();
      postSection(generate, event.submitter);
    }});
    if (section.dataset.generating === '1') {{
      window.setTimeout(function () {{
        var label = section.dataset.label || '';
        replaceSection('/admin/ai-classify/validation/fragment?label=' + encodeURIComponent(label));
      }}, 2000);
    }}
  }}
  bindAiValidation();
  document.addEventListener('keydown', function (event) {{
    if (event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName)) return;
    if (document.getElementById('ai-validation')?.classList.contains('is-loading')) return;
    if (event.key === '1') document.getElementById('review-positive')?.click();
    if (event.key === '2') document.getElementById('review-negative')?.click();
    if (event.key.toLowerCase() === 's') document.getElementById('review-skip')?.click();
  }});
  </script>

</body></html>"""


def _render_cleanup_section(csrf_token, cleanup=None):
    token = html.escape(csrf_token, quote=True)
    cleanup = cleanup or {}
    c_enabled = "checked" if bool(cleanup.get("enabled", False)) else ""
    c_interval = int(cleanup.get("interval_hours", 24))
    c_keep = int(cleanup.get("keep_days", 90))
    c_min_mb = float(cleanup.get("min_size_mb", 0) or 0)
    c_max_w = int(cleanup.get("max_width", 0) or 0)

    return f"""
    <section class="config-section" id="disk-cleanup">
      <div class="section-head"><div><span class="eyebrow">CLEANUP</span><h2>磁盘自动清理</h2><p>按保留天数及图片条件清理旧图，直接释放磁盘空间。</p></div></div>
          <form method="post" action="/admin/cleanup" class="cleanup-settings">
            <input type="hidden" name="csrf" value="{token}">
            <div class="field check"><label class="check-label"><input type="checkbox" name="enabled" value="1" {c_enabled}> 启用自动清理</label></div>
            <div class="field"><label>清理周期（小时）</label><input type="number" min="1" name="interval_hours" value="{c_interval}"></div>
            <div class="field"><label>保留天数（超过即删）</label><input type="number" min="1" name="keep_days" value="{c_keep}"></div>
            <div class="field"><label>仅删小于（MB，0=不限）</label><input type="number" min="0" step="0.1" name="min_size_mb" value="{c_min_mb}"></div>
            <div class="field"><label>仅删宽度≤（px，0=不限）</label><input type="number" min="0" name="max_width" value="{c_max_w}"></div>
            <div class="rule-actions">
              <button type="submit" class="btn primary">保存配置</button>
              <button type="submit" formaction="/admin/cleanup/run" formnovalidate class="btn danger">立即清理</button>
            </div>
          </form>
      <p class="scan-help">“立即清理”使用已保存的配置；修改条件后请先保存配置。</p>
    </section>
    """


def render_junk_page(
    csrf_token,
    scan_state=None,
    scan_data=None,
    junk_log=None,
    deleted_count=None,
    db_total=None,
    kept_count=None,
    unscanned=None,
    message="",
    error="",
    status=None,
    cleanup=None,
):
    """渲染「图库检测」独立页面：OCR 识别聊天截屏 / 文字广告，确认后删除。"""
    import html as _html
    from urllib.parse import quote as _quote
    detection_script = """<script>
    (()=>{let busy=false;
    async function refresh(){try{const r=await fetch('/api/status');if(!r.ok)return;const d=await r.json();const info=d.similar_scan||{};const job=(d.background_jobs||[]).find(j=>j.label==='相似图检测');document.getElementById('similar-detection-status').textContent=job&&['queued','running','error'].includes(job.state)?job.detail:(info.detail||'尚未扫描');document.getElementById('similar-detection-time').textContent=info.time||'—';}catch(e){}}
    document.querySelectorAll('[data-library-action]').forEach(b=>b.onclick=async()=>{if(busy)return;busy=true;b.disabled=true;try{const c=await(await fetch('/admin/csrf')).json();const r=await fetch('/admin/library/action',{method:'POST',body:new URLSearchParams({csrf:c.csrf,action:b.dataset.libraryAction})});const d=await r.json();if(!d.ok)throw Error(d.error||'提交失败');document.getElementById('similar-detection-status').textContent='已提交，等待后台任务执行';setTimeout(refresh,1000);}catch(e){document.getElementById('similar-detection-status').textContent=e.message;}finally{busy=false;b.disabled=false;}});setInterval(refresh,15000);refresh();})();
    </script>"""
    similar = (status or {}).get('similar_scan') or {}
    similar_detail = _html.escape(str(similar.get('detail') or '尚未扫描'))
    similar_time = _html.escape(str(similar.get('time') or '—'))
    history_rows = ''.join('<tr><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
        _html.escape(str(r.get('created_at') or '')),
        _html.escape(str(r.get('file_path') or '')),
        int(r.get('kept_id') or 0)) for r in (status or {}).get('similar_dupes', []))
    similarity_history = ('<details><summary>历史相似图清理记录</summary><div class="table-wrap"><table><thead><tr><th>时间</th><th>文件</th><th>保留图片 ID</th></tr></thead><tbody>' + history_rows + '</tbody></table></div></details>') if history_rows else ''
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{_html.escape(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{_html.escape(error)}</p></div></div>'

    from .junk_detect import progress_state
    scan_state = progress_state(scan_state or {}, scan_data or {})
    running = bool(scan_state.get("running"))
    scanned = int(scan_state.get("scanned") or 0)
    total = int(scan_state.get("total") or 0)
    found = int(scan_state.get("found") or 0)
    started = _html.escape(str(scan_state.get("started") or ""))
    finished = _html.escape(str(scan_state.get("finished") or ""))
    scan_err = _html.escape(str(scan_state.get("error") or ""))
    cancelled = bool(scan_state.get("cancelled"))
    pct = (scanned * 100 // total) if total else 0

    items = (scan_data or {}).get("items") or []
    pending = [it for it in items if it.get("status") not in ("deleted", "kept")]
    # 已删除数取删除日志总行数（文件），与「删除日志」板块一致；进程重启后不再归零
    if deleted_count is None:
        deleted_count = len(junk_log or [])

    def _thumb(it):
        rel = it.get("file_path") or ""
        url = "/images/" + _quote(rel, safe="/")
        return url

    pending_html = []
    for it in pending:
        rid = int(it.get("id") or 0)
        rel = _html.escape(str(it.get("file_path") or ""))
        boxes = int(it.get("boxes") or 0)
        ratio = float(it.get("ratio") or 0)
        texts = it.get("texts") or []
        text_pv = _html.escape(" | ".join(str(t) for t in texts[:8]))
        url = _thumb(it)
        pending_html.append(
            f'<div class="junk-card">'
            f'<label class="junk-thumb"><input type="checkbox" name="ids" value="{rid}" class="junk-check"><img src="{url}" loading="lazy" alt="{rel}"></label>'
            f'<div class="junk-info"><code>{rel}</code>'
            f'<div class="junk-meta">文字框 <b>{boxes}</b> · 面积占比 <b>{ratio:.1%}</b></div>'
            f'<div class="junk-text">{text_pv or "—"}</div>'
            f'</div></div>'
        )
    pending_block = "".join(pending_html) if pending_html else '<p class="empty-note">还没有疑似垃圾图。点击「重新扫描全库」对全库图片做 OCR 文字检测，识别聊天截屏 / 文字广告。</p>'

    log_lines = junk_log or []
    log_block = "".join(
        f"<tr><td>{_html.escape(str(ln))}</td></tr>" for ln in log_lines[:30]
    ) or '<tr><td class="empty-note">还没有删除记录</td></tr>'

    status_line = "扫描失败" if scan_err else ("扫描中" if running else ("已停止" if cancelled else ("已完成" if finished else "未开始")))
    # 上次扫描时间：进程内为空时用扫描结果文件兜底（容器重建后仍可显示历史记录）
    last_scan = started or str((scan_data or {}).get("scanned_at") or "")
    last_finish = finished
    # 进度目标：优先用实时图库总数（删除后与图库实际一致），pct 上限 100%
    total_display = total
    pct2 = min(100, (scanned * 100 // total_display) if total_display else 0)
    prog = f'''
      <div class="junk-progress" id="junk-progress">
        <div class="prog-row"><span class="prog-label">进度</span><span class="prog-val">{scanned} / {total_display}（{pct2}%）</span></div>
        <div class="prog-bar"><div class="prog-fill" style="width:{pct2}%"></div></div>
        <div class="prog-row"><span class="prog-label">状态</span><span class="prog-val">{status_line}</span></div>
        <div class="prog-row"><span class="prog-label">疑似</span><span class="prog-val"><b>{len(pending)}</b> 张待确认 · 已归档 {kept_count or 0} 张 · 已删除 {deleted_count} 张 · 待扫新图 {unscanned or 0}</span></div>
      </div>'''

    scan_actions = f'''
      <form method="post" action="/admin/junk/scan" class="inline-form" id="junk-scan-form">
        <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
        <button type="submit" class="btn primary" id="junk-scan-btn" {"disabled" if running else ""}>{"扫描中…" if running else "重新扫描全库"}</button>
      </form>
      <form method="post" action="/admin/junk/stop" class="inline-form" id="junk-stop-form">
        <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
        <button type="submit" class="btn" id="junk-stop-btn" {"disabled" if not running else ""}>停止</button>
      </form>
      <form method="post" action="/admin/junk/complete" class="inline-form" id="junk-complete-form">
        <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
        <button type="submit" class="btn" id="junk-complete-btn" {"disabled" if (running or not pending) else ""} onclick="return confirm('确认完成本轮？待确认的 {len(pending)} 张将标记为保留并归档，不再列出，下次也不再扫描；之后新入库图片将自动开始新一轮扫描。')">完成本轮（{len(pending)}）</button>
      </form>'''

    return f"""<!doctype html>

<html lang="zh-CN">

<head>

  <meta charset="utf-8">

  <meta name="viewport" content="width=device-width,initial-scale=1">

  <title>图库检测 · TG 图库控制台</title>

  <script>

    try {{

      const savedTheme = localStorage.getItem('tg-theme');

      document.documentElement.dataset.theme = savedTheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

    }} catch (_) {{}}

  </script>

  <link rel="stylesheet" href="/admin.css?v=20260912">

</head>

<body>

  <header class="hero">

    <div class="hero-inner">

      <div class="brand"><div class="brand-mark" aria-hidden="true">TG</div><div><h1>TG 图库控制台</h1><p>文字广告检测、相似图审核与回收站</p></div></div>

      <nav class="hero-actions" aria-label="页面导航"><a class="nav-link" href="/admin">运行概览</a><a class="nav-link" href="/admin/categories">分类配置</a><a class="nav-link" href="/admin/tag-rules">标签规则</a><a class="nav-link" href="/admin/ai-classify">AI分类</a><a class="nav-link" href="/admin/api">API管理</a><a class="nav-link" href="/admin/stats">图库统计</a><a class="nav-link" href="/admin/export">数据导出</a><a class="nav-link active" href="/admin/junk">图库检测</a><a class="nav-link" href="/gallery">图库画廊</a><a class="nav-link" href="/">返回门户</a><form method="post" action="/admin/logout" class="logout-form"><button type="submit" class="nav-link">退出登录</button></form><button type="button" class="theme-button" id="theme-toggle" aria-label="切换深浅主题"><span class="theme-icon" aria-hidden="true">🌙</span><span class="theme-label">切换主题</span></button></nav>

    </div>

  </header>

  <main class="page-main junk-page">

    {notice}

    <section class="config-section" id="similar-detection">
      <div class="section-head"><div><span class="eyebrow">SIMILARITY</span><h2>相似图检测</h2><p>扫描生成候选，比较原图后再确认。建议优先保留收藏、高分辨率和较大的文件。</p></div></div>
      <p id="similar-detection-status" role="status">{similar_detail}</p>
      <p class="muted">上次扫描：<span id="similar-detection-time">{similar_time}</span></p>
      <div class="detection-actions">
        <button type="button" class="btn primary" data-library-action="scan_similar">开始相似图扫描</button>
        <a class="btn secondary detection-review" href="/admin/similar">审核候选 / 回收站 <span aria-hidden="true">→</span></a>
        <button type="button" class="btn secondary" data-library-action="rebuild_dhash">重建 dHash 索引</button>
      </div>
      <p class="scan-help">确认删除后进入回收站，7 天内可恢复。</p>
      {similarity_history}
    </section>

    {_render_cleanup_section(csrf_token, cleanup)}

    <div class="section-head"><div><span class="eyebrow">OCR</span><h2>文字广告检测</h2><p>对图库图片做 OCR 文字检测，自动识别「手机聊天截屏」与「文字广告」两类垃圾图（文字框 ≥8 个 或 文字面积占比 ≥8%）。检测结果需人工确认后删除，确认后移入回收站，保留 7 天，可在相似图审核与回收站页面恢复。</p></div></div>

    <section class="config-section" id="scan">

      <div class="section-head"><div><span class="eyebrow">SCAN</span><h2>全库扫描</h2><p>上次扫描：{_html.escape(last_scan) or "—"}（完成时间：{_html.escape(last_finish) or "—"}）</p></div></div>

      {prog}

      {f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>扫描异常</b><p>{scan_err}</p></div></div>' if scan_err else ''}

      <p class="scan-help">手动扫描全部有效图片；自动扫描仅处理新图。历史保留决定不变，疑似图片须勾选确认后才删除。</p>
      <p id="junk-scan-error" class="notice error" role="alert" hidden></p>
      <div class="scan-actions">{scan_actions}</div>

    </section>

    <section class="config-section" id="list">

      <form method="post" action="/admin/junk/delete" id="junk-delete-form">

      <div class="section-head" style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><div><span class="eyebrow">LIST</span><h2>疑似垃圾图</h2><p>共 {len(pending)} 张待确认。勾选后批量删除。</p></div>

          <input type="hidden" name="csrf" value="{_html.escape(csrf_token, quote=True)}">
          <button type="button" class="btn secondary" id="junk-select-all" onclick="toggleAllJunk()">全选</button>
          <button type="submit" class="btn danger" id="junk-delete-btn" disabled onclick="return confirm('确认删除勾选的图片？此操作不可恢复。')">删除选中（0）</button>

      </div>

      <div class="junk-grid" id="junk-grid">{pending_block}</div>

      </form>

    </section>

    <section class="config-section" id="log">

      <div class="section-head"><div><span class="eyebrow">LOG</span><h2>删除日志</h2><p>记录每次垃圾图删除动作（时间 / 图片ID / 文件路径）。</p></div></div>

      <div class="table-wrap output-table">

        <table class="data-table"><thead><tr><th>删除记录</th></tr></thead><tbody id="junk-log-body">{log_block}</tbody></table>

      </div>

    </section>

  </main>

  <script>

  (function () {{
    var tb = document.getElementById('theme-toggle');
    function updateThemeButton() {{
      var dark = document.documentElement.dataset.theme === 'dark';
      tb.querySelector('.theme-icon').textContent = dark ? '\u2600' : '🌙';
      tb.querySelector('.theme-label').textContent = dark ? '浅色模式' : '深色模式';
    }}
    tb.addEventListener('click', function () {{
      var next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try {{ localStorage.setItem('tg-theme', next); }} catch (_) {{}}
      updateThemeButton();
    }});
    updateThemeButton();

    // 全选 / 批量删除计数
    var grid = document.getElementById('junk-grid');
    var btn = document.getElementById('junk-delete-btn');
    var selAll = document.getElementById('junk-select-all');
    function updateCount() {{
      var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
      var n = 0;
      for (var i = 0; i < boxes.length; i++) {{ if (boxes[i].checked) n++; }}
      if (btn) {{ btn.textContent = '删除选中（' + n + '）'; btn.disabled = n === 0; }}
      if (selAll) selAll.textContent = (boxes.length > 0 && n === boxes.length) ? '取消全选' : '全选';
    }}
    window.toggleAllJunk = function () {{
      var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
      var allChecked = true;
      for (var i = 0; i < boxes.length; i++) {{ if (!boxes[i].checked) {{ allChecked = false; break; }} }}
      for (var j = 0; j < boxes.length; j++) {{ boxes[j].checked = !allChecked; }}
      updateCount();
    }};
    if (grid) grid.addEventListener('change', updateCount);
    updateCount();

    // ── AJAX 局部刷新：扫描中不再整页刷新，只更新进度 + 列表，勾选不丢失 ──
    var running = {str(running).lower()};
    var progressEl = document.getElementById('junk-progress');
    var logBody = document.getElementById('junk-log-body');
    var scanBtn = document.getElementById('junk-scan-btn');
    var stopBtn = document.getElementById('junk-stop-btn');
    var pollTimer = null;

    function escHtml(s) {{
      var d = document.createElement('div');
      d.textContent = (s == null) ? '' : String(s);
      return d.innerHTML;
    }}

    function buildJunkCard(it) {{
      var d = document.createElement('div');
      d.className = 'junk-card';
      var lab = document.createElement('label');
      lab.className = 'junk-thumb';
      var cb = document.createElement('input');
      cb.type = 'checkbox'; cb.name = 'ids'; cb.value = it.id; cb.className = 'junk-check';
      var img = document.createElement('img');
      img.src = it.thumb; img.loading = 'lazy'; img.alt = it.rel;
      lab.append(cb, img);
      var info = document.createElement('div');
      info.className = 'junk-info';
      var code = document.createElement('code');
      code.textContent = it.rel;
      var meta = document.createElement('div');
      meta.className = 'junk-meta';
      meta.textContent = '文字框 ' + it.boxes + ' · 面积占比 ' + (it.ratio * 100).toFixed(1) + '%';
      var tx = document.createElement('div');
      tx.className = 'junk-text';
      tx.textContent = (it.texts && it.texts.length) ? it.texts.join(' | ') : '—';
      info.append(code, meta, tx);
      d.append(lab, info);
      return d;
    }}

    function setRunning(r) {{
      running = r;
      if (scanBtn) {{ scanBtn.disabled = r; scanBtn.textContent = r ? '扫描中…' : '重新扫描全库'; }}
      if (stopBtn) stopBtn.disabled = !r;
      if (r && !pollTimer) {{ pollTimer = setInterval(poll, 4000); poll(); }}
      else if (!r && pollTimer) {{ clearInterval(pollTimer); pollTimer = null; }}
    }}

    function updateProgress(d) {{
      if (!progressEl) return;
      var pct = d.pct || 0;
      var st = d.error ? '扫描失败' : (d.running ? '扫描中' : (d.cancelled ? '已停止' : (d.finished ? '已完成' : '未开始')));
      var errorBox = document.getElementById('junk-scan-error');
      if (errorBox) {{ errorBox.hidden = !d.error; errorBox.textContent = d.error || ''; }}
      var vals = progressEl.querySelectorAll('.prog-val');
      if (vals[0]) vals[0].textContent = d.scanned + ' / ' + d.total + '（' + pct + '%）';
      var fill = progressEl.querySelector('.prog-fill');
      if (fill) fill.style.width = pct + '%';
      if (vals[1]) vals[1].textContent = st;
      if (vals[2]) vals[2].innerHTML = '<b>' + d.pending_count + '</b> 张待确认 · 已归档 ' + (d.kept_count || 0) + ' 张 · 已删除 ' + d.deleted_count + ' 张 · 待扫新图 ' + (d.unscanned || 0);
      var completeBtn = document.getElementById('junk-complete-btn');
      if (completeBtn) {{
        completeBtn.disabled = !!d.running || d.pending_count === 0;
        completeBtn.textContent = '完成本轮（' + d.pending_count + '）';
      }}
    }}

    function refreshList(d) {{
      if (!grid) return;
      var existing = {{}};
      var cards = grid.querySelectorAll('.junk-card');
      for (var i = 0; i < cards.length; i++) {{
        var ccb = cards[i].querySelector('input.junk-check');
        if (ccb) existing[ccb.value] = true;
      }}
      var added = false;
      var items = d.items || [];
      for (var j = 0; j < items.length; j++) {{
        if (!existing[String(items[j].id)]) {{
          grid.appendChild(buildJunkCard(items[j]));
          existing[String(items[j].id)] = true;
          added = true;
        }}
      }}
      if (items.length === 0) {{
        grid.innerHTML = '<p class="empty-note">还没有疑似垃圾图。点击「重新扫描全库」对全库图片做 OCR 文字检测，识别聊天截屏 / 文字广告。</p>';
      }}
      if (logBody) {{
        var rows = (d.log || []).map(function (l) {{ return '<tr><td>' + escHtml(l) + '</td></tr>'; }}).join('');
        logBody.innerHTML = rows || '<tr><td class="empty-note">还没有删除记录</td></tr>';
      }}
      if (added || items.length === 0) updateCount();
    }}

    function poll() {{
      fetch('/admin/junk/list', {{ headers: {{ 'Accept': 'application/json' }} }})
        .then(function (r) {{ return r.json(); }})
        .then(function (d) {{
          if (!d || d.error) return;
          setRunning(!!d.running);
          updateProgress(d);
          refreshList(d);
        }})
        .catch(function () {{}});
    }}

    function getCsrf() {{
      return fetch('/admin/csrf', {{ headers: {{ 'Accept': 'application/json' }} }})
        .then(function (r) {{ return r.json(); }})
        .then(function (d) {{ return (d && d.csrf) ? d.csrf : null; }})
        .catch(function () {{ return null; }});
    }}

    function bindSubmit(id, action) {{
      var f = document.getElementById(id);
      if (!f) return;
      f.addEventListener('submit', function (e) {{
        e.preventDefault();
        getCsrf().then(function (tok) {{
          var sp = new URLSearchParams(new FormData(f));
          if (tok) sp.set('csrf', tok);
          fetch(action, {{ method: 'POST', body: sp, headers: {{ 'X-Requested-With': 'fetch', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' }} }})
            .then(function (r) {{ return r.json().catch(function () {{ return {{ ok: false, error: '响应异常' }}; }}); }})
            .then(function (d) {{ if (d && d.ok) {{ poll(); }} else {{ alert((d && d.error) || '操作失败'); }} }})
            .catch(function () {{ alert('网络错误'); }});
        }});
      }});
    }}
    bindSubmit('junk-scan-form', '/admin/junk/scan');
    bindSubmit('junk-stop-form', '/admin/junk/stop');
    bindSubmit('junk-complete-form', '/admin/junk/complete');

    var delForm = document.getElementById('junk-delete-form');
    if (delForm) {{
      delForm.addEventListener('submit', function (e) {{
        e.preventDefault();
        var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
        var ids = [];
        for (var i = 0; i < boxes.length; i++) {{ if (boxes[i].checked) ids.push(boxes[i].value); }}
        if (!ids.length) {{ alert('未选择任何图片'); return; }}
        var sp = new URLSearchParams();
        getCsrf().then(function (tok) {{
          sp.set('csrf', tok || '');
          sp.set('ids', ids.join(','));
          fetch('/admin/junk/delete', {{ method: 'POST', body: sp, headers: {{ 'X-Requested-With': 'fetch', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' }} }})
            .then(function (r) {{ return r.json().catch(function () {{ return {{ ok: false, error: '响应异常' }}; }}); }})
            .then(function (d) {{
              if (d && d.ok) {{
                var rem = {{}};
                (d.deleted || []).forEach(function (id) {{ rem[String(id)] = true; }});
                var cards = grid ? Array.prototype.slice.call(grid.querySelectorAll('.junk-card')) : [];
                cards.forEach(function (c) {{
                  var ccb = c.querySelector('input.junk-check');
                  if (ccb && rem[ccb.value]) c.remove();
                }});
                updateCount();
                poll();
              }} else {{
                alert((d && d.error) || '删除失败');
              }}
            }})
            .catch(function () {{ alert('网络错误'); }});
        }});
      }});
    }}

    if (running) {{ setRunning(true); }} else {{ poll(); }}
  }})();
  </script>

{detection_script}
</body></html>"""


class AdminServer:

    def __init__(

        self,

        cfg,

        config_path,

        data_dir,

        loop,

        reload_callback,

        status_callback=None,

        action_callback=None,

        health_callback=None,

        db_callback=None,

        request_cancel_callback=None,

        client_callback=None,

    ):

        self.cfg = cfg or {}

        self.data_dir = Path(data_dir)

        self.config_path = Path(config_path)

        self.backup_dir = Path(data_dir) / "config-backups"

        self.loop = loop

        self.reload_callback = reload_callback

        self.status_callback = status_callback

        self.action_callback = action_callback

        self.health_callback = health_callback

        self.db_callback = db_callback

        self.request_cancel_callback = request_cancel_callback

        self.client_callback = client_callback

        self.username = os.getenv("TG_ADMIN_USER", "admin")

        self.password = os.getenv("TG_ADMIN_PASSWORD", "")

        self.csrf_token = secrets.token_urlsafe(32)

        self.save_lock = threading.Lock()

        self.auth_lock = threading.Lock()

        self.auth_failures = {}

        self.httpd = None

        self.thread = None

    def _authorized(self, header):

        if not header or not header.startswith("Basic "):

            return False

        try:

            decoded = base64.b64decode(header[6:], validate=True).decode("utf-8")

            username, separator, password = decoded.partition(":")

        except (binascii.Error, ValueError, UnicodeDecodeError):

            return False

        return bool(separator) and hmac.compare_digest(

            username, self.username

        ) and hmac.compare_digest(password, self.password)

    def _auth_blocked(self, address):

        cutoff = time.monotonic() - 300

        with self.auth_lock:

            failures = [

                value

                for value in self.auth_failures.get(address, [])

                if value >= cutoff

            ]

            self.auth_failures[address] = failures

            return len(failures) >= 5

    def _record_auth_failure(self, address):

        with self.auth_lock:

            self.auth_failures.setdefault(address, []).append(time.monotonic())

    def _clear_auth_failures(self, address):

        with self.auth_lock:

            self.auth_failures.pop(address, None)

    def _load_channels(self):

        import yaml

        with self.config_path.open("r", encoding="utf-8") as file:

            config = yaml.safe_load(file) or {}

        return config.get("channels", []) or []

    def _backup_names(self):

        return [

            path.name

            for path in sorted(

                self.backup_dir.glob("config-*.yaml"),

                reverse=True,

            )[:10]

            if path.is_file()

        ]

    def _backup_current_config(self):

        self.backup_dir.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")

        backup_path = self.backup_dir / f"config-{stamp}.yaml"

        shutil.copy2(self.config_path, backup_path)

        try:

            backup_path.chmod(0o600)

        except OSError:

            pass

        for old_backup in sorted(

            self.backup_dir.glob("config-*.yaml"),

            reverse=True,

        )[10:]:

            old_backup.unlink(missing_ok=True)

        return backup_path

    def _write_config(self, serialized):

        with self.config_path.open("w", encoding="utf-8", newline="\n") as file:

            file.write(serialized)

            file.flush()

            os.fsync(file.fileno())

    def _notify_config_changed(self):
        """Refresh non-channel runtime consumers after a successful save."""
        self._run_async(self.reload_callback, None)

    def _save_channels(self, channels):

        import yaml

        with self.save_lock:

            with self.config_path.open("r", encoding="utf-8") as file:

                config = yaml.safe_load(file) or {}

            config["channels"] = channels

            serialized = yaml.safe_dump(

                config,

                allow_unicode=True,

                sort_keys=False,

            )

            yaml.safe_load(serialized)

            self._backup_current_config()

            self._write_config(serialized)

        self._run_async(self.reload_callback, channels)

    def _save_public_api_key(self, api_key):
        import yaml
        api_key = str(api_key or "").strip()
        if not api_key:
            raise ValueError("API 秘钥不能为空")
        if not re.fullmatch(r"[A-Za-z0-9_\-]{4,64}", api_key):
            raise ValueError("API 秘钥仅支持字母/数字/下划线/短横线，长度 4-64 位")
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            public_api = dict(config.get("public_api", {}) or {})
            public_api["enabled"] = True
            public_api["api_key"] = api_key
            config["public_api"] = public_api
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return True

    def _restore_backup(self, name):

        import yaml

        if not re.fullmatch(

            r"config-\d{8}-\d{6}-\d{6}\.yaml",

            str(name),

        ):

            raise ValueError("备份文件名无效。")

        self.backup_dir.mkdir(parents=True, exist_ok=True)

        backup_path = (self.backup_dir / str(name)).resolve()

        if (

            backup_path.parent != self.backup_dir.resolve()

            or not backup_path.is_file()

        ):

            raise ValueError("备份文件不存在。")

        with backup_path.open("r", encoding="utf-8") as file:

            config = yaml.safe_load(file) or {}

        if not isinstance(config, dict) or not isinstance(

            config.get("channels", []),

            list,

        ):

            raise ValueError("备份配置内容无效。")

        serialized = yaml.safe_dump(

            config,

            allow_unicode=True,

            sort_keys=False,

        )

        yaml.safe_load(serialized)

        with self.save_lock:

            self._backup_current_config()

            self._write_config(serialized)

        self._run_async(

            self.reload_callback,

            config.get("channels", []) or [],

        )

    def _load_tag_rules(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        return config.get("tag_rules", []) or []

    def _load_cleanup(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        return config.get("cleanup", {}) or {}

    def _save_cleanup(self, values):
        import yaml
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            def _v(key, default=""):
                val = values.get(key)
                if isinstance(val, list):
                    val = val[0] if val else default
                return val or default
            config["cleanup"] = {
                "enabled": bool((values.get("enabled") or [""])[0]),
                "interval_hours": max(1, int(_v("interval_hours", 24))),
                "keep_days": max(1, int(_v("keep_days", 90))),
                "min_size_mb": max(0.0, float(_v("min_size_mb", 0))),
                "max_width": max(0, int(_v("max_width", 0))),
            }
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return config["cleanup"]

    def _save_tag_rules(self, rules):
        import yaml
        normalized = []
        for r in rules or []:
            if not isinstance(r, dict):
                continue
            entry = {
                "name": str(r.get("name") or "").strip(),
                "category": str(r.get("category") or "").strip(),
                "channel": str(r.get("channel") or "").strip(),
                "min_width": int(r.get("min_width") or 0),
                "max_width": int(r.get("max_width") or 0),
                "min_height": int(r.get("min_height") or 0),
                "max_height": int(r.get("max_height") or 0),
                "min_size_mb": float(r.get("min_size_mb") or 0),
                "max_size_mb": float(r.get("max_size_mb") or 0),
                "date_from": str(r.get("date_from") or "").strip(),
                "date_to": str(r.get("date_to") or "").strip(),
                "tags": str(r.get("tags") or "").strip(),
                "enabled": bool(r.get("enabled")),
            }
            if entry["tags"]:
                normalized.append(entry)
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            config["tag_rules"] = normalized
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return len(normalized)

    def _load_ai_classify(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        cfg = config.get("ai_classify", {}) or {}
        cfg.setdefault("enabled", True)
        cfg.setdefault("keywords", [])
        cfg.setdefault("model", {})
        cfg.setdefault("labels", [])
        return cfg

    def _save_ai_classify(self, values):
        import yaml

        def _v(key, default=""):
            val = values.get(key)
            if isinstance(val, list):
                val = val[0] if val else default
            return val or default

        # 读取旧配置：字段缺失时保留旧值，防止空提交覆盖标签/关键词
        try:
            with self.config_path.open("r", encoding="utf-8") as file:
                old_ai = (yaml.safe_load(file) or {}).get("ai_classify", {}) or {}
        except Exception:
            old_ai = {}

        # 解析关键词规则：每行 "关键词:标签" 或 "关键词=标签"
        keywords = []
        for line in str(_v("keywords")).replace("\r\n", "\n").split("\n"):
            line = line.strip()
            if not line:
                continue
            sep = ":" if ":" in line else ("=" if "=" in line else None)
            if not sep:
                continue
            kw, tag = line.split(sep, 1)
            kw = kw.strip()
            tag = tag.strip()
            if kw and tag:
                keywords.append({"keyword": kw, "tag": tag})
        # 本地 CLIP 模型：enabled / threshold / 标签 / 严格阈值由页面配置；路径保留既有预设
        try:
            with self.config_path.open("r", encoding="utf-8") as file:
                cur_model = (yaml.safe_load(file) or {}).get("ai_classify", {}).get("model", {}) or {}
        except Exception:
            cur_model = {}
        try:
            model_max_tags = max(1, min(8, int(_v("model_max_tags") or 3)))
        except Exception:
            model_max_tags = 3

        # 严格阈值：保留仍存在的旧值，被表单行覆盖；新增行带阈值则写入
        strict = dict(cur_model.get("strict_thresholds") or {})
        if not isinstance(strict, dict):
            strict = {}
        lns = values.get("label_name") or []
        lps = values.get("label_prompt") or []
        lts = values.get("label_threshold") or []
        if isinstance(lns, str):
            lns = [lns]
        if isinstance(lps, str):
            lps = [lps]
        if isinstance(lts, str):
            lts = [lts]
        labels = []
        for i, raw in enumerate(lns):
            n = str(raw or "").strip()
            if not n:
                continue
            p = str(lps[i] if i < len(lps) else "").strip()
            labels.append({"name": n, "prompt": p or n})
            try:
                if i < len(lts) and str(lts[i] or "").strip():
                    strict[n] = float(lts[i])
            except Exception:
                pass
        new_name = str(_v("new_label_name")).strip()
        if new_name:
            new_p = str(_v("new_label_prompt")).strip()
            labels.append({"name": new_name, "prompt": new_p or new_name})
            try:
                if str(_v("new_label_threshold") or "").strip():
                    strict[new_name] = float(_v("new_label_threshold"))
            except Exception:
                pass

        model = {
            "enabled": bool((values.get("model_enabled") or [""])[0]),
            "model_path": str(cur_model.get("model_path") or "/data/model/cn_clip_visual.onnx"),
            "labels_emb": str(cur_model.get("labels_emb") or "/data/model/labels_emb.npy"),
            "text_encoder": str(cur_model.get("text_encoder") or "/data/model/clip_text.onnx"),
            "tokenizer": str(cur_model.get("tokenizer") or "/data/model/clip_tok.json"),
            "text_context_length": int(cur_model.get("text_context_length") or 52),
            "max_tags_per_image": model_max_tags,
            "uncertain_margin": float(cur_model.get("uncertain_margin") or 0.04),
            "exclusive_groups": cur_model.get("exclusive_groups") or [["黑丝", "白丝"]],
            "strict_thresholds": strict,
        }
        # 防覆盖：表单未提交标签/关键词字段时保留旧值（删除标签请用标签删除按钮）
        if "keywords" not in values:
            keywords = list(old_ai.get("keywords") or [])
        if "label_name" not in values:
            labels = list(old_ai.get("labels") or [])
        new_cfg = {
            "enabled": bool((values.get("enabled") or [""])[0]),
            "keywords": keywords,
            "model": model,
            "labels": labels,
        }
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            config["ai_classify"] = new_cfg
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return new_cfg

    def _apply_ai_thresholds(self, thresholds):
        """备份配置后应用验证集筛选出的可靠逐标签阈值。"""
        import yaml
        normalized = {}
        for label, value in dict(thresholds or {}).items():
            label = str(label or "").strip()
            try:
                threshold = max(0.0, min(1.0, float(value)))
            except (TypeError, ValueError):
                continue
            if label:
                normalized[label] = round(threshold, 4)
        if not normalized:
            raise ValueError("当前没有达到可靠性要求的阈值建议。")
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            ai = config.get("ai_classify", {}) or {}
            known = {
                str(x.get("name") or "") for x in (ai.get("labels") or []) if isinstance(x, dict)
            }
            normalized = {key: value for key, value in normalized.items() if key in known}
            if not normalized:
                raise ValueError("建议中的标签已不在当前配置中。")
            model = ai.get("model", {}) or {}
            strict = dict(model.get("strict_thresholds") or {})
            strict.update(normalized)
            model["strict_thresholds"] = strict
            ai["model"] = model
            config["ai_classify"] = ai
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return normalized

    def _delete_ai_label(self, label):
        """从 AI 分类标签列表删除一个标签（同时清理其严格阈值）。"""
        import yaml
        label = str(label or "").strip()
        if not label:
            raise ValueError("标签名为空。")
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            ai = config.get("ai_classify", {}) or {}
            labels = ai.get("labels") or []
            if not isinstance(labels, list) or not any(
                isinstance(it, dict) and str(it.get("name") or "") == label for it in labels
            ):
                raise ValueError(f"标签「{label}」不存在。")
            ai["labels"] = [it for it in labels if not (isinstance(it, dict) and str(it.get("name") or "") == label)]
            model = ai.get("model") or {}
            if isinstance(model, dict):
                strict = model.get("strict_thresholds") or {}
                if isinstance(strict, dict) and label in strict:
                    strict.pop(label, None)
                    model["strict_thresholds"] = strict
                ai["model"] = model
            config["ai_classify"] = ai
            serialized = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        self._notify_config_changed()
        return label

    def _run_async(self, callback, *args):

        if callback is None or self.loop is None:

            return None

        future = asyncio.run_coroutine_threadsafe(

            callback(*args),

            self.loop,

        )

        return future.result(timeout=60)

    def _status(self):

        try:

            return self._run_async(self.status_callback) or {}

        except Exception as error:

            log.exception("读取运行状态失败")

            return {

                "healthy": False,

                "status_error": str(error),

            }

    def _db(self):
        """获取数据库句柄（用于导出等只读操作）。"""
        if not self.db_callback:
            return None
        try:
            return self.db_callback()
        except Exception:
            log.exception("读取数据库句柄失败")
            return None

    def _health(self):

        try:

            callback = self.health_callback or self.status_callback

            return self._run_async(callback) or {}

        except Exception as error:

            log.exception("读取健康状态失败")

            return {

                "healthy": False,

                "status_error": str(error),

            }

    def _request_cancel(self, label):
        # request_cancel 是同步函数（非协程），不能走 _run_async（仅接受 async 回调）。
        if self.request_cancel_callback is None:
            return False
        try:
            return bool(self.request_cancel_callback(label))
        except Exception:
            log.exception("取消后台任务失败：%s", label)
            return False


    def _action(self, action, label=""):

        allowed = {

            "test_notify",

            "daily_report",

            "resolve_channels",

            "retry_errors",

            "run_maintenance",



            "rebuild_orphan_index",

            "generate_thumbs",

            "repair_thumbs",

            "apply_tag_rules",

            "run_cleanup",

            "rebuild_dhash",

            "scan_similar",

            "ai_classify",

            "rebuild_embeddings",

            "reset_ai_classify",

            "ai_classify_stop",

            "ai_validation_evaluate",

            "ai_validation_generate",
            "ai_validation_reset",

            "junk_scan",

            "junk_stop",

            "junk_complete",

        }

        if action not in allowed:

            raise ValueError("不支持的操作。")

        return self._run_async(self.action_callback, action, label)

    def _handler_class(self):

        owner = self

        class Handler(BaseHTTPRequestHandler):

            server_version = "TGAdmin/1.0"

            def log_message(self, fmt, *args):

                log.info("管理页 %s - %s", self.address_string(), fmt % args)

            def _security_headers(self):

                self.send_header("Cache-Control", "no-store")

                self.send_header("X-Content-Type-Options", "nosniff")

                self.send_header("X-Frame-Options", "DENY")

                self.send_header(

                    "Content-Security-Policy",

                    "default-src 'self'; style-src 'self' 'unsafe-inline'; "

                    "script-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",

                )

            def _send_html(self, status, page):

                body = page.encode("utf-8")

                try:

                    self.send_response(status)

                    self._security_headers()

                    self.send_header("Content-Type", "text/html; charset=utf-8")

                    self.send_header("Content-Length", str(len(body)))

                    self.end_headers()

                    self.wfile.write(body)

                except (BrokenPipeError, ConnectionResetError):

                    self.close_connection = True

            def _send_json(self, status, value):

                body = json.dumps(

                    value,

                    ensure_ascii=False,

                    separators=(",", ":"),

                ).encode("utf-8")

                try:

                    self.send_response(status)

                    self._security_headers()

                    self.send_header("Content-Type", "application/json; charset=utf-8")

                    self.send_header("Content-Length", str(len(body)))

                    self.end_headers()

                    self.wfile.write(body)

                except (BrokenPipeError, ConnectionResetError):

                    self.close_connection = True

            def _require_auth(self):

                address = self.client_address[0]

                if owner._auth_blocked(address):

                    self.send_response(429)

                    self._security_headers()

                    self.send_header("Retry-After", "300")

                    self.send_header("Content-Length", "0")

                    self.end_headers()

                    return False

                if owner._authorized(self.headers.get("Authorization")):

                    owner._clear_auth_failures(address)

                    return True

                owner._record_auth_failure(address)

                self.send_response(401)

                self._security_headers()

                self.send_header("WWW-Authenticate", 'Basic realm="TG Admin", charset="UTF-8"')

                self.send_header("Content-Length", "0")

                self.end_headers()

                return False

            def do_GET(self):

                path = urlsplit(self.path).path

                if path == "/healthz":

                    status = owner._health()

                    healthy = bool(status.get("healthy"))

                    self._send_json(

                        200 if healthy else 503,

                        {

                            "status": "ok" if healthy else "error",

                            "telegram": bool(status.get("telegram_connected")),

                            "database": bool(status.get("database_ok")),

                            "library": bool(status.get("library_writable")),

                        },

                    )

                    return

                if not self._require_auth():

                    return

                if path == "/api/status":

                    self._send_json(200, owner._status())

                    return

                if path != "/":

                    self.send_error(404)

                    return

                try:

                    channels = owner._load_channels()

                    query = parse_qs(urlsplit(self.path).query)

                    message = "配置已保存并应用。" if query.get("saved") == ["1"] else ""

                    if query.get("restored") == ["1"]:

                        message = "配置备份已恢复并应用。"

                    action_messages = {

                        "test_notify": "测试通知已发送。",

                        "daily_report": "日报已发送。",

                        "resolve_channels": "已开始重新解析频道。",

                        "retry_errors": "已开始重试最近失败任务。",

                        "run_maintenance": "已开始执行数据库维护。",

                    }

                    action = query.get("action", [""])[0]

                    if action in action_messages:

                        message = action_messages[action]

                    self._send_html(

                        200,

                        render_page(

                            channels,

                            owner.csrf_token,

                            message=message,

                            status=owner._status(),

                            backups=owner._backup_names(),

                        ),

                    )

                except Exception as error:

                    log.exception("读取管理页配置失败")

                    self._send_html(

                        500,

                        render_page(

                            [],

                            owner.csrf_token,

                            error=str(error),

                            status=owner._status(),

                            backups=owner._backup_names(),

                        ),

                    )

            def do_POST(self):

                if not self._require_auth():

                    return

                path = urlsplit(self.path).path

                if path not in ("/save", "/action", "/restore"):

                    self.send_error(404)

                    return

                try:

                    length = int(self.headers.get("Content-Length", "0"))

                    if not 0 < length <= MAX_BODY_BYTES:

                        raise ValueError("请求内容为空或过大。")

                    body = self.rfile.read(length).decode("utf-8")

                    form = parse_qs(body, keep_blank_values=True)

                    token = form.get("csrf", [""])[0]

                    if not hmac.compare_digest(token, owner.csrf_token):

                        raise ValueError("页面已过期，请刷新后重试。")

                    if path == "/action":

                        action = form.get("action", [""])[0]

                        owner._action(action)

                        location = f"/?action={action}"

                    elif path == "/restore":

                        backup = form.get("backup", [""])[0]

                        owner._restore_backup(backup)

                        location = "/?restored=1"

                    else:

                        channels = parse_channel_form(form)

                        owner._save_channels(channels)

                        location = "/?saved=1"

                    self.send_response(303)

                    self._security_headers()

                    self.send_header("Location", location)

                    self.send_header("Content-Length", "0")

                    self.end_headers()

                except Exception as error:

                    log.exception("管理页操作失败")

                    try:

                        channels = owner._load_channels()

                    except Exception:

                        channels = []

                    self._send_html(

                        400,

                        render_page(

                            channels,

                            owner.csrf_token,

                            error=str(error),

                            status=owner._status(),

                            backups=owner._backup_names(),

                        ),

                    )

        return Handler

    def start(self):

        host = str(self.cfg.get("host", "0.0.0.0"))

        port = int(self.cfg.get("port", 8080))

        self.httpd = ThreadingHTTPServer((host, port), self._handler_class())

        self.thread = threading.Thread(

            target=self.httpd.serve_forever,

            name="tg-admin",

            daemon=True,

        )

        self.thread.start()

        log.info("分类配置页面已启动：http://%s:%s", host, port)

        return self

    def stop(self):

        if self.httpd is not None:

            self.httpd.shutdown()

            self.httpd.server_close()

        if self.thread is not None:

            self.thread.join(timeout=2)

def start_admin_server(

    cfg,

    config_path,

    data_dir,

    loop,

    reload_callback,

    status_callback=None,

    action_callback=None,

    health_callback=None,

):

    cfg = cfg or {}

    if not cfg.get("enabled", False):

        log.info("分类配置页面未启用")

        return None

    password = os.getenv("TG_ADMIN_PASSWORD", "")

    if len(password) < 12:

        log.warning("分类配置页面未启动：TG_ADMIN_PASSWORD 必须至少 12 位。")

        return None

    try:

        return AdminServer(

            cfg,

            config_path,

            data_dir,

            loop,

            reload_callback,

            status_callback,

            action_callback,

            health_callback,

        ).start()

    except OSError:

        log.exception("分类配置页面启动失败")

        return None
