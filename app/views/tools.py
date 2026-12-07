# -*- coding: utf-8 -*-
"""管理台视图层 · 工具页（统计/API/导出/图库检测）（Phase 3 自 admin.py 拆出）。"""

from ..common import config_path
from .shell import (
    check_field,
    esc,
    field,
    field_error_attrs,
    page_script,
    render_notice,
    render_shell,
    section_head,
)



def _read_public_api_key():
    """读取公开随机图 API 密钥（管理页展示用）。
    读取失败时按"未启用"展示，与 webapi 的 fail-closed 校验口径一致，
    避免把从未生效的默认密钥当作可用凭据渲染出来。"""
    try:
        import yaml
        with open(config_path(), encoding="utf-8") as _f:
            cfg = yaml.safe_load(_f) or {}
        pub = cfg.get("public_api", {}) or {}
        return str(pub.get("api_key") or ""), bool(pub.get("enabled", False))
    except Exception:
        return "", False


def _render_api_panel(csrf_token, pub_key, pub_enabled, error=""):
    """渲染公开随机图 API 配置面板（供独立页面与主页复用）。"""
    badge = "on" if pub_enabled else "off"
    status = "已启用" if pub_enabled else "未启用"
    key_attrs = field_error_attrs("api-key", error)
    # 密钥来自配置文件，可能含 `"`：输入框与四个 data-copy 属性共用同一份转义值（M34）
    pub_key_attr = esc(str(pub_key), quote=True)
    head = section_head(
        "API MANAGEMENT",
        "API 管理",
        title_id="public-api-title",
        actions=f'<span class="api-badge {badge}"><i></i>{status}</span>',
    )
    return f"""<section class="config-section" id="public-api" aria-labelledby="public-api-title">

    {head}

    <div class="api-panel">

      <div class="api-card api-setup">

        <div class="api-card-head"><b>接口密钥</b></div>

        <form method="post" action="/admin/api-key" class="api-key-form">

          <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">

          <div class="api-key-row">

            <label class="sr-only" for="api-key-input">接口密钥</label>
            <input id="api-key-input" type="text" name="api_key" value="{pub_key_attr}" maxlength="64" required pattern="[A-Za-z0-9_\\-]{{4,64}}" autocomplete="off" spellcheck="false"{key_attrs}>

            <button type="submit" class="primary">保存密钥</button>

          </div>

          <small class="api-hint">4-64 位字母 / 数字 / 下划线 / 短横线</small>

          <small class="ui-help ui-field-error" role="alert" id="err-api-key">{esc(error)}</small>

        </form>

      </div>

      <div class="api-card api-examples">

        <div class="api-card-head"><b>用法示例</b><span class="api-examples-hint">点击复制</span></div>

        <div class="code-line"><span class="code-tag">随机图</span><code>/api/random?api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?api_key={pub_key_attr}">复制</button></div>

        <div class="code-line"><span class="code-tag">指定分类</span><code>/api/random?type=coser&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?type=coser&amp;api_key={pub_key_attr}">复制</button></div>

        <div class="code-line"><span class="code-tag">批量 N 张</span><code>/api/random?count=10&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?count=10&amp;api_key={pub_key_attr}">复制</button></div>

        <div class="code-line"><span class="code-tag">返回 JSON</span><code>/api/random?format=json&amp;api_key=KEY</code><button type="button" class="copy-btn" data-copy="/api/random?format=json&amp;api_key={pub_key_attr}">复制</button></div>

      </div>

    </div>

  </section>"""


def render_stats_page(
    csrf_token,
    status=None,
):
    """渲染「图库统计」独立页面：分类占比 / 入库趋势 / 频道排行（原生 SVG）。"""
    body = """
  <div class="stats-head ui-form">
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
    <section class="ui-card stats-card">
      <h2 class="stats-title">分类占比</h2>
      <div id="chart-categories" class="chart-box"><p class="chart-empty">加载中…</p></div>
    </section>
    <section class="ui-card stats-card">
      <h2 class="stats-title">每日入库趋势</h2>
      <div id="chart-trend" class="chart-box"><p class="chart-empty">加载中…</p></div>
    </section>
    <section class="ui-card stats-card">
      <h2 class="stats-title">AI 标签占比（Top 20）</h2>
      <div id="chart-tags" class="chart-box"><p class="chart-empty">加载中…</p></div>
    </section>
    <section class="ui-card stats-card wide">
      <h2 class="stats-title">频道热度排行（Top 20）</h2>
      <div id="chart-channels" class="chart-box"><p class="chart-empty">加载中…</p></div>
    </section>
  </div>"""
    return render_shell(
        title="图库统计 · TG 图库控制台",
        active="/admin/stats",
        body=body,
        csrf_token=csrf_token,
        main_class="stats-main",
        extra_scripts=page_script("admin-stats.js"),
    )


