/* ui-dialog.js · 全站统一弹窗（替代原生 confirm/alert/prompt）
   ------------------------------------------------------------
   Promise 式接口：
     uiAlert(msg)                     → 关闭即 resolve
     uiConfirm(msg, {danger, okText}) → bool（确定 true / 取消·Esc·遮罩 false）
     uiPrompt(msg, def)               → string | null
   表单辅助（服务端 data-* 属性，经事件委派调用，兼容严格 CSP）：
     uiConfirmSubmit(event, msg, {danger})  — form 提交确认
     uiConfirmClick(event, msg, {danger})   — 按钮提交确认
   弹层辅助（供灯箱/选择器等自绘弹层复用）：
     uiTrapFocus(container, {restore}) → release() — Tab 循环 + 背景 main 设 inert
   样式在 ui.css（.ui-dialog-*），令牌靛夜系；Esc/点遮罩 = 取消；
   z-index 1200：高于操作坞(90)/吸顶层(60)，与频道选择器同档。 */
(function () {
  'use strict';
  let root = null, textEl = null, inputEl = null, cancelBtn = null, okBtn = null;
  let activeResolve = null, lastFocus = null, mode = null, activeTrap = null;

  const FOCUSABLE = 'button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])';

  /* H7 焦点陷阱：Tab 在弹层内循环，背景 <main> 设 inert（弹层必须挂在 main 之外）。
     返回 release()：解绑键盘监听、恢复 inert；restore:false 表示调用方自己归还焦点。 */
  window.uiTrapFocus = function (container, opts) {
    opts = opts || {};
    const shell = document.getElementById('main-content') || document.querySelector('main');
    const wasInert = !shell || shell.hasAttribute('inert');
    const lastFocused = document.activeElement;
    function onKey(e) {
      if (e.key !== 'Tab') return;
      const list = Array.prototype.filter.call(container.querySelectorAll(FOCUSABLE),
        el => !el.disabled && el.offsetParent !== null);
      if (!list.length) return;
      const first = list[0], last = list[list.length - 1], active = document.activeElement;
      const outside = !container.contains(active);
      if (e.shiftKey && (active === first || outside)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (active === last || outside)) { e.preventDefault(); first.focus(); }
    }
    container.addEventListener('keydown', onKey);
    if (shell && !wasInert) shell.setAttribute('inert', '');
    let released = false;
    return function release() {
      if (released) return;
      released = true;
      container.removeEventListener('keydown', onKey);
      if (shell && !wasInert) shell.removeAttribute('inert');
      if (opts.restore !== false && lastFocused && document.contains(lastFocused)) {
        try { lastFocused.focus(); } catch (_) { /* 元素可能已移除 */ }
      }
    };
  };

  function ensure() {
    if (root) return;
    root = document.createElement('div');
    root.id = 'ui-dialog-root';
    root.className = 'ui-dialog-mask';
    root.hidden = true;
    root.innerHTML =
      '<div class="ui-dialog-card" role="dialog" aria-modal="true" aria-label="确认对话框">' +
      '<p class="ui-dialog-text"></p>' +
      '<input class="ui-dialog-input" type="text" hidden>' +
      '<div class="ui-dialog-actions">' +
      '<button type="button" class="ui-btn ghost ui-dialog-cancel">取消</button>' +
      '<button type="button" class="ui-btn primary ui-dialog-ok">确定</button>' +
      '</div></div>';
    document.body.appendChild(root);
    textEl = root.querySelector('.ui-dialog-text');
    inputEl = root.querySelector('.ui-dialog-input');
    cancelBtn = root.querySelector('.ui-dialog-cancel');
    okBtn = root.querySelector('.ui-dialog-ok');
    root.addEventListener('click', e => { if (e.target === root) finish(null); });
    cancelBtn.addEventListener('click', () => finish(null));
    okBtn.addEventListener('click', () => finish(mode === 'prompt' ? inputEl.value : true));
    document.addEventListener('keydown', e => {
      if (root.hidden) return;
      if (e.key === 'Escape') { e.stopPropagation(); finish(null); }
      else if (e.key === 'Enter' && mode === 'prompt') { e.preventDefault(); finish(inputEl.value); }
    });
  }

  function finish(value) {
    if (!activeResolve) return;
    const resolve = activeResolve;
    activeResolve = null;
    mode = null;
    root.hidden = true;
    if (activeTrap) { activeTrap(); activeTrap = null; }
    if (lastFocus && document.contains(lastFocus)) { try { lastFocus.focus(); } catch (_) { /* 焦点丢失可忽略 */ } }
    lastFocus = null;
    resolve(value);
  }

  function open(opts) {
    ensure();
    if (activeResolve) finish(null); // 串行：新弹窗顶掉旧窗（按取消结算）
    lastFocus = document.activeElement;
    textEl.textContent = String(opts.text == null ? '' : opts.text);
    if (opts.input !== undefined) { mode = 'prompt'; inputEl.hidden = false; inputEl.value = String(opts.input); }
    else { mode = null; inputEl.hidden = true; }
    okBtn.textContent = opts.okText || '确定';
    okBtn.className = 'ui-btn ui-dialog-ok ' + (opts.danger ? 'danger' : 'primary');
    cancelBtn.hidden = !!opts.hideCancel;
    root.hidden = false;
    if (activeTrap) { activeTrap(); activeTrap = null; }
    activeTrap = window.uiTrapFocus(root.querySelector('.ui-dialog-card'), { restore: false });
    const focusEl = opts.input !== undefined ? inputEl : (opts.hideCancel || opts.defaultFocusOk ? okBtn : cancelBtn);
    setTimeout(() => { try { focusEl.focus(); if (opts.input !== undefined) inputEl.select(); } catch (_) { /* 元素可能已移除 */ } }, 0);
    return new Promise(resolve => { activeResolve = resolve; });
  }

  document.addEventListener('submit', function (event) {
    const form = event.target.closest('[data-ui-confirm-submit]');
    if (!form) return;
    window.uiConfirmSubmit(event, form.getAttribute('data-ui-confirm-submit'),
      {danger: form.hasAttribute('data-ui-danger')});
  });
  document.addEventListener('click', function (event) {
    const button = event.target.closest('[data-ui-confirm]');
    if (!button) return;
    window.uiConfirmClick(event, button.getAttribute('data-ui-confirm'),
      {danger: button.hasAttribute('data-ui-danger')});
  });

  window.uiAlert = function (msg, opts) {
    opts = opts || {};
    return open({ text: msg, okText: opts.okText || '确定', hideCancel: true, defaultFocusOk: true });
  };
  window.uiConfirm = function (msg, opts) {
    opts = opts || {};
    return open({ text: msg, okText: opts.okText || '确定', danger: !!opts.danger }).then(v => v === true);
  };
  window.uiPrompt = function (msg, def) {
    return open({ text: msg, input: def === undefined ? '' : String(def) }).then(v => (typeof v === 'string') ? v : null);
  };
  window.uiConfirmSubmit = function (event, msg, opts) {
    const form = event.target;
    if (!form || form.tagName !== 'FORM') return true;
    if (form._uiConfirmed) { form._uiConfirmed = false; return true; }
    event.preventDefault();
    window.uiConfirm(msg, opts).then(ok => {
      if (!ok) return;
      form._uiConfirmed = true;
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    });
    return false;
  };
  window.uiConfirmClick = function (event, msg, opts) {
    const btn = event.target.closest('button');
    const form = btn && btn.form;
    if (!form) return true;
    event.preventDefault();
    window.uiConfirm(msg, opts).then(ok => {
      if (!ok) return;
      form._uiConfirmed = true;
      if (form.requestSubmit) { try { form.requestSubmit(btn); } catch (_) { form.requestSubmit(); } }
      else form.submit();
    });
    return false;
  };
})();
