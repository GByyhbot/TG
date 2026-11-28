LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><meta name="color-scheme" content="dark light"><title>TG 登录</title>
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
<script src="/ui-theme.js"></script>
<script src="/ui-http.js"></script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<link rel="stylesheet" href="/auth.css"></head>
<body class="tg-auth"><main class="shell ui-auth-shell">
<div class="nav-links"><a href="/gallery">图库浏览</a><a href="/admin">管理</a><a href="/">首页</a><button class="theme-toggle-btn" id="themeToggle" type="button" title="切换主题">🌙</button></div>
<div class="panel">
<div class="brand"><div class="mark">TG</div><div><h1>Telegram 登录</h1><p class="subtitle" id="statusHint">扫码或使用手机号登录</p></div></div>
<div class="tabs" role="tablist" aria-label="登录方式"><button class="tab active" type="button" role="tab" id="tabQr" aria-selected="true" aria-controls="panelQr" data-auth-tab="qr">扫码登录</button><button class="tab" type="button" role="tab" id="tabPhone" aria-selected="false" aria-controls="panelPhone" tabindex="-1" data-auth-tab="phone">手机号登录</button></div>
<div class="tab-content active" role="tabpanel" id="panelQr" aria-labelledby="tabQr">
<div class="qr-wrap"><div id="qrImage"><p class="hint">点击下方按钮获取二维码</p></div><p class="qr-status" id="qrStatus" role="status" aria-live="polite"></p></div>
<button class="btn-primary" id="btnGetQr" data-auth-action="get-qr">获取二维码</button>
<p class="hint">若二维码不可用，请切换手机号登录</p>
<button class="mt-2" id="btnCancelQr" data-auth-action="cancel-qr" hidden>取消登录</button>
</div>
<div class="tab-content" role="tabpanel" id="panelPhone" aria-labelledby="tabPhone" hidden>
<div class="field"><label for="phoneInput">手机号码</label><input type="tel" id="phoneInput" placeholder="+86 13800138000" autofocus></div>
<button class="btn-primary" id="btnSendCode" data-auth-action="send-code">发送验证码</button>
<div class="field mt-5" id="codeField" hidden><label for="codeInput">验证码</label><input type="text" id="codeInput" placeholder="输入验证码" maxlength="8" inputmode="numeric"></div>
<div class="field" id="passwordField" hidden><label for="passwordInput">两步验证密码（如已设置）</label><input type="password" id="passwordInput" placeholder="输入两步验证密码"></div>
<button class="btn-primary" id="btnVerify" data-auth-action="verify" hidden>验证登录</button>
<button class="mt-2" id="btnCancelPhone" data-auth-action="cancel-phone" hidden>取消</button>
<p class="hint" id="phoneHint" role="status" aria-live="polite"></p>
</div>
<p class="hint" id="globalMsg" role="status" aria-live="polite"></p>
</div>
<div class="back-link"><a href="/gallery">← 返回图库</a></div>
<p class="version">TG 图库 · 2026</p>
</main>
<script src="/tg-login.js"></script></body></html>"""

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply

LOGIN_HTML = _static_apply(LOGIN_HTML)