def render_api_page(
    csrf_token,
    message="",
    error="",
):
    """渲染「公开随机图 API」独立配置页面。"""
    _pub_key, _pub_enabled = _read_public_api_key()
    notice = render_notice(message, error)
    panel = _render_api_panel(csrf_token, _pub_key, _pub_enabled, error)
    # M36：浏览器自己拦下的提交（required / pattern）也要落到同一个字段说明上，
    # 否则读屏用户只听到一个原生气泡，页面结构里什么都没有。
    body = f"""
  {notice}
  {panel}"""
    # 主题切换在全局 ui-theme.js 中；复制按钮逻辑在 admin.js 中
    return render_shell(
        title="API 管理 · TG 图库控制台",
        active="/admin/api",
        body=body,
        csrf_token=csrf_token,
    )


def render_export_page(
    csrf_token,
    categories,
    total,
    message="",
    error="",
):
    """渲染「数据导出」独立页面：分类清单 + CSV/JSON 下载。"""
    notice = render_notice(message, error)
    rows = []
    total_bytes = 0
    for c in categories or []:
        cat = esc(str(c["category"] or "(未分类)"))
        cnt = int(c["count"] or 0)
        b = int(c["bytes"] or 0)
        total_bytes += b
        rows.append(
            f'<tr><td>{cat}</td><td>{cnt:,}</td><td>{b / 1048576:.1f} MB</td></tr>'
        )
    if not rows:
        rows.append('<tr><td colspan="3">图库为空。</td></tr>')
    rows_block = "".join(rows)
    body = f"""
  {notice}
  <section class="config-section">
    {section_head("EXPORT", "元数据导出", desc="导出全库图片元数据。")}
    <div class="export-actions">
      <a class="export-card csv" href="/admin/export/csv">
        <span class="export-icon" aria-hidden="true">&#11015;</span>
        <span class="export-main"><b>下载 CSV</b><small>Excel / 表格软件可直接打开</small></span>
      </a>
      <a class="export-card json" href="/admin/export/json">
        <span class="export-icon" aria-hidden="true">&#11015;</span>
        <span class="export-main"><b>下载 JSON</b><small>保留全字段的结构化数据</small></span>
      </a>
    </div>
    {section_head("CATEGORIES", "分类清单", desc=f"共 {len(categories or [])} 个分类，图片 {total:,} 张，占用 {total_bytes / 1048576:.1f} MB。", extra_class="mt-2")}
    <div class="scroll-x">
      <table class="export-table">
        <thead><tr><th>分类</th><th>图片数</th><th>占用</th></tr></thead>
        <tbody>{rows_block}</tbody>
      </table>
    </div>
  </section>"""
    return render_shell(
        title="数据导出 · TG 图库控制台",
        active="/admin/export",
        body=body,
        csrf_token=csrf_token,
        main_class="page-main",
    )


