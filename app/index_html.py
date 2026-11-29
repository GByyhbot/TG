INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
<meta name="color-scheme" content="dark light">
<title>TG 工具箱</title>
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<script src="/ui-theme.js"></script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<link rel="stylesheet" href="/portal.css">
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<header class="ui-topbar">
  <div class="ui-topbar-inner">
    <div class="ui-brand"><span class="ui-brand-mark" aria-hidden="true">TG</span><span class="ui-brand-name">TG 工具箱</span></div>
    <!--UI_NAV-->
    <div class="ui-topbar-tools">
      <button id="themeToggle" class="ui-btn ghost small" type="button" aria-label="切换主题" title="切换深浅主题"><span class="theme-icon">🌙</span></button>
    </div>
  </div>
</header>
<main id="main-content" class="ui-portal">
  <section class="ui-hero">
    <h1 class="ui-hero-title">TG 图片采集中心</h1>
    <p class="ui-hero-sub">统一入口 — 浏览图库 · 登录采集账号 · 管理运行状态</p>
    <div class="ui-hero-stats" id="heroStats" hidden>
      <span class="ui-chip" id="hero-last">最近入库 –</span>
    </div>
    <div class="status-bar">
      <p class="status-line" id="status-web">正在检测服务状态…</p>
      <p class="status-line" id="status-inference" hidden></p>
      <p class="status-line" id="status-session" hidden></p>
    </div>
  </section>

  <div class="overview" id="overview" hidden>
    <div class="ov-item" id="ov-total"><span class="ov-dot"></span><div class="ov-meta"><span>图库总量</span><strong id="ov-total-v">–</strong></div></div>
    <div class="ov-item" id="ov-today"><span class="ov-dot"></span><div class="ov-meta"><span>今日新增</span><strong id="ov-today-v">–</strong></div></div>
    <div class="ov-item" id="ov-ch"><span class="ov-dot"></span><div class="ov-meta"><span>监控频道</span><strong id="ov-ch-v">–</strong></div></div>
    <div class="ov-item" id="ov-tg"><span class="ov-dot"></span><div class="ov-meta"><span>采集器连接</span><strong id="ov-tg-v">–</strong></div></div>
  </div>
  <div class="overview guest" id="overview-guest">
    <div class="ov-item"><span class="ov-dot"></span><div class="ov-meta"><span>登录管理控制台后可查看运行统计</span><strong>当前为访客视图</strong></div><a class="guest-login" href="/admin">立即登录控制台 →</a></div>
  </div>

  <div class="cards">
    <a class="ui-card card hover-lift" href="/gallery">
      <div class="card-icon gallery">&#x1F5BC;</div>
      <div class="card-body"><h2>图库画廊</h2><p>浏览图库分类、随机图片展示与分类筛选</p><span class="card-status" id="st-gallery" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="ui-card card hover-lift" href="/tg/login">
      <div class="card-icon login">&#x2708;</div>
      <div class="card-body"><h2>TG 账号登录</h2><p>扫码或手机号登录 Telegram，成功后自动切换采集器账号并重启生效</p><span class="card-status" id="st-tg" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="ui-card card hover-lift" href="/admin">
      <div class="card-icon admin">&#x2699;</div>
      <div class="card-body"><h2>管理控制台</h2><p>运行仪表盘、分类监控配置、公开 API 密钥与维护操作</p><span class="card-status" id="st-admin" hidden><i></i><em></em></span></div>
      <span class="card-arrow">↗</span>
    </a>
  </div>
  <nav class="portal-links" aria-label="更多入口">
    <a href="/gallery?fav=1"><i aria-hidden="true">★</i><b>我的收藏</b><span>只看标星图片</span></a>
    <a href="/gallery?untagged=1"><i aria-hidden="true">🏷</i><b>未标注</b><span>待补 AI 标签</span></a>
    <a href="/admin/stats"><i aria-hidden="true">📊</i><b>图库统计</b><span>分类与趋势</span></a>
    <a href="/admin/ai-classify"><i aria-hidden="true">🤖</i><b>AI 分类</b><span>队列与人工复核</span></a>
    <a href="/admin/export"><i aria-hidden="true">📦</i><b>数据导出</b><span>JSON / CSV 备份</span></a>
    <a href="/admin/similar"><i aria-hidden="true">🔍</i><b>相似审核</b><span>重复图治理</span></a>
  </nav>
</main>
<footer class="ui-footer" id="portalFooter" hidden></footer>

<script src="/ui-dialog.js"></script>
<script src="/ui-http.js"></script>
<script src="/portal.js"></script>
</body>
</html>"""

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply
# M27：主导航单一来源（顺序与「当前页」判定只在 app/ui_nav.py 定义一次）
from .ui_nav import inject_static_nav as _inject_nav

INDEX_HTML = _inject_nav(_static_apply(INDEX_HTML), "/")
