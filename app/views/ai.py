# -*- coding: utf-8 -*-
"""管理台视图层 · AI 分类与评估页（Phase 3 自 admin.py 拆出）。"""

from .dashboard import backend_text
from .shell import _confirm_attr, esc, page_script, render_shell



def render_ai_validation_section(
    csrf_token,
    validation=None,
    validation_item=None,
    validation_label="",
    message="",
    error="",
):
    """渲染 AI 人工验证区，既可嵌入整页，也可由前端单独替换。"""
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
        f'<option value="{esc(str(x.get("label") or ""), quote=True)}" '
        f'{"selected" if str(x.get("label") or "") == selected_label else ""}>'
        f'{esc(str(x.get("label") or ""))}（{int(x.get("reviewed") or 0)}/{int(x.get("total") or 0)}）</option>'
        for x in (validation.get("label_stats") or [])
    )
    feedback = ""
    if message:
        feedback = f'<div class="validation-feedback success" role="status">{esc(message)}</div>'
    elif error:
        feedback = f'<div class="validation-feedback error" role="alert">{esc(error)}</div>'
    elif generation_running:
        progress_text = f"{generation_done}/{generation_total}" if generation_total else "正在准备样本池"
        feedback = f'<div class="validation-feedback success" role="status">正在后台分析候选：{progress_text}</div>'
    elif generation.get("error"):
        feedback = f'<div class="validation-feedback error" role="alert">{esc(str(generation.get("error")))}</div>'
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
        review_html = f'''<div class="ai-review-card ai-review-master">
          <figure class="ai-review-media">
            <div class="ai-review-frame"><img src="/images/{_quote(rel, safe='/')}" alt="待复核图片"></div>
            <figcaption>图片 #{image_id}</figcaption>
          </figure>
          <div class="ai-review-content">
            <span class="ai-review-kicker">当前判断目标</span>
            <h3>{esc(label)}</h3>
            <dl class="ai-review-meta"><div><dt>候选来源</dt><dd>{suggestion}</dd></div><div><dt>操作方式</dt><dd>判断图片是否符合目标标签</dd></div></dl>
            <form id="ai-review-form" method="post" action="/admin/ai-classify/review" class="ai-review-actions">
              <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
              <input type="hidden" name="label" value="{esc(label, quote=True)}">
              <input type="hidden" name="filter_label" value="{esc(selected_label, quote=True)}">
              <input type="hidden" name="image_id" value="{image_id}">
              <button id="review-positive" class="btn primary" name="expected" value="1"><kbd>1</kbd> 符合标签</button>
              <button id="review-negative" class="btn" name="expected" value="0"><kbd>2</kbd> 不符合</button>
              <a id="review-skip" class="btn" href="{fallback_url}" data-fragment-url="{fragment_url}"><kbd>S</kbd> 暂时跳过</a>
            </form>
            <p class="ai-review-hint">支持键盘快捷键 1、2、S。操作后只更新此验证区。</p>
          </div>
        </div>'''
    return f'''<div id="ai-validation" class="task-output ai-validation-panel" data-label="{esc(selected_label, quote=True)}" data-generating="{1 if generation_running else 0}">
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
          <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
          <input type="hidden" name="label" value="{esc(selected_label, quote=True)}">
          <button class="btn"{generate_disabled}>{generate_text}</button>
        </form>
        <form id="ai-validation-reset" method="post" action="/admin/ai-classify/validation/reset"
              data-ui-confirm-submit="将删除全部 {reviewed} 条复核记录并重新生成第一轮候选（旧数据自动备份为 archive），确定继续？" data-ui-danger="true">
          <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
          <button class="btn danger" {' disabled' if generation_running else ''}>重置验证集重新开始</button>
        </form>
      </div>
      {feedback}
      <div class="ai-validation-body">{review_html}</div>
    </div>'''


