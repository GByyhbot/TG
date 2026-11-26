(function () {
  const el = id => document.getElementById(id);
  const grid = el('trash-grid');
  // M17：默认值只是占位，真实页大小由接口的 data.limit 回传（服务端 TRASH_PAGE_SIZE）
  let busy = false, retainDays = 7, pageSize = 60, loaded = 0, total = 0, hasMore = false, observer = null;

  function message(value) { el('message').textContent = value; el('message').className = value ? 'notice' : ''; }
  function text(tag, value) { const n = document.createElement(tag); n.textContent = value; return n; }
  // 仅禁用列表与工具按钮：导航/登出/主题按钮不受提交状态影响
  const actionButtons = () => document.querySelectorAll('#trash-grid button,#purge-all,#reload');

  function fmtBytes(bytes) {
    if (!bytes || bytes <= 0) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let v = bytes, i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return (i === 0 ? v : v.toFixed(2)) + ' ' + units[i];
  }
  function remainLabel(created, retain) {
    const elapsedDays = Math.floor((Date.now() / 1000 - created) / 86400);
    const remain = retain - elapsedDays;
    if (remain <= 0) return '保留期已满，等待自动清理';
    return '剩 ' + remain + ' 天';
  }

  function itemCard(item, info) {
    const card = document.createElement('article');
    card.className = 'trash-item';
    card.dataset.id = item.image_id;
    const fig = document.createElement('figure');
    const img = document.createElement('img');
    img.src = '/admin/similar/image/' + item.image_id;
    img.alt = '回收图片 #' + item.image_id;
    img.loading = 'lazy';
    img.onerror = () => fig.classList.add('img-failed');
    fig.append(img);
    const meta = document.createElement('div');
    meta.className = 'trash-meta';
    const fileName = (info.file_path || '').split('/').pop() || ('#' + item.image_id);
    const name = text('span', fileName);
    name.className = 'name';
    const origin = text('span', '分类：' + (info.category || '—') + ' · 频道：' + (info.channel_title || '—'));
    origin.className = 'row';
    meta.append(name, origin, text('span', '移入时间：' + new Date(item.created * 1000).toLocaleString()));
    const remain = text('span', remainLabel(item.created, retainDays));
    remain.className = 'trash-remain' + (item.created * 1000 <= Date.now() - retainDays * 86400000 ? ' expired' : '');
    const actions = document.createElement('div');
    actions.className = 'trash-item-actions';
    const restoreBtn = text('button', '恢复');
    restoreBtn.onclick = () => submit('restore', [item.image_id], card);
    const purgeBtn = text('button', '彻底删除');
    purgeBtn.className = 'danger-btn';
    purgeBtn.onclick = async () => {
      if (!await uiConfirm('彻底删除 ' + fileName + '（#' + item.image_id + '）？\n回收文件与缩略图将被立即清除，此操作不可恢复。', { danger: true })) return;
      submit('purge', [item.image_id], card);
    };
    actions.append(restoreBtn, purgeBtn);
    card.append(fig, meta, remain, actions);
    return card;
  }

  function renderStats(data) {
    retainDays = data.retain_days || 7;
    pageSize = data.limit || pageSize;
    if (typeof data.total === 'number') total = data.total;
    hasMore = !!data.has_more;
    el('retain-days').textContent = retainDays;
    const space = fmtBytes(data.total_bytes);
    el('trash-stats').innerHTML = '';
    el('trash-stats').append(
      text('b', '当前 ' + total + ' 张'),
      text('span', space ? ' · 占用约 ' + space + '（按记录的文件大小合计）' : (total ? ' · 占用空间暂不可统计' : ''))
    );
    renderMore();
  }

  function renderMore() {
    el('trash-more-box').hidden = !loaded;
    el('trash-more').hidden = !hasMore;
    el('trash-more').disabled = busy;
    el('trash-more-meta').textContent = !total ? ''
      : (loaded < total ? '已显示 ' + loaded + ' / ' + total + ' 张，向下滚动继续加载'
                        : '已加载全部 ' + total + ' 张');
  }

  // 刷新时带上「已经加载了多少」，否则滚到第 5 页删掉一张就掉回第 1 页
  const pageQuery = (offset, limit) => '/admin/trash/list?offset=' + offset + '&limit=' + limit;

  function appendItems(items) {
    items.forEach(item => grid.append(itemCard(item, item.image_id_info || {})));
    loaded += items.length;
  }

  async function load(force) {
    // force=true：提交动作（busy=true）内部调用时仍允许刷新列表与统计
    if (busy && !force) return;
    busy = true; actionButtons().forEach(b => b.disabled = true);
    try {
      const data = await tgFetch(pageQuery(0, Math.max(pageSize, loaded)), { timeout: 15000 });
      renderStats(data);
      grid.replaceChildren();
      loaded = 0;
      if (!data.items.length) {
        const empty = document.createElement('div');
        empty.className = 'ui-empty';
        empty.append(text('div', '🗑'), text('div', '回收站为空'), text('div', '从相似审核移入回收站的图片会出现在这里。'));
        grid.append(empty);
        return;
      }
      appendItems(data.items);
    } catch (e) { message(e.message); }
    finally { dropSkeletons(); busy = false; actionButtons().forEach(b => b.disabled = false); renderMore(); }
  }

  async function loadMore() {
    if (busy || !hasMore) return;
    busy = true; actionButtons().forEach(b => b.disabled = true);
    try {
      const data = await tgFetch(pageQuery(loaded, pageSize), { timeout: 15000 });
      renderStats(data);
      appendItems(data.items);
      // 别的页签清过回收站时 total 会缩水：本页空了就收口，别让观察器空转
      if (!data.items.length) hasMore = false;
    } catch (e) { message(e.message); }
    finally { busy = false; actionButtons().forEach(b => b.disabled = false); renderMore(); }
  }

  // M35：骨架只是首屏占位，无论成功还是失败都要收场，否则会一直「像在读」
  function dropSkeletons() {
    grid.querySelectorAll('.trash-skel').forEach(n => n.remove());
    grid.removeAttribute('aria-busy');
  }

  async function submit(action, ids, card) {
    if (busy || !ids.length) return;
    busy = true; actionButtons().forEach(b => b.disabled = true);
    try {
      const { csrf } = await tgFetch('/admin/csrf', { admin: true });
      const body = new URLSearchParams({ csrf, action });
      ids.forEach(id => body.append('ids', id));
      const result = await tgFetch('/admin/similar/decide', { method: 'POST', body: body.toString(), admin: true });
      if (action === 'purge' && result.purged === 1) {
        if (card) card.remove();
        message('已彻底删除 1 张' + (result.freed_bytes ? '，释放 ' + fmtBytes(result.freed_bytes) : '') + (result.skipped ? '，跳过 ' + result.skipped + ' 张' : ''));
      } else if (result.done && result.done.length) {
        if (card) card.remove();
        message(action === 'restore' ? '已恢复 ' + result.done.length + ' 张' : '操作已保存');
      } else if (result.skipped) {
        message(result.error || ('已跳过 ' + result.skipped + ' 张（任务进行中）'));
      } else {
        message(result.error || '操作失败');
      }
      await load(true);
    } catch (e) { message(e.message); }
    finally { busy = false; actionButtons().forEach(b => b.disabled = false); }
  }

  el('reload').onclick = () => { message(''); load(); };
  el('trash-more').onclick = loadMore;
  // M17：哨兵进入视口即续页；不支持 IntersectionObserver 时上面的按钮仍可用
  if ('IntersectionObserver' in window) {
    observer = new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) loadMore();
    }, { rootMargin: '300px 0px' });
    observer.observe(el('trash-sentinel'));
  }
  el('purge-all').onclick = async () => {
    if (busy) return;
    // 二次确认 ×2：先确认范围，再确认不可恢复
    const stats = el('trash-stats').textContent || '';
    if (!await uiConfirm('清空回收站：' + stats.trim() + '。\n仅彻底删除保留期内的已回收图片，进行中的移动/恢复任务会跳过。确定继续？', { danger: true })) return;
    if (!await uiConfirm('最后确认：彻底删除后无法恢复（哈希记录仍保留以防重复采集）。确定清空？', { danger: true })) return;
    busy = true; actionButtons().forEach(b => b.disabled = true);
    try {
      const { csrf } = await tgFetch('/admin/csrf', { admin: true });
      const result = await tgFetch('/admin/similar/decide', {
        method: 'POST',
        body: new URLSearchParams({ csrf, action: 'purge-all' }).toString(),
        admin: true
      });
      const parts = ['彻底删除 ' + (result.purged || 0) + ' 张'];
      if (result.freed_bytes) parts.push('释放 ' + fmtBytes(result.freed_bytes));
      parts.push('跳过 ' + (result.skipped || 0) + ' 张');
      message(parts.join('，'));
      await load(true);
    } catch (e) { message(e.message); }
    finally { busy = false; actionButtons().forEach(b => b.disabled = false); }
  };
  // 静态页拿不到服务端 token：为登出表单补 CSRF 字段
  (async () => {
    try {
      const { csrf } = await tgFetch('/admin/csrf');
      const f = document.querySelector('.logout-form');
      if (f && !f.querySelector('input[name=csrf]')) {
        const i = document.createElement('input');
        i.type = 'hidden'; i.name = 'csrf'; i.value = csrf;
        f.append(i);
      }
    } catch (_) {}
  })();
  load();
})();
