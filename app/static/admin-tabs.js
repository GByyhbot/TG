// 控制台「AI 设置」页的子页签切换（.ai-tabs / .ai-tab-btn[data-pane] / .ai-pane[data-pane]）。
// 主题切换已统一到 ui-theme.js（M10），本文件只保留页签逻辑，仅当对应 DOM 存在时生效。
(function () {
  'use strict';

  var tabs = document.querySelector('.ai-tabs');
  if (!tabs) return;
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

  // 初始页签：URL hash（#ai-validation 兼容老锚点）；无 hash 时保留服务端标记的默认页签
  var initial = (location.hash || '').replace('#', '');
  if (initial === 'ai-validation') initial = 'validation';
  if (names.indexOf(initial) >= 0) select(initial, false);
})();