def render_ai_queue(queue):
    from datetime import datetime
    if not queue:
        return ''
    state = '已暂停' if queue.get('paused') else ('等待资源' if queue.get('reason') else '已启用')
    next_retry = queue.get('next_retry')
    next_text = datetime.fromtimestamp(next_retry).strftime('%m-%d %H:%M:%S') if next_retry else '无计划重试'
    counts = ' · '.join(f'{label} {int(queue.get(key) or 0)}' for key, label in (
        ('pending', '待处理'), ('retry_waiting', '等待重试'), ('retry_due', '已到重试时间'),
        ('missing', '原图缺失'), ('failed', '推理失败')))
    backend = {'ov-gpu': '核显 GPU（OpenVINO）', 'ort-cpu': 'CPU（onnxruntime）'}.get(
        queue.get('backend'), '尚未加载模型')
    detail = esc(str(queue.get('reason') or '新图自动入队，成功记录不重复推理'))
    error = esc(str(queue.get('last_error') or '无'))
    return (f'<section class="ai-queue-card"><h3>AI 队列：{state}</h3><p>{counts}</p>'
            f'<p>{detail}<br>推理后端：{backend}<br>下次重试：{next_text}<br>最近失败原因：{error}</p>'
            '<small>重试计数包含失败和缺失项；已暂停时不会执行到期任务。</small></section>')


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
    inference_backend=None,
    inference_models=None,
    message="",
    error="",
):
    """渲染「AI 自动分类」独立页面：本地视觉+关键词分类 / 标签与阈值配置。"""
    notice = ""
    if message:
        notice = f'<div class="notice success" role="status"><span aria-hidden="true">\u2713</span><div><b>操作成功</b><p>{esc(message)}</p></div></div>'
    elif error:
        notice = f'<div class="notice error" role="alert"><span aria-hidden="true">!</span><div><b>操作失败</b><p>{esc(error)}</p></div></div>'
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
    model_path = str(model.get("model_path") or "")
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
        del_confirm = _confirm_attr(
            f'确定删除标签「{n}」？已打该标签的图片不受影响，但后续不再识别该标签。')
        label_rows += (
            "<tr>"
            f'<td><input type="text" name="label_name" value="{esc(n, quote=True)}"></td>'
            f'<td><textarea class="ai-prompt" name="label_prompt" rows="2" placeholder="使用具体中文描述，重建向量后生效">{esc(p)}</textarea></td>'
            f'<td><input class="ai-threshold" type="number" step="0.01" min="0" max="1" name="label_threshold" value="{esc(str(th), quote=True)}" placeholder="阈值（缺失用 0.42）"></td>'
            f'<td><button type="submit" formaction="/admin/ai-label/delete" formnovalidate name="label" value="{esc(n, quote=True)}" class="btn danger" data-ui-confirm="{del_confirm}" data-ui-danger="true">删除</button></td>'
            "</tr>"
        )
    ai_result = ai_result or {}
    queue_block = render_ai_queue(ai_result.get('queue'))
    res_running = bool(ai_result.get("running"))
    res_scanned = int(ai_result.get("scanned") or 0)
    res_total = int(ai_result.get("total") or 0)
    res_pct = max(0, min(100, int(ai_result.get("pct") or 0)))
    raw_detail = str(ai_result.get("detail") or "").strip()
    raw_time = str(ai_result.get("time") or "").strip()
    res_detail = esc(raw_detail if raw_detail and raw_detail != "尚未运行" else "暂无运行中任务")
    res_time = esc(raw_time or "-")
    if res_running:
        res_detail = (f"执行中：已分类 {res_scanned}/{res_total} 张（{res_pct}%）" if res_total
                      else f"执行中：已处理 {res_scanned} 张")
    res_progress = ""
    if res_running and res_total:
        res_progress = (
            f'<div class="ui-progress progress-inline">'
            f'<i style="--pct:{res_pct}%"></i></div>'
        )
    has_run = bool(ai_result.get("scanned")) or (raw_time not in ("", "-")) or (raw_detail not in ("", "尚未运行"))
    res_btn_disabled = " disabled" if res_running else ""
    stop_btn = (
        '<button type="submit" name="action" value="ai_classify_stop" class="btn warning">停止识别</button>'
        if res_running
        else ""
    )
    # Phase 3 §5.3.2：各模型实时推理后端 + 「重新探测 GPU」入口（status.inference_models）
    _model_lines = []
    for _name, _info in sorted((inference_models or {}).items()):
        _cd = int((_info or {}).get('cooldown_remaining') or 0)
        _model_lines.append(
            '<small>%s · %s%s</small>' % (
                esc(str(_name)),
                esc(backend_text((_info or {}).get('backend'))),
                ('（GPU 冷却 %d 秒）' % _cd) if _cd else '',
            )
        )
    ai_gpu_diag = (
        '<div class="ai-overview" aria-label="推理设备实时状态">'
        + (''.join(_model_lines) if _model_lines else '<small>推理模型尚未加载（懒加载：首批识别任务触发）</small>')
        + ('<button type="button" class="btn secondary gpu-retry" data-gpu-retry '
           'title="清空冷却并重建 OpenVINO Core 后立即重探">重新探测 GPU</button>')
        + '</div>'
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
            f"<tr><td>{esc(str(x.get('tag') or ''))}</td><td>{float(x.get('score') or 0):.4f}</td>"
            f"<td>{float(x.get('threshold') or 0):.4f}</td><td>{'命中' if x.get('selected') else esc(str(x.get('reason') or '未命中'))}</td></tr>"
            for x in (test_result.get("scores") or [])[:5]
        )
        tags = "、".join(test_result.get("tags") or []) or "无命中"
        test_html = (
            f'<div class="task-output ai-diagnostic"><b>图片 #{int(test_result.get("image_id") or 0)}：{esc(tags)}</b>'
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
        f'<div class="hour-cell{" dim" if int(x.get("scanned") or 0) <= 0 else ""}" title="{int(str(x.get("h") or 0)):02d}:00 扫描 {int(x.get("scanned") or 0)} 张">'
        f'<i style="--barh:{max(2, round(56 * int(x.get("scanned") or 0) / _hmax))}px"></i>'
        f'<small>{int(str(x.get("h") or 0)):02d}</small></div>'
        for x in hourly_rows
    ) or '<div class="muted">暂无运行数据</div>'
    redis_badge = (
        '<span class="redis-ok">Redis 正常</span>' if redis_status.get("ok") else 
        f'<span class="redis-down">Redis 降级（{int(redis_status.get("degraded_count") or 0)} 次 · {esc(str(redis_status.get("last_degraded") or "-"))}）</span>'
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
                + '" y2="' + f"{y:.1f}" + '" stroke="var(--line)"/>'
                '<text x="' + str(PL - 5) + '" y="' + f"{y + 3:.1f}" + '" class="cv-t">' + f"{v:.2f}" + "</text>"
            )
        for t in (0.30, 0.40, 0.50, 0.60):
            xv = px(t)
            grid += (
                '<line x1="' + f"{xv:.1f}" + '" y1="' + str(PT) + '" x2="' + f"{xv:.1f}"
                + '" y2="' + str(H - PB) + '" stroke="var(--line)"/>'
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
                + '" y2="' + str(H - PB) + '" stroke="var(--info)" stroke-width="1.4" stroke-dasharray="4,3"/>'
                '<text x="' + f"{px(cur_t) - 22:.1f}" + '" y="' + str(PT + 10) + '" class="cv-t" fill="var(--info)">当前 ' + f"{cur_t:.2f}" + "</text>"
            )
        if 0.30 <= sug_t <= 0.60:
            marks += (
                '<line x1="' + f"{px(sug_t):.1f}" + '" y1="' + str(PT) + '" x2="' + f"{px(sug_t):.1f}"
                + '" y2="' + str(H - PB) + '" stroke="var(--success)" stroke-width="1.4" stroke-dasharray="6,3"/>'
                '<text x="' + f"{px(sug_t) + 4:.1f}" + '" y="' + str(PT + 10) + '" class="cv-t" fill="var(--success)">建议 ' + f"{sug_t:.2f}" + "</text>"
            )
        return (
            '<svg class="ai-calib" viewBox="0 0 ' + str(W) + " " + str(H) + '" role="img" aria-label="标签 '
            + esc(str(x.get("label") or ""), quote=True)
            + ' 校准曲线">' + grid + '<polyline points="' + pts_p + '" fill="none" stroke="var(--chart-2)" stroke-width="2"/>'
            + '<polyline points="' + pts_r + '" fill="none" stroke="var(--warning)" stroke-width="2"/>' + marks
            + '<text x="' + str(PL) + '" y="' + str(H - 4) + '" class="calib-legend" fill="var(--chart-2)">— 精确率</text>'
            + '<text x="' + str(PL + 80) + '" y="' + str(H - 4) + '" class="calib-legend" fill="var(--warning)">— 召回率</text>'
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
                '<form method="post" action="/admin/ai-classify/validation/generate" class="rule-actions tight">'
                '<input type="hidden" name="csrf" value="' + esc(str(csrf), quote=True) + '">'
                '<input type="hidden" name="label" value="' + esc(label, quote=True) + '">'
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
            '<tr class="metric-' + esc(rec, quote=True) + '">'
            + "<td><b>" + esc(label) + "</b><small>"
            + esc(str(x.get('recommendation_text') or ''))
            + "</small>" + action + "</td>"
            + base_cells + cells + thresh + "</tr>" + curve_row
        )
    metric_rows = "".join(
        _metric_row_short(x, csrf_token) for x in (validation.get("metrics") or [])
    )
    applicable_thresholds = int(validation.get("applicable_thresholds") or 0)
    apply_threshold_button = (
        f'<form method="post" action="/admin/ai-classify/validation/apply-thresholds" class="rule-actions">'
        f'<input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">'
        f'<button class="btn" data-ui-confirm="仅应用样本充分、建议精确率至少 80%、召回率至少 25% 且 F0.5 明显提升的 {applicable_thresholds} 个阈值，确认继续？">应用 {applicable_thresholds} 个可靠建议</button></form>'
        if applicable_thresholds else ""
    )
    body = f"""
    {notice}

    <div class="section-head"><div><span class="eyebrow">AI</span><h2>AI 自动分类</h2><p>图像内容识别自动打标签（不移动文件 / 不改分类目录）。本地视觉特征 + 关键词语义零依赖实时分类。入库新图自动叠加本地分类。</p></div></div>

    <div class="ai-tabs" role="group" aria-label="AI 分类功能区">
      <button type="button" class="ai-tab-btn active" data-pane="overview" aria-pressed="true">概览</button>
      <button type="button" class="ai-tab-btn" data-pane="labels" aria-pressed="false">标签配置</button>
      <button type="button" class="ai-tab-btn" data-pane="validation" aria-pressed="false">验证评估</button>
    </div>

    <div class="ai-pane active" data-pane="overview">

    <div class="ai-overview" aria-label="AI 分类配置概览">
      <article><span>本地 CLIP</span><strong>{model_state}</strong><small>Chinese-CLIP · {esc(backend_text(inference_backend))}</small></article>
      <article><span>识别标签</span><strong>{label_count} 个</strong><small>每张最多 {model_max_tags} 个</small></article>
      <article><span>逐标签阈值</span><strong>{strict_count} 个</strong><small>缺失标签用 0.42 兜底</small></article>
    </div>

    {ai_gpu_diag}

    {queue_block}
    <div class="section-head task-output"><div><span class="eyebrow">TASK</span><h2>分类任务</h2><p>{res_detail}<br><small>时间：{res_time}<br>{telemetry}<br>{telemetry24}</small></p>{res_progress}{hourly_block}
      <form method="post" action="/admin/action?from=aiclassify" class="rule-actions">
        <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">
        <button type="submit" name="action" value="ai_classify" class="btn primary"{res_btn_disabled}>开始全库分类</button>
        {stop_btn}
        <button type="submit" name="action" value="rebuild_embeddings" class="btn">重建标签向量</button>
        <button type="submit" name="action" value="reset_ai_classify" class="btn danger" data-ui-confirm="将删除全部已分类数据并重新识别全库，确定执行？" data-ui-danger="true">删除分类数据重新识别</button>
      </form>
    </div></div>

    </div>

    <form method="post" action="/admin/ai-classify/save" class="rule-row rule-new ai-config">
      <input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}">

      <div class="ai-pane" data-pane="labels">

      <div class="field check ai-f-full"><label class="check-label"><input type="checkbox" name="enabled" value="1" {enabled}> 启用 AI 自动分类</label></div>

      <div class="field ai-f-full"><label>本地关键词规则（每行：关键词:标签，命中文件名 / 频道名自动打标签）</label><textarea class="kw-text" name="keywords" rows="7" placeholder="cos:cosplay&#10;jk:jk&#10;丝袜:丝袜&#10;写真:写真">{esc(kw_text)}</textarea></div>

      <div class="field ai-f-block"><label><b>本地 CLIP 模型（可选，ONNX · CPU 运行 · 识别服装/风格）</b></label></div>

      <div class="field check ai-f-200"><label class="check-label"><input type="checkbox" name="model_enabled" value="1" {model_on}> 启用本地 CLIP</label></div>

      <div class="field ai-f-model"><label>模型文件（部署时固定）</label><input type="text" value="{esc(str(model_path), quote=True)}" disabled placeholder="/data/model/cn_clip_visual.onnx"></div>


      <div class="field ai-f-150"><label>每张最多标签</label><input type="number" min="1" max="8" name="model_max_tags" value="{model_max_tags}"></div>

      <div class="field ai-f-block"><label><b>标签管理（AI 输出标签，可增删改；点「保存配置」生效，新增 / 修改识别词后点「重建标签向量」）</b></label></div>

      <div class="field ai-table-wrap">
        <table class="ai-label-table ai-label-editor">
          <tr>
            <th>标签名</th>
            <th>CLIP 识别词</th>
            <th>严格阈值</th>
            <th>操作</th>
          </tr>
          {label_rows}
          <tr>
            <td><input type="text" name="new_label_name" placeholder="新标签名"></td>
            <td><textarea class="ai-prompt" name="new_label_prompt" rows="2" placeholder="具体描述人物、服装、颜色与可见特征"></textarea></td>
            <td><input class="ai-threshold" type="number" step="0.01" min="0" max="1" name="new_label_threshold" placeholder="全局"></td>
            <td><span class="ai-cell-hint">填这三格保存即新增</span></td>
          </tr>
        </table>
      </div>

    </div>

      <div class="rule-actions flex-full">
        <button type="submit" class="btn primary">保存配置</button>
      </div>

    </form>

    <div class="ai-pane" data-pane="validation">

    <section class="ai-tools-grid">
      <div class="task-output"><span class="eyebrow">DIAGNOSE</span><h2>单图识别诊断</h2><p>输入图库图片 ID，显示 Top 5 分数、实际阈值和互斥/数量规则。</p><form method="post" action="/admin/ai-classify/test" class="rule-actions"><input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}"><input name="image_id" type="number" min="1" required placeholder="图片 ID"><button class="btn primary">开始测试</button></form>{test_html}</div>
      {validation_html}
    </section>

    <div class="task-output ai-evaluation"><span class="eyebrow">EVALUATION</span><h2>逐标签评估与阈值建议</h2><p>{'评估中：' + str(int(evaluation.get('done') or 0)) + '/' + str(int(evaluation.get('total') or 0)) + ('（复用已有分数 ' + str(int(evaluation.get('reused') or 0)) + ' · 重新识别 ' + str(int(evaluation.get('computed') or 0)) + '）' if not evaluation.get('force_rescore') else '（强制全量重算）') if evaluation.get('running') else ('上次评估：' + str(evaluation.get('time') or validation.get('updated_at') or '尚未运行') + ('（复用 ' + str(int(evaluation.get('reused') or 0)) + ' · 重算 ' + str(int(evaluation.get('computed') or 0)) + '）' if evaluation.get('time') else ''))}。评估使用人工复核为正/负的样本按当前模型计算分数，得出各标签精确率/召回率与建议阈值；可信建议（每类至少 10 正 10 负、建议精确率≥80%、召回率≥25%、F0.5 提升）可一键应用。</p><div class="evaluation-actions"><form method="post" action="/admin/ai-classify/validation/evaluate" class="rule-actions"><input type="hidden" name="csrf" value="{esc(csrf_token, quote=True)}"><label class="check-label small"><input type="checkbox" name="force" value="1"> 强制重新识别全部样本分数（模型/识别词刚改动后勾选，较慢）</label><button class="btn primary" {'disabled' if evaluation.get('running') else ''}>重新计算指标</button></form>{apply_threshold_button}</div><div class="ai-table-wrap"><table class="ai-label-table"><tr><th>标签 / 结论</th><th>样本分布</th><th>精确率</th><th>召回率</th><th>F1</th><th>F0.5</th><th>当前 → 建议阈值</th></tr>{metric_rows}</table></div></div>

    </div>"""
    # AI 页不加载 admin.js（无仪表盘轮询）；主题切换由 ui-theme.js、页签由 admin-tabs.js 负责
    return render_shell(
        title="AI 分类 · TG 图库控制台",
        heading="TG 图库控制台",
        subtitle="AI 自动分类",
        active="/admin/ai-classify",
        body=body,
        csrf_token=csrf_token,
        main_class="page-main",
        include_admin_js=False,
        extra_scripts=page_script("admin-ai.js"),
    )
