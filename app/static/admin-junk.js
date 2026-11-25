// 图库检测页（/admin/junk）专用脚本：批量勾选计数、扫描进度轮询、相似检测状态、大图灯箱。
//
// M11：以前这三段是 admin.py 里的页内 <script>，`grid/btn/selAll/running/pollTimer`
// 全部落在 window 上，而且整段写在 f-string 里——每一对 JS 花括号都要写成 `{{ }}`，
// 少写一层就是「整页 500」（test_admin_page_routes.py 记着 2026-11-22 那次事故）。
// 现在外移成静态文件：花括号恢复正常，服务端只需要投一个 data-running。
(function () {

    // 全选 / 批量删除计数
    var grid = document.getElementById('junk-grid');
    var btn = document.getElementById('junk-delete-btn');
    var selAll = document.getElementById('junk-select-all');
    function updateCount() {
      var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
      var n = 0;
      for (var i = 0; i < boxes.length; i++) { if (boxes[i].checked) n++; }
      if (btn) { btn.textContent = '移入回收站（' + n + '）'; btn.disabled = n === 0; }
      if (selAll) selAll.textContent = (boxes.length > 0 && n === boxes.length) ? '取消全选' : '全选';
    }
    function toggleAll() {
      var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
      var allChecked = true;
      for (var i = 0; i < boxes.length; i++) { if (!boxes[i].checked) { allChecked = false; break; } }
      for (var j = 0; j < boxes.length; j++) { boxes[j].checked = !allChecked; }
      updateCount();
    }
    if (selAll) selAll.addEventListener('click', toggleAll);
    if (grid) grid.addEventListener('change', updateCount);
    updateCount();

    // ── AJAX 局部刷新：扫描中不再整页刷新，只更新进度 + 列表，勾选不丢失 ──
    var progressEl = document.getElementById('junk-progress');
    // 扫描是否在跑由服务端用 data-running 投递（原来这里是 f-string 插值）。
    var running = progressEl ? progressEl.dataset.running === 'true' : false;
    var logBody = document.getElementById('junk-log-body');
    var logNote = document.getElementById('junk-log-note');
    var scanBtn = document.getElementById('junk-scan-btn');
    var stopBtn = document.getElementById('junk-stop-btn');
    var poller = null;

    function escHtml(s) {
      var d = document.createElement('div');
      d.textContent = (s == null) ? '' : String(s);
      return d.innerHTML;
    }

    function buildJunkCard(it) {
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
      var reasonMap = {dense_text:'密集文字（疑似聊天截屏）',large_text_area:'大字面积（疑似文字广告）',flat_ui_text:'界面扁平+文字（疑似截图/广告）'};
      var reasonTxt = it.reason ? (reasonMap[it.reason] || '') : '';
      meta.textContent = '文字框 ' + it.boxes + ' · 面积占比 ' + (it.ratio * 100).toFixed(1) + '%' + (reasonTxt ? ' · ' + reasonTxt : '');
      var tx = document.createElement('div');
      tx.className = 'junk-text';
      tx.textContent = (it.texts && it.texts.length) ? it.texts.join(' | ') : '—';
      info.append(code, meta, tx);
      d.append(lab, info);
      return d;
    }

    function setRunning(r) {
      running = r;
      if (scanBtn) { scanBtn.disabled = r; scanBtn.textContent = r ? '扫描中…' : '重新扫描全库'; }
      if (stopBtn) stopBtn.disabled = !r;
      if (r && !poller) poller = tgPolling(poll, 4000, { onError: pollFailed });
      else if (!r && poller) { poller.stop(); poller = null; }
    }

    function updateProgress(d) {
      if (!progressEl) return;
      var pct = d.pct || 0;
      var st = d.error ? '扫描失败' : (d.running ? '扫描中' : (d.cancelled ? '已停止' : (d.finished ? '已完成' : '未开始')));
      var errorBox = document.getElementById('junk-scan-error');
      if (errorBox) { errorBox.hidden = !d.error; errorBox.textContent = d.error || ''; }
      var vals = progressEl.querySelectorAll('.prog-val');
      if (vals[0]) vals[0].textContent = d.scanned + ' / ' + d.total + '（' + pct + '%）';
      var fill = progressEl.querySelector('.ui-progress > i');
      if (fill) fill.style.setProperty('--pct', pct + '%');
      if (vals[1]) vals[1].textContent = st;
      if (vals[2]) {
        vals[2].replaceChildren();
        var pendingNum = document.createElement('b');
        pendingNum.textContent = d.pending_count;
        vals[2].append(pendingNum, ' 张待确认 · 已归档 ' + (d.kept_count || 0) + ' 张 · 已删除 ' + d.deleted_count + ' 张 · 待扫新图 ' + (d.unscanned || 0));
      }
      var completeBtn = document.getElementById('junk-complete-btn');
      if (completeBtn) {
        completeBtn.disabled = !!d.running || d.pending_count === 0;
        completeBtn.textContent = '完成本轮（' + d.pending_count + '）';
      }
    }

    function refreshList(d) {
      if (!grid) return;
      var existing = {};
      var cards = grid.querySelectorAll('.junk-card');
      for (var i = 0; i < cards.length; i++) {
        var ccb = cards[i].querySelector('input.junk-check');
        if (ccb) existing[ccb.value] = true;
      }
      var added = false;
      var items = d.items || [];
      for (var j = 0; j < items.length; j++) {
        if (!existing[String(items[j].id)]) {
          grid.appendChild(buildJunkCard(items[j]));
          existing[String(items[j].id)] = true;
          added = true;
        }
      }
      if (items.length === 0) {
        grid.innerHTML = '<p class="empty-note">还没有疑似垃圾图。点击「重新扫描全库」对全库图片做 OCR 文字检测，识别聊天截屏 / 文字广告。</p>';
      }
      if (logBody) {
        var shown = d.log || [];
        var rows = shown.map(function (l) { return '<tr><td>' + escHtml(l) + '</td></tr>'; }).join('');
        logBody.innerHTML = rows || '<tr><td class="empty-note">还没有删除记录</td></tr>';
        if (logNote) {
          var total = typeof d.log_total === 'number' ? d.log_total : shown.length;
          logNote.textContent = total > shown.length
            ? '仅显示最近 ' + (d.log_limit || shown.length) + ' 条（共 ' + total + ' 条）' : '';
        }
      }
      if (added || items.length === 0) updateCount();
    }

    function poll() {
      return tgFetch('/admin/junk/list', { headers: { 'Accept': 'application/json' } })
        .then(function (d) {
          if (!d || d.error) return;
          setRunning(!!d.running);
          updateProgress(d);
          refreshList(d);
        });
    }

    // 连续失败要在页面说清楚：静默空转会让复核者以为数据是新的
    function pollFailed(err, failures) {
      if (failures < 3) return;
      var box = document.getElementById('junk-scan-error');
      if (box) { box.hidden = false; box.textContent = '扫描状态连续 ' + failures + ' 次读取失败：' + ((err && err.message) || '网络错误'); }
    }

    function getCsrf() {
      return tgFetch('/admin/csrf', { headers: { 'Accept': 'application/json' } })
        .then(function (d) { return (d && d.csrf) ? d.csrf : null; })
        .catch(function () { return null; });
    }

    function bindSubmit(id, action) {
      var f = document.getElementById(id);
      if (!f) return;
      f.addEventListener('submit', function (e) {
        e.preventDefault();
        getCsrf().then(function (tok) {
          var sp = new URLSearchParams(new FormData(f));
          if (tok) sp.set('csrf', tok);
          tgFetch(action, { method: 'POST', body: sp.toString(), headers: { 'X-Requested-With': 'fetch', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' } })
            .then(function (d) { if (d && d.ok) { poll(); } else { uiAlert((d && d.error) || '操作失败'); } })
            .catch(function (e) { uiAlert((e && e.message) || '网络错误'); });
        });
      });
    }
    bindSubmit('junk-scan-form', '/admin/junk/scan');
    bindSubmit('junk-stop-form', '/admin/junk/stop');
    bindSubmit('junk-complete-form', '/admin/junk/complete');

    var delForm = document.getElementById('junk-delete-form');
    if (delForm) {
      delForm.addEventListener('submit', function (e) {
        e.preventDefault();
        var boxes = grid ? grid.querySelectorAll('input.junk-check') : [];
        var ids = [];
        for (var i = 0; i < boxes.length; i++) { if (boxes[i].checked) ids.push(boxes[i].value); }
        if (!ids.length) { uiAlert('未选择任何图片'); return; }
        var sp = new URLSearchParams();
        getCsrf().then(function (tok) {
          sp.set('csrf', tok || '');
          sp.set('ids', ids.join(','));
          tgFetch('/admin/junk/delete', { method: 'POST', body: sp.toString(), headers: { 'X-Requested-With': 'fetch', 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8' } })
            .then(function (d) {
              if (d && d.ok) {
                var rem = {};
                (d.deleted || []).forEach(function (id) { rem[String(id)] = true; });
                var cards = grid ? Array.prototype.slice.call(grid.querySelectorAll('.junk-card')) : [];
                cards.forEach(function (c) {
                  var ccb = c.querySelector('input.junk-check');
                  if (ccb && rem[ccb.value]) c.remove();
                });
                updateCount();
                poll();
              } else {
                uiAlert((d && d.error) || '删除失败');
              }
            })
            .catch(function (e) { uiAlert((e && e.message) || '网络错误'); });
        });
      });
    }

    if (running) { setRunning(true); } else { poll(); }
})();

    (()=>{let busy=false;
    const status=()=>document.getElementById('similar-detection-status');
    async function refresh(){const el=status();try{const d=await tgFetch('/api/status',{timeout:12000,headers:{'Accept':'application/json'}});const info=d.similar_scan||{};const job=(d.background_jobs||[]).find(j=>j.label==='相似图检测');el.textContent=job&&['queued','running','error'].includes(job.state)?job.detail:(info.detail||'尚未扫描');el.style.color='';document.getElementById('similar-detection-time').textContent=info.time||'—';}catch(e){el.textContent='状态刷新失败，稍后自动重试';el.style.color='var(--danger)';}}
    document.querySelectorAll('[data-library-action]').forEach(b=>b.onclick=async()=>{if(busy)return;busy=true;b.disabled=true;try{const c=await tgFetch('/admin/csrf');const d=await tgFetch('/admin/library/action',{method:'POST',body:new URLSearchParams({csrf:c.csrf,action:b.dataset.libraryAction}).toString()});if(!d.ok)throw Error(d.error||'提交失败');status().textContent='已提交，等待后台任务执行';setTimeout(refresh,1000);}catch(e){status().textContent=e.message;}finally{busy=false;b.disabled=false;}});tgPolling(refresh,15000);})();

    (()=>{
    const box=document.createElement('div');
    box.className='junk-lightbox';box.hidden=true;
    box.setAttribute('role','dialog');box.setAttribute('aria-modal','true');box.setAttribute('aria-label','垃圾图大图查看');
    box.innerHTML='<button class="jl-close" type="button" aria-label="关闭">×</button><button class="jl-prev" type="button" aria-label="上一张">‹</button><img alt=""><button class="jl-next" type="button" aria-label="下一张">›</button><p class="jl-cap"></p>';
    document.body.appendChild(box);
    const img=box.querySelector('img'),cap=box.querySelector('.jl-cap');
    let cur=0,srcs=[],trap=null,origin=null;
    function show(i){if(!srcs.length)return;cur=(i+srcs.length)%srcs.length;img.src=srcs[cur].src;img.alt=srcs[cur].alt?('疑似垃圾图：'+srcs[cur].alt):('疑似垃圾图 第 '+(cur+1)+' / '+srcs.length+' 张');box.setAttribute('aria-label','垃圾图大图查看：第 '+(cur+1)+' / '+srcs.length+' 张');cap.textContent=(cur+1)+' / '+srcs.length;box.hidden=false;document.body.style.overflow='hidden';if(!trap)trap=window.uiTrapFocus(box,{restore:false});box.querySelector('.jl-close').focus();}
    function hide(){box.hidden=true;img.src='';img.alt='';document.body.style.overflow='';if(trap){trap();trap=null;}if(origin&&document.contains(origin)){try{origin.focus();}catch(e){}}origin=null;}
    function collect(){srcs=Array.prototype.map.call(document.querySelectorAll('.junk-thumb img'),function(im){return {src:im.src,alt:im.alt||''};});}
    document.addEventListener('click',function(e){
      if(e.target.closest('.junk-lightbox'))return;
      const im=e.target.closest('.junk-thumb img');
      if(!im)return;
      e.preventDefault();collect();
      const wrap=im.closest('.junk-thumb'),check=wrap&&wrap.querySelector('input');
      origin=check&&check.offsetParent?check:im;
      const i=srcs.findIndex(function(o){return o.src===im.src;});show(i<0?0:i);
    });
    box.querySelector('.jl-close').onclick=hide;
    box.querySelector('.jl-prev').onclick=function(){show(cur-1);};
    box.querySelector('.jl-next').onclick=function(){show(cur+1);};
    box.addEventListener('click',function(e){if(e.target===box)hide();});
    document.addEventListener('keydown',function(e){if(box.hidden)return;if(e.key==='Escape')hide();if(e.key==='ArrowLeft')show(cur-1);if(e.key==='ArrowRight')show(cur+1);});
    })();
