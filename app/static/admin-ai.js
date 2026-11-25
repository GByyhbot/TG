// AI 分类页（/admin/ai-classify）专用脚本：人工复核队列的局部刷新、快捷键、
// 识别反馈与阈值表单绑定。
//
// M11：这段以前内联在 render_ai_classify_page 的 body f-string 里，108 行 JS 的每一对
// 花括号都要写成 `{{ }}`；谁在页内脚本里补一个 `{ danger: true }` 而忘记双层，整页就
// 是 500（test_admin_page_routes.py 记录了 2026-11-22 的 `{danger:true}` 事故）。
// 外移成静态文件后花括号恢复正常，页签切换仍由 admin-tabs.js 负责。
(function () {
  function bindAiValidation() {
    var section = document.getElementById('ai-validation');
    if (!section || section.dataset.bound === '1') return;
    section.dataset.bound = '1';
    var feedbackTimer = null;
    function showError(message) {
      var box = section.querySelector('.validation-feedback');
      if (!box) {
        box = document.createElement('div');
        box.className = 'validation-feedback error';
        box.setAttribute('role', 'alert');
        section.querySelector('.ai-validation-body').before(box);
      }
      box.className = 'validation-feedback error';
      box.textContent = message;
      clearTimeout(feedbackTimer);
      feedbackTimer = setTimeout(function () { box.remove(); }, 5000);
    }
    async function replaceSection(url, options) {
      section.classList.add('is-loading');
      section.setAttribute('aria-busy', 'true');
      try {
        options = options || {};
        options.credentials = 'same-origin';
        options.cache = 'no-store';
        options.headers = Object.assign({'Accept':'text/html','X-TG-Fragment':'ai-validation'}, options.headers || {});
        var response = await fetch(url, options);
        var text = await response.text();
        var template = document.createElement('template');
        template.innerHTML = text.trim();
        var next = template.content.querySelector('#ai-validation');
        if (!next) throw new Error('登录状态或页面已过期，请刷新页面。');
        section.replaceWith(next);
        bindAiValidation();
        return response.ok;
      } catch (error) {
        section.classList.remove('is-loading');
        section.removeAttribute('aria-busy');
        showError(error.message || '网络请求失败，请重试。');
        return false;
      }
    }
    async function postSection(form, submitter) {
      if (section.classList.contains('is-loading')) return false;
      section.classList.add('is-loading');
      section.setAttribute('aria-busy', 'true');
      try {
        var csrfResponse = await fetch('/admin/csrf', {
          headers: {'Accept':'application/json'}, credentials:'same-origin', cache:'no-store'
        });
        if (!csrfResponse.ok) throw new Error('登录状态已过期，请刷新页面。');
        var csrfData = await csrfResponse.json();
        var csrfInput = form.querySelector('input[name="csrf"]');
        if (!csrfInput || !csrfData.csrf) throw new Error('无法获取最新页面令牌，请刷新后重试。');
        csrfInput.value = csrfData.csrf;
        var data = new URLSearchParams();
        new FormData(form).forEach(function (value, key) { data.append(key, String(value)); });
        if (submitter && submitter.name) data.set(submitter.name, submitter.value);
        return replaceSection(form.action, {method:'POST', body:data});
      } catch (error) {
        section.classList.remove('is-loading');
        section.removeAttribute('aria-busy');
        showError(error.message || '网络请求失败，请重试。');
        return false;
      }
    }
    var filter = section.querySelector('#ai-validation-label');
    if (filter) filter.addEventListener('change', function () {
      var label = filter.value;
      var url = '/admin/ai-classify/validation/fragment?label=' + encodeURIComponent(label);
      replaceSection(url).then(function (ok) {
        if (ok) history.replaceState(null, '', '/admin/ai-classify' + (label ? '?label=' + encodeURIComponent(label) : '') + '#ai-validation');
      });
    });
    var reviewForm = section.querySelector('#ai-review-form');
    if (reviewForm) reviewForm.addEventListener('submit', function (event) {
      event.preventDefault();
      var submitter = event.submitter;
      postSection(reviewForm, submitter);
    });
    var skip = section.querySelector('#review-skip');
    if (skip) skip.addEventListener('click', function (event) {
      event.preventDefault();
      replaceSection(skip.dataset.fragmentUrl);
    });
    var generate = section.querySelector('#ai-validation-generate');
    if (generate) generate.addEventListener('submit', function (event) {
      event.preventDefault();
      postSection(generate, event.submitter);
    });
    if (section.dataset.generating === '1') {
      window.setTimeout(function () {
        var label = section.dataset.label || '';
        replaceSection('/admin/ai-classify/validation/fragment?label=' + encodeURIComponent(label));
      }, 2000);
    }
  }
  bindAiValidation();
  document.addEventListener('keydown', function (event) {
    if (event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName)) return;
    // 仅在「人工复核」页签激活时响应，避免在概览/标签页签误提交
    var pane = document.getElementById('ai-validation')?.closest('.ai-pane');
    if (!pane || !pane.classList.contains('active')) return;
    if (document.getElementById('ai-validation')?.classList.contains('is-loading')) return;
    if (event.key === '1') document.getElementById('review-positive')?.click();
    if (event.key === '2') document.getElementById('review-negative')?.click();
    if (event.key.toLowerCase() === 's') document.getElementById('review-skip')?.click();
  });
})();
