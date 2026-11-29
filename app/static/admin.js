// M11：整包 IIFE——以前 17 个函数与 `form`/`dirty`/`PICKER_DATA` 直接落在 window 上，
// 任何后加载的脚本都能撞名（`form`、`running`、`api` 都是常见名），也开不了 CSP。
// 分类按钮通过事件委派接线，避免依赖 CSP 会拦截的内联 onclick。
(function () {
'use strict';

const form = document.getElementById('config-form');
if (form) form.addEventListener('submit', (e) => {
  if (form._uiConfirmed) { form._uiConfirmed = false; return; }
  const rows = [...document.querySelectorAll('.category-row')];
  if (rows.length) return;
  e.preventDefault();
  window.uiConfirm('当前没有任何分类配置，保存后采集将停止接收新图片。\n确认要清空并保存吗？', { danger: true }).then((ok) => {
    if (!ok) return;
    form._uiConfirmed = true;
    if (form.requestSubmit) form.requestSubmit(); else form.submit();
  });
});
const searchInput = document.getElementById('category-search');
let dirty = false;
function setDirty(value = true) {
  dirty = value;
  const di = document.getElementById('dirty-indicator');
  if (di) di.hidden = !value;
  if (typeof updateRefreshLabel === 'function') updateRefreshLabel();
}
function updateRowSummary(row) {
  const name = row.querySelector('.name-input').value.trim() || '未命名分类';
  const enabled = row.querySelector('.enabled-input').checked;
  const status = row.querySelector('.status');
  const overrides = [...row.querySelectorAll('.rule-grid input,.rule-grid select')].filter(input => input.tagName === 'SELECT' ? input.value !== 'inherit' : input.value !== '').length;
  const sources = row.querySelector('.sources-input').value.split(/\r?\n/).filter(line => line.trim()).length;
  row.querySelector('.row-title').textContent = name;
  row.querySelector('.source-count').textContent = sources + ' 个来源';
  row.querySelector('.rule-count').textContent = overrides ? ('已覆盖 ' + overrides + ' 项') : '使用全局设置';
  row.querySelector('.danger').setAttribute('aria-label', '删除分类 ' + name);
  status.className = 'status ' + (enabled ? 'on' : 'off');
  setStatusDot(status, enabled ? '监控中' : '已停用');
}
function setStatusDot(el, text) {
  el.replaceChildren(document.createElement('i'), text);
}
function renumber() {
  const rows = [...document.querySelectorAll('.category-row')];
  rows.forEach((row, i) => {
    row.querySelector('.row-index').textContent = '#' + String(i + 1).padStart(2, '0');
    row.querySelector('.row-title').id = 'category-title-' + i;
    row.setAttribute('aria-labelledby', 'category-title-' + i);
    row.querySelectorAll('[name]').forEach(el => {
      if (el.name !== 'csrf' && el.name !== 'count') el.name = el.name.replace(/_\d+$/, '_' + i);
    });
  });
  document.getElementById('count').value = rows.length;
}
function filterRows() {
  if (!searchInput) return;
  const query = searchInput.value.trim().toLowerCase();
  const rows = [...document.querySelectorAll('.category-row')];
  let visible = 0;
  rows.forEach(row => {
    const values = [...row.querySelectorAll('.name-input,.category-input,.sources-input')].map(input => input.value).join(' ').toLowerCase();
    row.hidden = Boolean(query) && !values.includes(query);
    if (!row.hidden) visible += 1;
  });
  document.getElementById('result-count').textContent = query ? (visible + ' / ' + rows.length + ' 个分类') : (rows.length + ' 个分类');
  const empty = document.getElementById('empty-filter');
  empty.hidden = visible !== 0;
  empty.textContent = rows.length ? '没有匹配的分类，请换一个关键词。' : '还没有分类，点击“新增分类”开始配置。';
  applyShowFilter();
}
function removeRow(button) {
  const row = button.closest('.category-row');
  const name = row.querySelector('.name-input').value.trim() || '未命名分类';
  window.uiConfirm('确认删除“' + name + '”分类配置？保存后才会生效。', { danger: true }).then((ok) => {
    if (!ok) return;
    row.remove(); renumber(); setDirty(); filterRows();
  });
}
function addRow() {
  // M12：行的 DOM 由服务端 `#category-row-tpl` 提供（与已有分类行走的是同一个
  // `_category_row_html()`），这里只 clone + renumber，不再维护第二份模板字符串。
  const host = document.getElementById('rows');
  const tpl = document.getElementById('category-row-tpl');
  if (!host || !tpl) return;
  const row = tpl.content.firstElementChild.cloneNode(true);
  host.appendChild(row);
  renumber(); setDirty(); filterRows();
  row.querySelector('.name-input').focus();
}
function batchToggle(enable) {
  document.querySelectorAll('.category-row .enabled-input').forEach(cb => {
    if (cb.checked !== enable) { cb.checked = enable; updateRowSummary(cb.closest('.category-row')); }
  });
  setDirty(); filterRows();
}
let hideDisabled = false;
function applyShowFilter() {
  document.querySelectorAll('.category-row').forEach(row => {
    if (hideDisabled) { const cb = row.querySelector('.enabled-input'); if (cb && !cb.checked) row.hidden = true; }
  });
}
function toggleShowDisabled() {
  hideDisabled = !hideDisabled;
  document.getElementById('toggle-disabled').textContent = hideDisabled ? '显示停用' : '隐藏停用';
  filterRows(); applyShowFilter();
}
function setMetric(name, value, detail = '', tone = null) {
  const card = document.querySelector('[data-metric="' + name + '"]');
  if (!card) return;
  card.querySelector('strong').textContent = value;
  card.querySelector('small').textContent = detail;
  if (tone !== null) {
    card.classList.remove('good', 'warn', 'danger-card');
    if (tone) card.classList.add(tone);
  }
}
function fillList(id, rows, emptyText, renderRow) {
  const list = document.getElementById(id);
  if (!list) return;
  list.replaceChildren();
  if (!rows.length) {
    const item = document.createElement('li');
    item.className = 'muted';
    item.textContent = emptyText;
    list.append(item);
    return;
  }
  rows.forEach(row => list.append(renderRow(row)));
}
function updateDashboard(data) {
  const systemStatus = document.getElementById('system-status');
  if (!systemStatus) return;
  const healthy = Boolean(data.healthy);
  systemStatus.className = 'status ' + (healthy ? 'on' : 'bad');
  setStatusDot(systemStatus, healthy ? '运行正常' : '需要检查');
  document.getElementById('uptime').textContent = '↻ 已运行 ' + (data.uptime || '-');
  const count = (value, unit) => Number(value || 0).toLocaleString('zh-CN') + ' ' + unit;
  setMetric('telegram', data.telegram_connected ? '已连接' : '重连中', '', data.telegram_connected ? 'good' : 'warn');
  setMetric('today_saved', count(data.today_saved, '张'));
  setMetric('today_failed', count(data.today_failed, '条'), '', Number(data.today_failed || 0) ? 'danger-card' : '');
  setMetric('today_duplicate', count(data.today_duplicate, '张'));
  setMetric('today_skipped', count(data.today_skipped, '条'));
  setMetric('total_images', count(data.total_images, '张'));
  setMetric('total_size', data.total_size || '0 B');
  setMetric('monitored_channels', count(data.monitored_channels, '个'));
  setMetric('database_size', data.database_size || '0 B');
  setMetric('database_backups', count(data.database_backups, '份'));
  // 推理设备卡（D3 口径 + Phase 1/3 诊断）：ov-gpu 带型号；未加载但 GPU 已枚举时
  // 显示「核显 GPU 就绪（空闲待机）」，不再误报「尚未加载模型」；OCR 设计固定 CPU。
  const backendText = { 'ov-gpu': '核显 GPU（OpenVINO）', 'ort-cpu': 'CPU（onnxruntime）' };
  const qBackend = data.ai_classify && data.ai_classify.queue ? data.ai_classify.queue.backend : undefined;
  const backend = data.inference_backend || qBackend || '';
  const fbCount = Number(data.inference_fallback_count || 0);
  const gpuReady = !!data.inference_gpu_available;
  const gpuName = data.inference_gpu_name || '';
  const gpuCooldown = Number(data.inference_cooldown_seconds || 0);
  let inferMain, inferDetail, inferTitle;
  if (fbCount > 0) {
    inferMain = backendText[backend] || (backend ? '未知' : '核显 GPU 就绪');
    inferDetail = 'GPU 回退 ' + fbCount + ' 次 · CLIP·NudeNet · OCR：CPU';
    inferTitle = 'GPU 回退 ' + fbCount + ' 次 · CLIP·NudeNet · OCR：CPU（设计固定）'
      + (data.inference_last_fallback ? ('，最近 ' + data.inference_last_fallback) : '')
      + (data.inference_last_error ? ('；最近错误：' + data.inference_last_error) : '')
      + (gpuCooldown > 0 ? ('；冷却剩余 ' + gpuCooldown + ' 秒') : '');
  } else if (!backend && gpuReady) {
    inferMain = '核显 GPU 就绪';
    inferDetail = '空闲待机 · CLIP·NudeNet · OCR：CPU';
    inferTitle = gpuName ? ('核显就绪（' + gpuName + '）· 空闲待机 · CLIP·NudeNet 懒加载后走 OpenVINO GPU · OCR：CPU') : inferDetail;
  } else {
    inferMain = backendText[backend] || (backend ? '未知' : '尚未加载模型');
    inferDetail = (backend === 'ov-gpu' && gpuName) ? gpuName + ' · CLIP·NudeNet · OCR：CPU' : 'CLIP·NudeNet · OCR：CPU（设计固定）';
    inferTitle = (backend === 'ov-gpu' && gpuName) ? ('核显（' + gpuName + '）· CLIP·NudeNet 走 OpenVINO GPU · OCR：CPU（设计固定）') : inferDetail;
  }
  setMetric('inference_backend', inferMain, inferDetail);
  // §5.3.2：重探按钮随回退/冷却状态出现或隐藏（服务端首渲染 + 轮询两侧都管）
  const inferCard = document.querySelector('[data-metric="inference_backend"]');
  if (inferCard) {
    // 复审 P2：诊断细节（最近错误/冷却倒计时）随轮询刷新进 title，不只服务端首渲染。
    const inferSmall = inferCard.querySelector('small');
    if (inferSmall) inferSmall.title = inferTitle;
    let retryBtn = inferCard.querySelector('[data-gpu-retry]');
    // 按钮口径与服务端 dashboard.py 同步：回退/冷却/「GPU 未就绪且当前非 ov-gpu」都可见
    if (fbCount > 0 || gpuCooldown > 0 || (!gpuReady && backend !== 'ov-gpu')) {
      if (!retryBtn) {
        retryBtn = document.createElement('button');
        retryBtn.type = 'button';
        retryBtn.className = 'btn secondary gpu-retry';
        retryBtn.setAttribute('data-gpu-retry', '');
        retryBtn.textContent = '重新探测 GPU';
        inferCard.querySelector('div').append(retryBtn);
      }
      retryBtn.hidden = false;
    } else if (retryBtn) {
      retryBtn.hidden = true;
    }
  }
  const memoryPercent = data.memory_percent === null || data.memory_percent === undefined ? null : Number(data.memory_percent);
  const memoryTone = memoryPercent === null ? '' : memoryPercent >= 90 ? 'danger-card' : memoryPercent >= 80 ? 'warn' : '';
  const memoryDetail = memoryPercent === null ? '' : memoryPercent.toFixed(1) + '%' + (data.memory_limit ? ' / ' + data.memory_limit : '');
  setMetric('memory', data.memory || '不可用', memoryDetail, memoryTone);
  const diskPercent = data.disk_free_percent === null || data.disk_free_percent === undefined ? null : Number(data.disk_free_percent);
  const diskTone = diskPercent === null ? '' : diskPercent <= 8 ? 'danger-card' : diskPercent <= 15 ? 'warn' : '';
  setMetric('disk_free', data.disk_free || '不可用', diskPercent === null ? '' : '剩余 ' + diskPercent.toFixed(1) + '%', diskTone);
  // 复审 P1：计量条随 15s 轮询刷新（--pct 钳位 0-100，空值 0%；磁盘条展示已用占比）
  const clampPct = (v) => Math.max(0, Math.min(100, Number(v) || 0));
  const memoryBar = document.querySelector('[data-metric="memory"] .metric-meter i');
  if (memoryBar) memoryBar.style.setProperty('--pct', clampPct(memoryPercent ?? 0).toFixed(1) + '%');
  const diskBar = document.querySelector('[data-metric="disk_free"] .metric-meter i');
  if (diskBar) diskBar.style.setProperty('--pct', clampPct(diskPercent === null ? 0 : 100 - diskPercent).toFixed(1) + '%');
  const lastImage = data.last_image;
  const lastBox = document.getElementById('last-image');
  lastBox.classList.toggle('muted', !lastImage);
  lastBox.querySelector('span').textContent = lastImage ? [lastImage.time, lastImage.channel, lastImage.path].filter(Boolean).join(' · ') : '尚无入库图片';
  const statsBody = document.getElementById('category-stats');
  const categoryRows = Array.isArray(data.category_rows) ? data.category_rows : [];
  if (statsBody) {
    statsBody.replaceChildren();
    if (!categoryRows.length) {
      const row = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 3; cell.className = 'muted'; cell.textContent = '暂无入库图片';
      row.append(cell); statsBody.append(row);
    } else {
      categoryRows.forEach(item => {
        const row = document.createElement('tr');
        [item.category || '', count(item.count, ''), item.size || '0 B'].forEach(value => {
          const cell = document.createElement('td'); cell.textContent = value.trim(); row.append(cell);
        });
        statsBody.append(row);
      });
    }
  }
  const categoryCounts = new Map(categoryRows.map(item => [String(item.category), Number(item.count || 0)]));
  document.querySelectorAll('.category-row').forEach(row => {
    const category = row.querySelector('.category-input').value;
    row.querySelector('.count').textContent = count(categoryCounts.get(category), '张');
  });
  fillList('recent-errors', Array.isArray(data.recent_errors) ? data.recent_errors : [], '最近没有错误', item => {
    const row = document.createElement('li');
    const code = document.createElement('code'); code.textContent = item.time || '';
    const small = document.createElement('small'); small.textContent = '频道 ' + (item.channel_key || '') + ' / 消息 ' + (item.message_id || '');
    row.append(code, document.createTextNode(' · ' + (item.reason || '未知错误')), small);
    return row;
  });
  const statusLabels = {error:['失败','err'], skipped:['跳过','skip'], duplicate:['重复','dup']};
  fillList('recent-events', Array.isArray(data.recent_events) ? data.recent_events : [], '暂无处理记录', item => {
    const row = document.createElement('li');
    row.className = 'ev-' + ((statusLabels[item.status] || ['其他','oth'])[1]);
    const code = document.createElement('code'); code.textContent = item.time || '';
    const badge = document.createElement('span'); badge.className = 'ev-badge'; badge.textContent = (statusLabels[item.status] || ['其他'])[0];
    const small = document.createElement('small'); small.textContent = '频道 ' + (item.channel_key || '') + ' / 消息 ' + (item.message_id || '');
    row.append(code, badge, document.createTextNode(' ' + (item.reason || '')), small);
    return row;
  });
  const healthBody = document.getElementById('channel-health');
  if (healthBody) {
    healthBody.replaceChildren();
    const healthRows = Array.isArray(data.channel_health) ? data.channel_health : [];
    if (!healthRows.length) {
      const tr = document.createElement('tr');
      const td = document.createElement('td'); td.colSpan = 3; td.className = 'muted'; td.textContent = '暂无频道数据';
      tr.append(td); healthBody.append(tr);
    } else {
      healthRows.forEach(item => {
        const tr = document.createElement('tr');
        tr.className = 'h-' + (item.status || 'ok');
        const nameTd = document.createElement('td');
        const dot = document.createElement('span'); dot.className = 'health-dot ' + (item.status === 'down' ? 'down' : (item.status === 'ok' ? 'ok' : 'warn'));
        nameTd.append(dot, document.createTextNode(' ' + (item.channel || '未知频道')));
        tr.append(nameTd);
        const statusTd = document.createElement('td'); statusTd.textContent = item.status_text || ''; tr.append(statusTd);
        const todayTd = document.createElement('td'); todayTd.className = 'num'; todayTd.textContent = count(item.today_count || 0, '张'); tr.append(todayTd);
        healthBody.append(tr);
      });
    }
  }
  const jobStates = {running:'执行中', ok:'已完成', error:'失败', cancelled:'已取消'};
  fillList('background-jobs', Array.isArray(data.background_jobs) ? data.background_jobs : [], '暂无手动后台任务', item => {
    const row = document.createElement('li');
    row.className = 'job-item job-' + (item.state || '');
    const head = document.createElement('div'); head.className = 'job-head';
    const title = document.createElement('b'); title.textContent = item.label || '后台任务';
    const badge = document.createElement('span'); badge.className = 'job-badge'; badge.textContent = jobStates[item.state] || '未知';
    head.append(title, badge);
    row.append(head);
    const detail = item.detail || '';
    const m = detail.match(/已处理\s*(\d+)\s*\/\s*(\d+)/);
    if (m) {
      const done = parseInt(m[1], 10), total = parseInt(m[2], 10);
      const pct = total > 0 ? Math.min(100, Math.round(done / total * 100)) : 0;
      const bar = document.createElement('div'); bar.className = 'job-progress';
      const track = document.createElement('div'); track.className = 'job-bar';
      const fill = document.createElement('i'); fill.style.setProperty('--pct', pct + '%');
      const pctLabel = document.createElement('span'); pctLabel.className = 'job-pct'; pctLabel.textContent = pct + '%';
      track.append(fill);
      bar.append(track, pctLabel);
      row.append(bar);
    }
    const small = document.createElement('small'); small.textContent = (item.time || '') + ' · ' + detail;
    row.append(small);
    return row;
  });
}
function bindCardClicks() {
  const map = {'today_failed':'#recent-errors','today_duplicate':'#recent-errors','today_skipped':'#recent-errors','monitored_channels':'/admin/categories','total_images':'/gallery','total_size':'/gallery','database_size':'/admin/export','database_backups':'/admin/export'};
  document.querySelectorAll('.cards article[data-metric]').forEach(card => {
    const t = map[card.dataset.metric];
    if (!t) return;
    card.tabIndex = 0; card.classList.add('clickable'); card.setAttribute('role','button');
    function go() {
      if (t.charAt(0) === '/') { location.href = t; return; }
      const el = document.querySelector(t);
      if (el) { el.scrollIntoView({behavior:'smooth', block:'start'}); el.classList.add('flash-target'); setTimeout(() => el.classList.remove('flash-target'), 1600); }
    }
    card.addEventListener('click', go);
    card.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
  });
}
bindCardClicks();
// Phase 3 §5.3.2 + 复审 P1：「重新探测 GPU」委托收敛到 ui-http.js 的共享助手
// （AI 分类页不加载 admin.js，监听必须两页同源）；概览页成功后刷新状态快照。
tgBindGpuRetry(async () => { await refreshStatus(true); });
const refreshButton = document.getElementById('refresh-status');
const refreshLabel = document.getElementById('refresh-label');
const refreshInterval = 15000;
let refreshTimer = null;
let refreshNextAt = 0;
let refreshFailures = 0;
let refreshState = 'idle';
function scheduleRefresh(delay = refreshInterval) {
  if (!refreshButton) return;
  clearTimeout(refreshTimer);
  refreshNextAt = Date.now() + delay;
  refreshTimer = setTimeout(() => refreshStatus(false), delay);
}
function updateRefreshLabel() {
  if (!refreshButton || refreshState === 'loading') return;
  if (dirty) { refreshLabel.textContent = '编辑中暂停'; return; }
  if (document.hidden) { refreshLabel.textContent = '后台暂停'; return; }
  const seconds = Math.max(0, Math.ceil((refreshNextAt - Date.now()) / 1000));
  refreshLabel.textContent = refreshState === 'failed' ? ('失败，' + seconds + ' 秒后重试') : (seconds + ' 秒后刷新');
}
async function refreshStatus(manual = false) {
  if (!refreshButton || refreshState === 'loading') return;
  if (!manual && (dirty || document.hidden)) { scheduleRefresh(5000); updateRefreshLabel(); return; }
  refreshState = 'loading';
  refreshButton.classList.remove('failed');
  refreshButton.classList.add('loading');
  refreshLabel.textContent = '刷新中';
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch('/api/status', {headers:{Accept:'application/json'}, credentials:'same-origin', cache:'no-store', signal:controller.signal});
    if (response.status === 401) {
      location.assign('/admin/login?expired=1');
      return;
    }
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const data = await response.json();
    if (!data || typeof data !== 'object') throw new Error('Invalid status payload');
    updateDashboard(data);
    refreshFailures = 0;
    refreshState = 'idle';
    scheduleRefresh();
  } catch (_) {
    refreshFailures += 1;
    refreshState = 'failed';
    refreshButton.classList.add('failed');
    scheduleRefresh(Math.min(30000, 5000 * Math.pow(2, Math.min(refreshFailures, 3))));
  } finally {
    clearTimeout(timeout);
    refreshButton.classList.remove('loading');
    updateRefreshLabel();
  }
}
if (form && searchInput) {
form.addEventListener('input', event => {
  setDirty();
  const row = event.target.closest('.category-row');
  if (row) updateRowSummary(row);
  if (searchInput.value) filterRows();
});
form.addEventListener('change', event => {
  setDirty();
  const row = event.target.closest('.category-row');
  if (row) updateRowSummary(row);
});
form.addEventListener('submit', () => { renumber(); setDirty(false); });
searchInput.addEventListener('input', filterRows);
}

window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
if (refreshButton) {
  refreshButton.addEventListener('click', () => refreshStatus(true));
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !dirty) refreshStatus(true);
    else updateRefreshLabel();
  });
  setInterval(updateRefreshLabel, 1000);
  scheduleRefresh();
  updateRefreshLabel();
}
// 主题切换由全局 ui-theme.js 统一处理（避免双绑定）。
filterRows();

