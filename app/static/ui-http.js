/* ============================================================
   ui-http.js · 全站共享 fetch 封装与轮询治理
   ------------------------------------------------------------
   window.tgFetch(url, opts)
     - 同源凭证；默认 15s 超时（opts.timeout 可改，0 表示不限）
     - 非 2xx 抛带 .status 的 Error（消息为中文，可直接展示）
     - 401：opts.admin 为真时跳转 /admin/login?expired=1；或调用 opts.onUnauthorized(response)
     - opts.raw=true 返回 text；否则按 content-type 自动 json/text
     - opts.csrfToken 自动放入 X-CSRF-Token 头
   window.tgPolling(fn, ms, opts)
     - 文档隐藏时暂停、可见时恢复；fn 抛 401 即停止
     - 连续失败计数经 opts.onError(err, failures) 回调；恢复时 opts.onRecovered()
     - 返回 { stop(), restart() }
   只依赖浏览器原生 API；无外部依赖。
   ============================================================ */
(function () {
  'use strict';

  var LOGIN_URL = '/admin/login?expired=1';

  function httpError(message, status) {
    var err = new Error(message);
    err.status = status;
    return err;
  }

  // 非 2xx 时尽量沿用服务端的 detail（登录/复核接口的可操作提示都在那里）
  function httpMessage(status, body) {
    if (status === 401) return '登录已过期，请重新登录';
    var detail = '';
    try {
      var parsed = JSON.parse(body);
      if (parsed && typeof parsed.detail === 'string') detail = parsed.detail;
    } catch (_) { /* HTML 错误页等非 JSON 响应 */ }
    return detail || ('请求失败（HTTP ' + status + '）');
  }

  function tgFetch(url, opts) {
    opts = opts || {};
    var ctl = new AbortController();
    var timeoutMs = opts.timeout == null ? 15000 : opts.timeout;
    var timer = timeoutMs > 0 ? setTimeout(function () { ctl.abort(); }, timeoutMs) : null;

    var init = {
      credentials: 'same-origin',
      method: opts.method || 'GET',
      headers: Object.assign({}, opts.headers || {}),
      signal: ctl.signal
    };
    if (opts.csrfToken) init.headers['X-CSRF-Token'] = opts.csrfToken;
    if (opts.body !== undefined) init.body = opts.body;

    return fetch(url, init).then(function (r) {
      if (r.status === 401) {
        if (typeof opts.onUnauthorized === 'function') {
          opts.onUnauthorized(r);
        } else if (opts.admin) {
          location.assign(LOGIN_URL);
        }
        throw httpError('登录已过期，请重新登录', 401);
      }
      if (!r.ok) {
        return r.text().then(function (body) {
          throw httpError(httpMessage(r.status, body || ''), r.status);
        }, function () {
          throw httpError(httpMessage(r.status, ''), r.status);
        });
      }
      if (opts.raw) return r.text();
      var ct = r.headers.get('content-type') || '';
      return ct.indexOf('json') === -1 ? r.text() : r.json();
    }, function (e) {
      if (e && e.name === 'AbortError') throw httpError('请求超时，请稍后重试', 0);
      throw httpError('网络错误，请检查连接', 0);
    }).finally(function () {
      if (timer) clearTimeout(timer);
    });
  }

  function tgPolling(fn, ms, opts) {
    opts = opts || {};
    var timer = null;
    var stopped = false;
    var failures = 0;

    function tick() {
      if (stopped || document.hidden) return;
      Promise.resolve()
        .then(fn)
        .then(function () {
          var recovered = failures > 0;
          failures = 0;
          if (recovered && typeof opts.onRecovered === 'function') opts.onRecovered();
        })
        .catch(function (e) {
          if (e && e.status === 401) { stop(); return; }
          failures += 1;
          if (typeof opts.onError === 'function') opts.onError(e, failures);
        });
    }

    function start() {
      if (stopped || timer) return;
      timer = setInterval(tick, ms);
      tick();
    }

    function stop() {
      stopped = true;
      if (timer) { clearInterval(timer); timer = null; }
      document.removeEventListener('visibilitychange', onVisibility);
    }

    function onVisibility() {
      if (document.hidden) {
        if (timer) { clearInterval(timer); timer = null; }
      } else {
        start();
      }
    }

    document.addEventListener('visibilitychange', onVisibility);
    start();

    return {
      stop: stop,
      restart: function () { stopped = false; document.addEventListener('visibilitychange', onVisibility); start(); }
    };
  }

  // 复审 P1 修复：「重新探测 GPU」的共享委托（概览页与 AI 分类页两处按钮同源；
  // AI 页 include_admin_js=False，不加载 admin.js，因此监听必须放在两页共有的 ui-http.js）。
  // onSuccess 由各页注入：概览页传 refreshStatus，AI 页传整页刷新。
  var gpuRetryBound = false;

  function tgBindGpuRetry(onSuccess) {
    if (gpuRetryBound) return;
    gpuRetryBound = true;
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest('[data-gpu-retry]');
      if (!btn) return;
      ev.preventDefault();
      btn.disabled = true;
      var original = btn.textContent;
      btn.textContent = '探测中...';
      var csrfInput = document.querySelector('input[name="csrf"]');
      var body = new URLSearchParams();
      if (csrfInput) body.set('csrf', csrfInput.value);
      tgFetch('/admin/gpu/retry', {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest' },
        body: body.toString(),
        admin: true
      }).then(function () {
        btn.textContent = original;
        btn.disabled = false;
        if (typeof onSuccess === 'function') onSuccess();
      }, function () {
        btn.textContent = '重探失败';
        setTimeout(function () { btn.textContent = original; btn.disabled = false; }, 3000);
      });
    });
  }

  window.tgFetch = tgFetch;
  window.tgPolling = tgPolling;
  window.tgBindGpuRetry = tgBindGpuRetry;
})();
