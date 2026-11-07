// 通用管理端脚本：主题切换 + 子 Tab 切换（仅当对应 DOM 存在时生效，无副作用）
(function () {
  'use strict';

  // ---------- 主题切换 ----------
  var tb = document.getElementById('theme-toggle');
  if (tb) {
    function updateThemeButton() {
      var dark = document.documentElement.dataset.theme === 'dark';
      var icon = tb.querySelector('.theme-icon');
      var label = tb.querySelector('.theme-label');
      if (icon) icon.textContent = dark ? '\u2600' : '\uD83C\uDF19';
      if (label) label.textContent = dark ? '浅色模式' : '深色模式';
      tb.setAttribute('aria-pressed', String(dark));
    }
    tb.addEventListener('click', function () {
      var next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('tg-theme', next); } catch (_) {}
      updateThemeButton();
    });
    updateThemeButton();
  }

  // ---------- 子 Tab 切换（.ai-tabs / .ai-tab-btn[data-pane] / .ai-pane[data-pane]） ----------
  var tabs = document.querySelector('.ai-tabs');
  if (tabs) {
    var panes = document.querySelectorAll('.ai-pane');
    var buttons = tabs.querySelectorAll('.ai-tab-btn');
    var names = ['overview', 'labels', 'validation'];
    function select(pane, updateHash) {
      if (names.indexOf(pane) < 0) pane = 'overview';
      for (var i = 0; i < buttons.length; i++) {
        buttons[i].classList.toggle('active', buttons[i].dataset.pane === pane);
        buttons[i].setAttribute('aria-pressed', buttons[i].dataset.pane === pane ? 'true' : 'false');
      }
      for (var j = 0; j < panes.length; j++) {
        panes[j].classList.toggle('active', panes[j].dataset.pane === pane);
      }
      if (updateHash) {
        var h = pane === 'overview' ? '' : pane;
        try { history.replaceState(null, '', window.location.pathname + (h ? '#' + h : '')); } catch (_) {}
      }
    }
    for (var k = 0; k < buttons.length; k++) {
      buttons[k].addEventListener('click', function () { select(this.dataset.pane, true); });
    }
    // 初始 tab：URL hash（#ai-validation 兼容锚点）→ 默认 overview
    var initial = (location.hash || '').replace('#', '');
    if (initial === 'ai-validation') initial = 'validation';
    if (names.indexOf(initial) >= 0) select(initial, false);
  }
})();
