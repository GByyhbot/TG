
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
  status.innerHTML = '<i></i>' + (enabled ? '监控中' : '已停用');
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
  const host = document.getElementById('rows');
  const row = document.createElement('section');
  row.className = 'category-row';
  row.innerHTML = `<div class="row-head wide"><div class="row-identity"><span class="row-index" aria-hidden="true">#00</span><div><h3 class="row-title">未命名分类</h3><div class="row-meta"><span class="status on"><i></i>监控中</span><span class="count">0 张</span><span class="source-count">0 个来源</span></div></div></div><button type="button" class="danger" onclick="removeRow(this)">删除</button></div>
    <label class="field"><span>显示名称</span><input class="name-input" name="name_0" maxlength="80" autocomplete="off" required><small>用于控制台与通知显示</small></label>
    <label class="field"><span>存储目录</span><input class="category-input" name="category_0" maxlength="80" autocomplete="off" required><small>图片保存到该分类目录</small></label>
    <label class="switch-field wide"><span><b>启用监控</b><small>关闭后保留配置，但暂停接收新图片</small></span><span class="switch"><input class="enabled-input" type="checkbox" name="enabled_0" value="1" checked><i aria-hidden="true"></i></span></label>
    <label class="field wide"><span>频道来源</span><textarea class="sources-input" name="sources_0" rows="4" placeholder="@channel_name&#10;https://t.me/channel_name&#10;-1001234567890"></textarea><div class="sources-actions"><button type="button" class="picker-btn" onclick="openChannelPicker(this)">从我的频道选择</button></div><small>每行一个 @用户名、t.me 链接或频道 ID</small></label>
    <details class="rules wide"><summary><span class="rule-summary-copy"><b>分类独立规则</b><small>留空则继承全局设置</small></span><span class="rule-count">使用全局设置</span><i class="chevron" aria-hidden="true"></i></summary><div class="rule-grid">
    <label>最小宽度<input type="number" min="0" name="rule_min_width_0" placeholder="继承"></label><label>最小高度<input type="number" min="0" name="rule_min_height_0" placeholder="继承"></label>
    <label>最小体积 KB<input type="number" min="0" name="rule_min_size_kb_0" placeholder="继承"></label><label>最大体积 MB<input type="number" min="0" step="0.1" name="rule_max_size_mb_0" placeholder="继承"></label>
    <label>最大像素数<input type="number" min="0" name="rule_max_pixels_0" placeholder="继承"></label><label>pHash 距离<input type="number" min="0" max="64" name="rule_phash_distance_0" placeholder="继承"></label><label>dHash 距离<input type="number" min="0" max="64" name="rule_dhash_distance_0" placeholder="继承"></label>
    <label>历史补采量<input type="number" min="0" name="rule_history_limit_0" placeholder="继承"></label><label>相似图去重<select name="rule_phash_enabled_0"><option value="inherit">继承全局</option><option value="on">启用</option><option value="off">关闭</option></select></label>
    </div></details>`;
  host.appendChild(row); renumber(); setDirty(); filterRows(); row.querySelector('.name-input').focus();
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
  systemStatus.innerHTML = '<i></i>' + (healthy ? '运行正常' : '需要检查');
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
  // 推理设备卡（D3 口径）：主用 /api/status.inference_backend，缺省回退 AI 队列 backend；OCR 设计固定 CPU
  const backendText = { 'ov-gpu': '核显 GPU（OpenVINO）', 'ort-cpu': 'CPU（onnxruntime）' };
  const qBackend = data.ai_classify && data.ai_classify.queue ? data.ai_classify.queue.backend : undefined;
  const backend = data.inference_backend || qBackend || '';
  setMetric('inference_backend', backendText[backend] || (backend ? '未知' : '尚未加载模型'), 'CLIP·NudeNet · OCR：CPU（设计固定）');
  const memoryPercent = data.memory_percent === null || data.memory_percent === undefined ? null : Number(data.memory_percent);
  const memoryTone = memoryPercent === null ? '' : memoryPercent >= 90 ? 'danger-card' : memoryPercent >= 80 ? 'warn' : '';
  const memoryDetail = memoryPercent === null ? '' : memoryPercent.toFixed(1) + '%' + (data.memory_limit ? ' / ' + data.memory_limit : '');
  setMetric('memory', data.memory || '不可用', memoryDetail, memoryTone);
  const diskPercent = data.disk_free_percent === null || data.disk_free_percent === undefined ? null : Number(data.disk_free_percent);
  const diskTone = diskPercent === null ? '' : diskPercent <= 8 ? 'danger-card' : diskPercent <= 15 ? 'warn' : '';
  setMetric('disk_free', data.disk_free || '不可用', diskPercent === null ? '' : '剩余 ' + diskPercent.toFixed(1) + '%', diskTone);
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
      bar.innerHTML = '<div class="job-bar"><i style="width:' + pct + '%"></i></div><span class="job-pct">' + pct + '%</span>';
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
    document.querySelector('.dashboard')?.classList.remove('stale');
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
// 主题切换由全局 admin-theme.js 统一处理（避免双绑定）。
filterRows();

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
    list.innerHTML = '<div class="picker-empty">未获取到频道/群列表（Telegram 连接或账号会话异常），可手动输入。</div>';
    count.textContent = '0 个频道';
    return;
  }
  if (!filtered.length) {
    list.innerHTML = '<div class="picker-empty">没有匹配「' + q + '」的频道。</div>';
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
  list.innerHTML = '<div class="picker-empty">加载中…</div>';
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
      list.innerHTML = '<div class="picker-empty">获取频道列表失败：' + String(err && err.message || err) + '，可手动输入。</div>';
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
