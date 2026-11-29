# -*- coding: utf-8 -*-
"""管理台视图层 · 运行概览与页面分发（Phase 3 自 admin.py 拆出）。"""

from .shell import esc, render_notice, render_shell



BACKEND_TEXT_MAP = {'ov-gpu': '核显 GPU（OpenVINO）', 'ort-cpu': 'CPU（onnxruntime）'}


def backend_text(backend):
    """推理设备文案的唯一映射（概览卡与 AI 页共用，D3 口径：/api/status.inference_backend）。"""
    return BACKEND_TEXT_MAP.get(backend, '未知' if backend else '尚未加载模型')


def _render_dashboard(status, csrf_token, backups=None):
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
    memory_pct = f"{memory_percent:.1f}" if memory_percent is not None else "0"
    disk_pct = f"{100 - disk_percent:.1f}" if disk_percent is not None else "0"
    error_html = "".join(
        "<li><code>{}</code> · {}<small>{}</small></li>".format(
            esc(str(row.get("time", ""))),
            esc(str(row.get("reason", "未知错误"))),
            esc(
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
            esc(str(row.get("time", ""))),
            esc(status_labels.get(row.get("status"), ("其他", "oth"))[0]),
            esc(status_labels.get(row.get("status"), ("其他", "oth"))[1]),
            esc(str(row.get("reason", ""))),
            esc(f"频道 {row.get('channel_key', '')} / 消息 {row.get('message_id', '')}"),
        )
        for row in (status.get("recent_events", []) or [])
    ) or '<li class="muted">暂无处理记录</li>'
    def _health_dot(cls):
        return f'<span class="health-dot {cls}"></span>'
    channel_health_html = "".join(
        "<tr class='h-{1}'><td>{4}{0}</td><td>{2}</td><td class='num'>{3}</td></tr>".format(
            esc(str(row.get("channel", "未知频道"))),
            esc(str(row.get("status", "ok"))),
            esc(str(row.get("status_text", ""))),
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
        safe_label = esc(str(job.get("label", "")), quote=True)
        return (
            ' <form method="post" action="/admin/tasks/cancel" class="job-cancel-form" '
            'data-ui-confirm-submit="确定取消任务「%s」？">'
            '<input type="hidden" name="csrf" value="%s">'
            '<input type="hidden" name="label" value="%s">'
            '<button type="submit" class="job-cancel-btn">取消</button></form>'
            % (safe_label, esc(csrf_token, quote=True), safe_label)
        )
    jobs_html = "".join(
        "<li><b>{}</b> · {}{}<small>{} · {}</small></li>".format(
            esc(str(job.get("label", "后台任务"))),
            esc(job_states.get(job.get("state"), "未知")),
            _job_cancel_button(job),
            esc(str(job.get("time", ""))),
            esc(str(job.get("detail", ""))),
        )
        for job in (status.get("background_jobs", []) or [])
    ) or '<li class="muted">暂无手动后台任务</li>'
    last_image = status.get("last_image") or {}
    if last_image:
        last_image_html = (
            '<p class="last-image" id="last-image"><b>最近入库</b> '
            f'<span>{esc(str(last_image.get("time", "")))} · '
            f'{esc(str(last_image.get("channel", "未知频道")))} · '
            f'{esc(str(last_image.get("path", "")))}</span></p>'
        )
    else:
        last_image_html = '<p class="last-image muted" id="last-image"><b>最近入库</b> <span>尚无入库图片</span></p>'
    token = esc(csrf_token, quote=True)
    # 推理设备卡（D3 口径：/api/status.inference_backend；OCR 设计固定 CPU，不新造字段）
    _bk = status.get('inference_backend')
    inference_text = backend_text(_bk)
    _fb = int(status.get('inference_fallback_count') or 0)
    _fb_at = esc(str(status.get('inference_last_fallback') or ''), quote=True)
    _gpu_ready = bool(status.get('inference_gpu_available'))
    _gpu_name = str(status.get('inference_gpu_name') or '')
    _infer_err = str(status.get('inference_last_error') or '')
    _infer_cd = int(status.get('inference_cooldown_seconds') or 0)
    inference_sub = 'CLIP·NudeNet · OCR：CPU（设计固定）'
    inference_title = inference_sub
    if _bk is None and _gpu_ready:
        # Phase 1/3：空闲待机 ≠ 未启用——设备枚举已有 GPU，模型懒加载后即走 ov-gpu
        inference_text = '核显 GPU 就绪'
        inference_sub = '空闲待机 · CLIP·NudeNet · OCR：CPU'
        inference_title = (('核显就绪（%s）· 空闲待机 · CLIP·NudeNet 懒加载后走 OpenVINO GPU · OCR：CPU' % _gpu_name)
                           if _gpu_name else inference_sub)
    elif _bk == 'ov-gpu' and _gpu_name:
        inference_title = '核显（%s）· CLIP·NudeNet 走 OpenVINO GPU · OCR：CPU（设计固定）' % _gpu_name
    if _fb > 0:
        # 缩文案（销账 #0）：回退信息前置，窄卡折行钳位内可见；全量细节进 title
        inference_sub = 'GPU 回退 %d 次 · CLIP·NudeNet · OCR：CPU' % _fb
        inference_title = 'GPU 回退 %d 次%s · CLIP·NudeNet · OCR：CPU（设计固定）' % (
            _fb, ('，最近 ' + _fb_at) if _fb_at else '')
        # Phase 1 诊断透出：最近失败原因与冷却倒计时进 title（fail-closed，不吞错）
        if _infer_err:
            inference_title += '；最近错误：' + _infer_err
        if _infer_cd:
            inference_title += '；冷却剩余 %d 秒' % _infer_cd
    # §5.3.2 + 复审 P2：「重新探测 GPU」按钮口径与 admin.js 轮询侧同步——
    # 回退 / 冷却 / 「GPU 未就绪且当前非 ov-gpu」（如启动探测失败）都可见。
    gpu_retry = ''
    if _fb > 0 or _infer_cd > 0 or (_bk != 'ov-gpu' and not _gpu_ready):
        gpu_retry = ('<button type="button" class="btn secondary gpu-retry" data-gpu-retry '
                     'title="清空冷却并重建 OpenVINO Core 后立即重探">重新探测 GPU</button>')
    backup_options = "".join(
        f'<option value="{esc(name, quote=True)}">{esc(name)}</option>'
        for name in (backups or [])
    )
    restore_html = ""
    if backup_options:
        restore_html = f"""

        <div class="backup-panel">

          <div><b>配置备份</b><small>恢复前会再备份一次当前配置</small></div>

          <form method="post" action="/restore" class="restore" data-ui-confirm-submit="恢复后将覆盖当前配置，确认继续？" data-ui-danger="true">

            <input type="hidden" name="csrf" value="{token}">

            <label class="sr-only" for="backup-select">选择配置备份</label>

            <select id="backup-select" name="backup" required>{backup_options}</select>

            <button type="submit" class="warning">恢复配置备份</button>

          </form>

        </div>

        """
    return f"""

    <section class="dashboard" id="overview" aria-labelledby="overview-title">

      <div class="dashboard-head"><div><span class="eyebrow">OVERVIEW</span><div class="heading-line"><h2 id="overview-title">运行状态</h2><span class="status {state_class}" id="system-status" aria-live="polite"><i></i>{state_text}</span></div></div><div class="status-tools"><span class="uptime" id="uptime">↻ 已运行 {esc(str(status.get('uptime', '-')))}</span><button type="button" class="refresh-button" id="refresh-status" title="立即刷新运行状态"><i aria-hidden="true">↻</i><span id="refresh-label">自动刷新</span></button></div></div>

      <div class="quickhead"><div class="section-title">快捷操作</div><div class="meta"><span>任务提交后在后台执行，不会阻塞采集。</span></div></div>

      <div class="action-title">

      <form method="post" action="/action" class="actions">

        <input type="hidden" name="csrf" value="{token}">

        <span class="action-group"><span class="action-group-label" aria-hidden="true">日常运维</span><button type="submit" name="action" value="resolve_channels" class="secondary">解析频道</button><button type="submit" name="action" value="retry_errors" class="secondary">重试失败</button><button type="submit" name="action" value="test_notify" class="secondary">测试通知</button><button type="submit" name="action" value="daily_report" class="secondary">发送日报</button></span>

        <span class="action-group"><span class="action-group-label" aria-hidden="true">存储维护</span><button type="submit" name="action" value="run_maintenance" class="secondary">立即维护</button><button type="submit" name="action" value="rebuild_orphan_index" class="secondary">重建孤儿索引</button><button type="submit" name="action" value="generate_thumbs" class="secondary">生成缩略图</button><button type="submit" name="action" value="repair_thumbs" class="secondary">修复缩略图</button></span>

      </form>

      </div>

      <div class="cards cards-primary">

        <article class="{telegram_class}" data-metric="telegram"><i aria-hidden="true">TG</i><div><span>Telegram</span><strong>{telegram_text}</strong><small></small></div></article>

        <div class="metric-duo">
        <article class="good" data-metric="today_saved"><i aria-hidden="true">＋</i><div><span>今日新增</span><strong>{int(status.get('today_saved', 0))} 张</strong><small></small></div></article>
        <article class="{failure_class}" data-metric="today_failed"><i aria-hidden="true">!</i><div><span>今日失败</span><strong>{int(status.get('today_failed', 0))} 条</strong><small></small></div></article>
        </div>

        <div class="metric-duo">
        <article class="accent" data-metric="total_images"><i aria-hidden="true">▧</i><div><span>图库总量</span><strong>{int(status.get('total_images', 0))} 张</strong><small></small></div></article>
        <article data-metric="total_size"><i aria-hidden="true">◫</i><div><span>图库容量</span><strong>{esc(str(status.get('total_size', '0 B')))}</strong><small></small></div></article>
        </div>

        <article class="accent" data-metric="inference_backend"><i aria-hidden="true">⚡</i><div><span>推理设备</span><strong>{inference_text}</strong><small title="{inference_title}">{inference_sub}</small>{gpu_retry}</div></article>
      </div>

      <div class="meters">
        <article class="{memory_class}" data-metric="memory"><div class="meter-head"><span>容器内存水位</span><strong>{esc(str(status.get('memory', '-')))}</strong></div><div class="metric-meter"><i style="--pct:{memory_pct}%"></i></div><small>{esc(memory_detail)}</small></article>
        <article class="{disk_class}" data-metric="disk_free"><div class="meter-head"><span>磁盘余量</span><strong>{esc(str(status.get('disk_free', '-')))}</strong></div><div class="metric-meter free"><i style="--pct:{disk_pct}%"></i></div><small>{esc(disk_detail)}</small></article>
      </div>

      <div class="cards cards-secondary">
        <article data-metric="today_duplicate"><i aria-hidden="true">≈</i><div><span>今日重复</span><strong>{int(status.get('today_duplicate', 0))} 张</strong><small></small></div></article>
        <article data-metric="today_skipped"><i aria-hidden="true">↷</i><div><span>今日跳过</span><strong>{int(status.get('today_skipped', 0))} 条</strong><small></small></div></article>
        <article class="accent" data-metric="monitored_channels"><i aria-hidden="true">◎</i><div><span>监控频道</span><strong>{int(status.get('monitored_channels', 0))} 个</strong><small></small></div></article>
        <article data-metric="database_size"><i aria-hidden="true">DB</i><div><span>数据库大小</span><strong>{esc(str(status.get('database_size', '0 B')))}</strong><small></small></div></article>
        <article data-metric="database_backups"><i aria-hidden="true">↺</i><div><span>数据库备份</span><strong>{int(status.get('database_backups', 0))} 份</strong><small></small></div></article>
      </div>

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


def render_page(
    csrf_token,
    message="",
    error="",
    status=None,
    backups=None,
):
    notice = render_notice(message, error)
    body = f"""
  {notice}
  {_render_dashboard(status or {}, csrf_token, backups)}
"""
    return render_shell(
        title="TG 图库控制台",
        heading="TG 图库控制台",
        subtitle="采集状态、分类规则与维护操作集中管理",
        active="/admin",
        body=body,
        csrf_token=csrf_token,
    )
