/* ============================================================
   ui-theme.js · 全站主题切换的唯一权威（M10）
   ------------------------------------------------------------
   历史上同样的切换逻辑散落 7 份（admin.py / admin_web.py / gallery /
   index / login / similar / trash），按钮 id 还有 theme-toggle 与
   themeToggle 两套。本文件统一承接：解析存档或系统偏好、写
   data-theme、接管页内按钮、跟随系统偏好变化。
   约定：`tg-theme` 的读写只允许出现在本文件
   （护栏 tests/test_ui_theme_single.py），页面不再需要内联引导脚本。
   ------------------------------------------------------------
   引入方式：放在 <head> 内 <link rel="stylesheet"> 之前同步执行，
   首帧即目标主题，不会先闪深色。按钮在 DOMContentLoaded 后接管。
   theme-color 由页面上的双值 <meta name="theme-color" media=…> 声明，
   浏览器原生跟随 data-theme 之外的系统设置，故本文件不做 JS 同步。
   ============================================================ */
(function () {
  'use strict';

  var KEY = 'tg-theme';
  var GLYPH = { dark: '☀', light: '🌙' };
  var LABEL = { dark: '浅色模式', light: '深色模式' };
  var root = document.documentElement;

  function storedTheme() {
    try {
      var value = localStorage.getItem(KEY);
      return value === 'light' || value === 'dark' ? value : null;
    } catch (_) {
      return null;
    }
  }

  function systemTheme() {
    try {
      return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    } catch (_) {
      return 'dark';
    }
  }

  // 兼容四种按钮结构：.theme-icon / span[aria-hidden] / 纯文本 / 只有 .theme-label
  function paintButton(btn, theme) {
    if (!btn) return;
    var icon = btn.querySelector('.theme-icon') || btn.querySelector('span[aria-hidden]');
    if (icon) icon.textContent = GLYPH[theme];
    else if (!btn.firstElementChild) btn.textContent = GLYPH[theme];
    var label = btn.querySelector('.theme-label');
    if (label) label.textContent = LABEL[theme];
    btn.setAttribute('aria-pressed', String(theme === 'dark'));
  }

  function button() {
    return document.getElementById('theme-toggle') || document.getElementById('themeToggle');
  }

  function apply(theme) {
    root.dataset.theme = theme;
    paintButton(button(), theme);
  }

  function toggle() {
    var next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem(KEY, next); } catch (_) {}
    apply(next);
  }

  apply(storedTheme() || systemTheme());

  // head 里同步执行时按钮尚未解析：DOM 就绪后补一次图标/aria-pressed，
  // 否则存档主题下的首屏图标仍是 HTML 里写死的 🌙。
  // 用事件委托而非给按钮挂 listener：控制台是 SPA，顶栏按钮在路由切换后才渲染出来，
  // 登录页的按钮被卸载、新按钮是新 DOM 节点；委托在 document 上，任何时刻出现的
  // #theme-toggle / #themeToggle 都生效，且只挂一次、不会重复绑定。
  var wired = false;
  function onDocClick(event) {
    var target = event.target;
    var btn = target && target.closest ? target.closest('#theme-toggle, #themeToggle') : null;
    if (!btn) return;
    toggle();
  }
  function wire() {
    if (wired) return;
    wired = true;
    document.addEventListener('click', onDocClick);
    paintButton(button(), root.dataset.theme);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
  // 按钮晚于 DCL 出现（SPA 挂载）时，图标/aria-pressed 等它出现再补一次。
  if (typeof MutationObserver === 'function' && !button()) {
    var observer = new MutationObserver(function () {
      if (button()) {
        observer.disconnect();
        paintButton(button(), root.dataset.theme);
      }
    });
    observer.observe(document.documentElement || document, { childList: true, subtree: true });
  }

  // 未显式选择过主题时才跟随系统变化
  try {
    var mq = window.matchMedia('(prefers-color-scheme: light)');
    var follow = function () { if (storedTheme() === null) apply(mq.matches ? 'light' : 'dark'); };
    if (mq.addEventListener) mq.addEventListener('change', follow);
    else if (mq.addListener) mq.addListener(follow);
  } catch (_) {}
})();