// 分类按钮通过事件委派接线，避免依赖 CSP 会拦截的内联 onclick。
document.addEventListener('click', function(e){
  var btn = e.target && e.target.closest ? e.target.closest('[data-tg-admin-action]') : null;
  if (!btn) return;
  switch (btn.getAttribute('data-tg-admin-action')) {
    case 'remove-row': removeRow(btn); break;
    case 'open-channel-picker': openChannelPicker(btn); break;
    case 'batch-enable': batchToggle(true); break;
    case 'batch-disable': batchToggle(false); break;
    case 'toggle-disabled': toggleShowDisabled(); break;
    case 'add-row': addRow(); break;
  }
});

document.addEventListener('click', function(e){
  var t = e.target;
  var btn = t && t.closest ? t.closest('.copy-btn') : null;
  if (!btn) return;
  var text = btn.getAttribute('data-copy') || '';
  if (!text) return;
  function fallback(txt){
    var ta = document.createElement('textarea');
    ta.value = txt; ta.style.position='fixed'; ta.style.opacity='0';
    document.body.appendChild(ta); ta.select();
    try{ document.execCommand('copy'); }catch(_){}
    document.body.removeChild(ta);
  }
  function done(){
    btn.classList.add('copied'); btn.textContent = '已复制';
    setTimeout(function(){ btn.classList.remove('copied'); btn.textContent = '复制'; }, 1200);
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done, function(){ fallback(text); done(); });
  } else { fallback(text); done(); }
});