def _render_cleanup_section(csrf_token, cleanup=None):
    token = esc(csrf_token, quote=True)
    cleanup = cleanup or {}
    c_enabled = "checked" if bool(cleanup.get("enabled", False)) else ""
    c_interval = int(cleanup.get("interval_hours", 24))
    c_keep = int(cleanup.get("keep_days", 90))
    c_min_mb = float(cleanup.get("min_size_mb", 0) or 0)
    c_max_w = int(cleanup.get("max_width", 0) or 0)
    return f"""
    <section class="config-section" id="disk-cleanup">
      {section_head("CLEANUP", "磁盘自动清理", desc="按保留天数及图片条件清理旧图，直接释放磁盘空间。")}
          <form method="post" action="/admin/cleanup" class="cleanup-settings">
            <input type="hidden" name="csrf" value="{token}">
            {check_field("启用自动清理", f'<input type="checkbox" name="enabled" value="1" {c_enabled}>')}
            {field("清理周期（小时）", f'<input type="number" min="1" name="interval_hours" value="{c_interval}">')}
            {field("保留天数（超过即删）", f'<input type="number" min="1" name="keep_days" value="{c_keep}">')}
            {field("仅删小于（MB，0=不限）", f'<input type="number" min="0" step="0.1" name="min_size_mb" value="{c_min_mb}">')}
            {field("仅删宽度≤（px，0=不限）", f'<input type="number" min="0" name="max_width" value="{c_max_w}">')}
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
    pending_items=None,
    message="",
    error="",
    status=None,
    cleanup=None,
    junk_log_total=None,
):
    """渲染「图库检测」独立页面：OCR 识别聊天截屏 / 文字广告，确认后删除。"""
    from urllib.parse import quote as _quote
    # 缩略图点击查看大图（删除决定前先确认内容；勾选仍用左上角复选框）
    similar = (status or {}).get('similar_scan') or {}
    similar_detail = esc(str(similar.get('detail') or '尚未扫描'))
    similar_time = esc(str(similar.get('time') or '—'))
    notice = render_notice(message, error)
    from ..junk_detect import progress_state, REASON_LABELS, LOG_LIMIT
    scan_state = progress_state(scan_state or {}, scan_data or {})
    running = bool(scan_state.get("running"))
    scanned = int(scan_state.get("scanned") or 0)
    total = int(scan_state.get("total") or 0)
    started = esc(str(scan_state.get("started") or ""))
    finished = esc(str(scan_state.get("finished") or ""))
    scan_err = esc(str(scan_state.get("error") or ""))
    cancelled = bool(scan_state.get("cancelled"))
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
    # 数据源统一：pending_items 由 admin_web 提供（主库 junk_review 权威，
    # 历史 JSON 兜底），与 /admin/junk/list 轮询接口保持一致；缺省时退回扫描 JSON
    card_items = pending_items if pending_items is not None else [
        {"id": int(it.get("id") or 0), "rel": str(it.get("file_path") or ""),
         "boxes": int(it.get("boxes") or 0), "ratio": float(it.get("ratio") or 0),
         "texts": [str(t) for t in (it.get("texts") or [])[:8]],
         "reason": str(it.get("reason") or ""), "thumb": _thumb(it)}
        for it in pending
    ]
    for it in card_items:
        rid = int(it.get("id") or 0)
        rel = esc(str(it.get("rel") or ""), quote=True)
        boxes = int(it.get("boxes") or 0)
        ratio = float(it.get("ratio") or 0)
        texts = it.get("texts") or []
        text_pv = esc(" | ".join(str(t) for t in texts[:8]))
        reason_label = REASON_LABELS.get(str(it.get("reason") or ""), "")
        reason_html = (
            f' · <b>{esc(reason_label)}</b>' if reason_label else ''
        )
        url = esc(str(it.get("thumb") or _quote(str(it.get("rel") or ""), safe="/")), quote=True)
        pending_html.append(
            f'<div class="junk-card">'
            f'<label class="junk-thumb"><input type="checkbox" name="ids" value="{rid}" class="junk-check"><img src="{url}" loading="lazy" alt="{rel}"></label>'
            f'<div class="junk-info"><code>{rel}</code>'
            f'<div class="junk-meta">文字框 <b>{boxes}</b> · 面积占比 <b>{ratio:.1%}</b>{reason_html}</div>'
            f'<div class="junk-text">{text_pv or "—"}</div>'
            f'</div></div>'
        )
    pending_block = "".join(pending_html) if pending_html else '<p class="empty-note">还没有疑似垃圾图。</p>'
    log_lines = list(junk_log or [])[:LOG_LIMIT]
    log_total = int(junk_log_total) if junk_log_total is not None else len(log_lines)
    log_block = "".join(
        f"<tr><td>{esc(str(ln))}</td></tr>" for ln in log_lines
    ) or '<tr><td class="empty-note">还没有删除记录</td></tr>'
    # L7：截断要在页面上说明，否则轮询后行数变化会被读成「日志变多/变少了」
    log_note = f"仅显示最近 {LOG_LIMIT} 条（共 {log_total} 条）" if log_total > len(log_lines) else ""
    status_line = "扫描失败" if scan_err else ("扫描中" if running else ("已停止" if cancelled else ("已完成" if finished else "未开始")))
    # 上次扫描时间：进程内为空时用扫描结果文件兜底（容器重建后仍可显示历史记录）
    last_scan = started or str((scan_data or {}).get("scanned_at") or "")
    last_finish = finished
    # 进度目标：优先用实时图库总数（删除后与图库实际一致），pct 上限 100%
    total_display = total
    pct2 = min(100, (scanned * 100 // total_display) if total_display else 0)
    prog = f'''
      <div class="junk-progress" id="junk-progress" data-running="{str(bool(running)).lower()}">
        <div class="prog-row"><span class="prog-label">进度</span><span class="prog-val">{scanned} / {total_display}（{pct2}%）</span></div>
        <div class="ui-progress"><i style="--pct:{pct2}%"></i></div>
        <div class="prog-row"><span class="prog-label">状态</span><span class="prog-val">{status_line}</span></div>
        <div class="prog-row"><span class="prog-label">算力</span><span class="prog-val">OCR 文字广告扫描固定使用 CPU 子进程（1 GiB 内存边界设计），不占用核显 GPU</span></div>
        <div class="prog-row"><span class="prog-label">疑似</span><span class="prog-val"><b>{len(pending)}</b> 张待确认 · 已归档 {kept_count or 0} 张 · 已删除 {deleted_count} 张 · 待扫新图 {unscanned or 0}</span></div>
      </div>'''
    scan_actions = f'''
      <form method="post" action="/admin/junk/scan" class="inline-form" id="junk-scan-form">
        <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
        <button type="submit" class="btn primary" id="junk-scan-btn" {"disabled" if running else ""}>{"扫描中…" if running else "重新扫描全库"}</button>
      </form>
      <form method="post" action="/admin/junk/stop" class="inline-form" id="junk-stop-form">
        <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
        <button type="submit" class="btn" id="junk-stop-btn" {"disabled" if not running else ""}>停止</button>
      </form>
      <form method="post" action="/admin/junk/complete" class="inline-form" id="junk-complete-form">
        <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
        <button type="submit" class="btn" id="junk-complete-btn" {"disabled" if (running or not pending) else ""} data-ui-confirm="确认完成本轮？待确认的 {len(pending)} 张将标记为保留并归档，不再列出，下次也不再扫描；之后新入库图片将自动开始新一轮扫描。">完成本轮（{len(pending)}）</button>
      </form>'''
    ocr_head = section_head(
        "OCR",
        "文字广告检测 · 全库扫描",
        desc=f"上次扫描：{esc(last_scan) or '—'}（完成时间：{esc(last_finish) or '—'}）。"
             "识别聊天截屏与文字广告（文字框 ≥8 个 或 文字面积占比 ≥8%），结果需人工确认后移入回收站。",
    )
    list_head = section_head(
        "LIST",
        "疑似垃圾图",
        desc=f"共 {len(pending)} 张待确认。勾选后可移入回收站（7 天内可恢复）。",
        actions=f'''<input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
          <button type="button" class="btn secondary" id="junk-select-all">全选</button>
          <button type="submit" class="btn danger" id="junk-delete-btn" disabled data-ui-confirm="将勾选的图片移入回收站，7 天内可在回收站恢复。确定继续？" data-ui-danger="true">移入回收站（0）</button>''',
    )
    body = f"""
    {notice}

    <div class="junk-op-grid">
    <section class="config-section" id="similar-detection">
      {section_head("SIMILARITY", "相似图检测", desc="扫描生成候选，比较原图后再确认。建议优先保留收藏、高分辨率和较大的文件。")}
      <p id="similar-detection-status" role="status">{similar_detail}</p>
      <p class="muted">上次扫描：<span id="similar-detection-time">{similar_time}</span></p>
      <div class="detection-actions">
        <button type="button" class="btn primary" data-library-action="scan_similar">开始相似图扫描</button>
        <button type="button" class="btn secondary" data-library-action="rebuild_dhash">重建感知哈希索引</button>
      </div>
    </section>

    {_render_cleanup_section(csrf_token, cleanup)}

    <section class="config-section" id="scan">

      {ocr_head}

      {prog}

      {f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>扫描异常</b><p>{scan_err}</p></div></div>' if scan_err else ''}

      <p class="scan-help">手动扫描全部有效图片；自动扫描仅处理新图。历史保留决定不变，疑似图片须勾选确认后才删除。</p>
      <p id="junk-scan-error" class="notice error" role="alert" hidden></p>
      <div class="scan-actions">{scan_actions}</div>

    </section>
    </div>

    <section class="config-section" id="list">

      <form method="post" action="/admin/junk/delete" id="junk-delete-form">

      {list_head}

      <div class="junk-grid" id="junk-grid">{pending_block}</div>

      </form>

    </section>

    <section class="config-section" id="log">

      {section_head("LOG", "删除日志", desc="记录每次垃圾图删除动作（时间 / 图片ID / 文件路径）。")}

      <div class="table-wrap output-table">

        <table><thead><tr><th>删除记录</th></tr></thead><tbody id="junk-log-body">{log_block}</tbody></table>

      </div>

      <p class="log-note" id="junk-log-note">{log_note}</p>

    </section>"""
    # 图库检测页的三个脚本（批量勾选 + 扫描轮询 / 相似检测状态 / 大图灯箱）合并成一个
    # 静态文件 admin-junk.js；放 extra_scripts 而非 body，是因为 render_shell 的加载顺序是
    # body → ui-dialog/ui-http/admin.js → admin-tabs.js → extra_scripts，写在 body 里的
    # 立即执行代码会在 tgFetch/tgPolling/uiConfirm 定义之前求值（M14 迁移后尤其明显）。
    return render_shell(
        title="图库检测 · TG 图库控制台",
        active="/admin/junk",
        body=body,
        csrf_token=csrf_token,
        main_class="page-main junk-page",
        include_admin_js=False,
        extra_scripts=page_script("admin-junk.js"),
    )