/* ── 从我的频道/群选择（分类配置·频道来源） ── */
let PICKER_DATA = [];
let PICKER_FILTER = '';
function closePicker() {
  const o = document.getElementById('picker-overlay');
  if (o) {
    o.hidden = true; o._input = null;
    if (o._trap) { o._trap(); o._trap = null; }
    const rf = o._returnFocus;
    if (rf && document.contains(rf)) { try { rf.focus(); } catch (_) {} }
    o._returnFocus = null;
  }
  document.body.classList.remove('picker-open');
}
function channelLabel(ch) {
  const parts = [];
  if (ch.members) parts.push(ch.members.toLocaleString('zh-CN') + ' 成员');
  return parts.join(' · ');
}
function channelTypeText(t) {
  return { channel: '频道', supergroup: '超级群', group: '群组', bot: '机器人', user: '私聊' }[t] || t || '频道';
}
function lineMatchesChannel(line, ch) {
  if (!line) return false;
  if (ch.ref && ch.ref !== '@' && line.indexOf(ch.ref) !== -1) return true;
  if (ch.id && line.indexOf(String(ch.id)) !== -1) return true;
  return false;
}
function pickerEmpty(text) {
  const box = document.createElement('div');
  box.className = 'picker-empty';
  box.textContent = text;
  return box;
}
function renderPickerList() {
  const o = document.getElementById('picker-overlay');
  const list = o.querySelector('.picker-list');
  const count = o.querySelector('.picker-count');
  const q = (o.querySelector('.picker-search').value || '').trim().toLowerCase();
  const filtered = PICKER_DATA.filter(function (ch) {
    if (!q) return true;
    return (ch.title || '').toLowerCase().indexOf(q) !== -1 ||
           (ch.ref || '').toLowerCase().indexOf(q) !== -1 ||
           (ch.username || '').toLowerCase().indexOf(q) !== -1;
  });
  const input = o._input;
  const existing = input ? (input.value || '').split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean) : [];
  const selected = new Set();
  existing.forEach(function (line) {
    PICKER_DATA.forEach(function (ch) { if (lineMatchesChannel(line, ch)) selected.add(ch.ref); });
  });
  list.innerHTML = '';
  if (!PICKER_DATA.length) {
    list.replaceChildren(pickerEmpty('未获取到频道/群列表（Telegram 连接或账号会话异常），可手动输入。'));
    count.textContent = '0 个频道';
    return;
  }
  if (!filtered.length) {
    list.replaceChildren(pickerEmpty('没有匹配「' + q + '」的频道。'));
    count.textContent = PICKER_DATA.length + ' 个频道';
    return;
  }
  filtered.forEach(function (ch) {
    const label = document.createElement('label');
    label.className = 'picker-item';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.dataset.ref = ch.ref || '';
    cb.checked = selected.has(ch.ref);
    const info = document.createElement('span');
    info.className = 'picker-info';
    const name = document.createElement('b');
    name.textContent = ch.title || ch.ref || String(ch.id || '');
    const meta = document.createElement('small');
    meta.textContent = (ch.ref || '') + (ch.ref ? ' · ' : '') + channelTypeText(ch.type) + (channelLabel(ch) ? ' · ' + channelLabel(ch) : '');
    info.appendChild(name); info.appendChild(meta);
    label.appendChild(cb); label.appendChild(info);
    list.appendChild(label);
  });
  count.textContent = PICKER_DATA.length + ' 个频道 / 已选 ' + filtered.filter(function (ch) { return selected.has(ch.ref); }).length;
}
function filterPicker() { renderPickerList(); }
function loadPicker(refresh) {
  const o = document.getElementById('picker-overlay');
  const list = o.querySelector('.picker-list');
  const count = o.querySelector('.picker-count');
  list.replaceChildren(pickerEmpty('加载中…'));
  count.textContent = '';
  const url = '/admin/api/account-channels' + (refresh ? '?refresh=1' : '');
  fetch(url, { headers: { 'X-Requested-With': 'fetch' }, credentials: 'same-origin', signal: AbortSignal.timeout(12000) })
    .then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    })
    .then(function (data) {
      if (data && Array.isArray(data)) { PICKER_DATA = data; }
      else { PICKER_DATA = []; }
      renderPickerList();
    })
    .catch(function (err) {
      PICKER_DATA = [];
      list.replaceChildren(pickerEmpty('获取频道列表失败：' + String(err && err.message || err) + '，可手动输入。'));
      count.textContent = '0 个频道';
    });
}
function applyPicker() {
  const o = document.getElementById('picker-overlay');
  const input = o._input;
  if (!input) { closePicker(); return; }
  const checked = [];
  o.querySelectorAll('.picker-item input:checked').forEach(function (cb) {
    if (cb.dataset.ref) checked.push(cb.dataset.ref);
  });
  const originals = (input.value || '').split(/\r?\n/).map(function (s) { return s.trim(); }).filter(Boolean);
  const keep = originals.filter(function (line) {
    return !PICKER_DATA.some(function (ch) { return lineMatchesChannel(line, ch); });
  });
  const merged = keep.slice();
  checked.forEach(function (ref) { if (merged.indexOf(ref) === -1) merged.push(ref); });
  input.value = merged.join('\n');
  try { input.dispatchEvent(new Event('input', { bubbles: true })); } catch (_) {}
  closePicker();
}
function openChannelPicker(btn) {
  const row = btn.closest('.category-row');
  const input = row ? row.querySelector('.sources-input') : null;
  let o = document.getElementById('picker-overlay');
  if (!o) {
    o = document.createElement('div');
    o.id = 'picker-overlay';
    o.className = 'picker-overlay';
    o.hidden = true;
    o.innerHTML = '<div class="picker-panel" role="dialog" aria-modal="true" aria-label="选择频道来源">' +
      '<div class="picker-head"><h3>从我的频道 / 群选择</h3><div class="picker-tools"><input class="picker-search" type="search" placeholder="搜索名称或用户名…" aria-label="搜索频道"><button type="button" class="picker-refresh" title="重新从 Telegram 拉取">刷新列表</button><button type="button" class="picker-close" aria-label="关闭">×</button></div></div>' +
      '<div class="picker-count" data-role="count"></div>' +
      '<div class="picker-list"></div>' +
      '<div class="picker-foot"><span class="picker-hint">勾选要设为频道来源的频道/群，可多选</span><span class="picker-btns"><button type="button" class="picker-cancel">取消</button><button type="button" class="picker-ok primary">确定</button></span></div></div>';
    document.body.appendChild(o);
    o.addEventListener('click', function (e) { if (e.target === o) closePicker(); });
    o.querySelector('.picker-close').addEventListener('click', closePicker);
    o.querySelector('.picker-cancel').addEventListener('click', closePicker);
    o.querySelector('.picker-refresh').addEventListener('click', function () { loadPicker(true); });
    o.querySelector('.picker-search').addEventListener('input', filterPicker);
    o.querySelector('.picker-ok').addEventListener('click', applyPicker);
  }
  o._input = input;
  o._returnFocus = document.activeElement;
  o.hidden = false;
  o._trap = window.uiTrapFocus(o.querySelector('.picker-panel'), { restore: false });
  o.querySelector('.picker-search').value = '';
  document.body.classList.add('picker-open');
  if (!PICKER_DATA.length) loadPicker(false);
  else renderPickerList();
  o.querySelector('.picker-search').focus();
}
document.addEventListener('keydown', function (e) {
  const o = document.getElementById('picker-overlay');
  if (!o || o.hidden) return;
  if (e.key === 'Escape') { e.stopPropagation(); closePicker(); }
});

// API 页密钥输入的原生校验气泡（M36 字段级错误）：以前是 render_api_page 的 6 行内联
// <script>，API 页本就加载 admin.js，没必要再多一个请求。
(function bindApiKeyValidation() {
  const input = document.getElementById('api-key-input');
  const err = document.getElementById('err-api-key');
  if (!input || !err) return;
  const set = (message) => {
    err.textContent = message || '';
    if (message) {
      input.setAttribute('aria-invalid', 'true');
      input.setAttribute('aria-describedby', 'err-api-key');
    } else {
      input.removeAttribute('aria-invalid');
      input.removeAttribute('aria-describedby');
    }
  };
  input.addEventListener('invalid', () => set(input.validationMessage));
  input.addEventListener('input', () => set(''));
})();

})();
