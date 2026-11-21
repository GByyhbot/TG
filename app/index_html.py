INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0b0d12">
<meta name="color-scheme" content="dark light">
<title>TG 工具箱</title>
<script>
(function(){
  try{
    var s=localStorage.getItem("tg-theme");
    if(!s){s=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}
    document.documentElement.dataset.theme=s;
  }catch(_){}
})();
</script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<style>
:root{ --panel-solid:#14161d; }
[data-theme="light"]{ --panel-solid:#ffffff; }
*{box-sizing:border-box}
[hidden]{display:none!important}
html{scroll-behavior:smooth}
.skip-link{position:fixed;left:12px;top:-60px;z-index:60;padding:10px 14px;border-radius:10px;background:var(--panel);border:1px solid var(--line);color:var(--text);text-decoration:none;transition:top .15s}
.skip-link:focus{top:12px}
body{margin:0;min-height:100vh;color:var(--text);
  background:radial-gradient(ellipse 60% 42% at 15% 0%,rgba(129,140,248,.14),transparent 60%),radial-gradient(ellipse 50% 40% at 90% 8%,rgba(34,211,238,.09),transparent 60%),radial-gradient(ellipse 60% 50% at 50% 115%,rgba(192,132,252,.1),transparent 60%),var(--bg);
  font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;display:flex;flex-direction:column}
[data-theme="light"] body{background:
  radial-gradient(ellipse 60% 42% at 15% 0%,rgba(99,102,241,.07),transparent 60%),
  radial-gradient(ellipse 50% 40% at 90% 8%,rgba(8,145,178,.05),transparent 60%),var(--bg)}
.brand{display:flex;align-items:center;gap:12px;min-width:0}
.brand-mark{width:42px;height:42px;flex:none;display:grid;place-items:center;border-radius:13px;
  background:var(--btn-primary-bg);color:var(--btn-primary-text);font-weight:850;font-size:15px;
  box-shadow:0 8px 22px color-mix(in srgb,var(--accent) 28%,transparent)}

.brand b{display:block;font-size:17px;letter-spacing:-.01em}
.brand small{display:block;color:var(--muted);font-size:11.5px;margin-top:1px}
.theme-toggle{width:40px;height:40px;display:grid;place-items:center;border:1px solid var(--line);border-radius:12px;
  color:var(--text);background:var(--panel);cursor:pointer;font-size:1.05rem;transition:background .15s}
.theme-toggle:hover{background:color-mix(in srgb,var(--text) 9%,transparent)}
.shell{flex:1;display:flex;flex-direction:column;align-items:center;width:min(860px,calc(100% - 32px));margin:0 auto;padding:36px 0 28px}
.hero-title{text-align:center;margin:10px 0 0}
.hero-title h1{font-size:1.9rem;font-weight:750;margin:0 0 8px;letter-spacing:-.02em}
.hero-title p{color:var(--muted);margin:0;font-size:.93rem;line-height:1.55}
/* 概览统计条 */
.overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;width:100%;margin:30px 0 6px}
.ov-item{display:flex;align-items:center;gap:12px;padding:15px 16px;border:1px solid var(--line);
  border-radius:var(--radius);background:var(--panel);backdrop-filter:blur(14px);min-width:0}
.ov-dot{width:10px;height:10px;flex:none;border-radius:50%}
.ov-item.off .ov-dot{background:var(--muted)}
.ov-item.ok .ov-dot{background:var(--success);box-shadow:0 0 10px rgba(61,220,132,.55)}
.ov-item.err .ov-dot{background:var(--danger);box-shadow:0 0 10px rgba(255,90,90,.5)}
.ov-meta{min-width:0;display:flex;flex-direction:column;justify-content:center;line-height:1.45}
.ov-meta span{display:block;color:var(--muted);font-size:.72rem;line-height:1.4}
.ov-meta strong{display:block;font-size:1.15rem;font-weight:700;margin-top:2px;line-height:1.3}
.overview.guest .ov-item{justify-content:center;padding:12px 16px}
.overview.guest .ov-meta span{font-size:.8rem}
.overview.guest .ov-meta strong{font-size:.9rem;color:var(--muted);font-weight:500}
/* 导航卡 */
.cards{display:grid;grid-template-columns:1fr;gap:14px;width:100%;margin:26px 0 8px}
.card{display:flex;align-items:center;gap:18px;padding:22px 24px;border:1px solid var(--line);border-radius:var(--radius);
  background:var(--panel);backdrop-filter:blur(18px);text-decoration:none;color:var(--text);
  box-shadow:0 20px 60px rgba(0,0,0,.22);transition:border-color .15s,transform .15s,box-shadow .15s}
[data-theme="light"] .card{box-shadow:0 14px 40px rgba(0,0,0,.07)}
.card:hover{border-color:var(--accent);transform:translateY(-2px);box-shadow:0 26px 70px rgba(0,0,0,.28)}
[data-theme="light"] .card:hover{box-shadow:0 18px 46px rgba(0,0,0,.1)}
.card-icon{width:54px;height:54px;flex:none;display:grid;place-items:center;border-radius:16px;font-size:1.5rem;line-height:1}
.card-icon.gallery{background:var(--btn-primary-bg);color:var(--btn-primary-text)}
.card-icon.login{background:linear-gradient(145deg,#6e9aff,#3b6ed4);color:#fff}
.card-icon.admin{background:linear-gradient(145deg,#85ddb0,#3a9d6b);color:#fff}
.card-body{flex:1;min-width:0}
.card-body h2{margin:0 0 5px;font-size:1.12rem;font-weight:650}
.card-body p{margin:0;color:var(--muted);font-size:.83rem;line-height:1.5}
.card-status{display:inline-flex;align-items:center;gap:6px;margin-top:9px;font-size:.74rem;color:var(--muted)}
.card-status i{width:8px;height:8px;border-radius:50%;background:var(--muted);flex:none}
.card-status.ok{color:var(--success)}
.card-status.ok i{background:var(--success);box-shadow:0 0 8px rgba(61,220,132,.5)}
.card-status.err{color:var(--danger)}
.card-status.err i{background:var(--danger);box-shadow:0 0 8px rgba(255,90,90,.45)}
.card-status.warn{color:var(--warning)}
.card-status.warn i{background:var(--warning);box-shadow:0 0 8px rgba(245,166,35,.5)}
[data-theme="light"] .card-status.ok{color:var(--success)}
[data-theme="light"] .card-status.err{color:var(--danger)}
.card-arrow{color:var(--muted);font-size:1.15rem;flex:none;transition:transform .15s}
.card:hover .card-arrow{transform:translateX(3px)}
.status-bar{width:min(860px,calc(100% - 32px));margin:0 auto;padding:0 0 26px;text-align:center}
.status-bar .status-line{font-size:.76rem;color:var(--muted);margin:0 0 5px;line-height:1.6}
.status-bar .status-line.ok{color:var(--success)}
.status-bar .status-line.err{color:var(--danger)}
@media(max-width:720px){
  .overview{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .hero-title h1{font-size:1.55rem}
}
@media(max-width:420px){
  .overview{grid-template-columns:1fr 1fr}
  .ov-item{padding:12px 13px}
  .card{padding:18px 18px}
  .card-icon{width:46px;height:46px}
}

/* 靖夜顶栏：原侧栏重皮为玻璃横条（DOM 不变） */
.app{display:flex;flex-direction:column;min-height:100vh;width:100%}
.sidebar{position:sticky;top:0;z-index:50;height:auto;width:100%;flex:none;display:flex;flex-direction:row;align-items:center;padding:0 24px;gap:18px;background:var(--hero);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);border-right:0;border-bottom:1px solid var(--line)}
.side-brand{display:flex;align-items:center;gap:10px;padding:0;flex:none}
.side-brand .brand-mark{width:30px;height:30px;border-radius:9px;font-size:11px}
.side-brand b{display:block;font-size:14.5px;color:var(--text);letter-spacing:-.01em}
.side-brand small{display:none}
.side-nav{display:flex;flex-direction:row;gap:2px;flex:1;justify-content:flex-end;overflow-x:auto;scrollbar-width:none;padding:8px 0}
.side-nav::-webkit-scrollbar{display:none}
.side-group{display:none}
.side-link{display:flex;align-items:center;gap:7px;padding:0 12px;height:34px;border-radius:var(--radius-ctrl);color:var(--muted);text-decoration:none;font-size:.82rem;font-weight:550;white-space:nowrap;flex:none;transition:background .2s,color .2s}
.side-link:hover{background:var(--soft);color:var(--text)}
.side-foot{flex:none;padding:0}
.side-foot .theme-toggle{width:34px;height:34px;font-size:.95rem;border-radius:var(--radius-ctrl);background:transparent;border-color:transparent}
.content{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;padding:34px 24px 30px}
.content .hero-title{margin-top:6px}
.content .hero-title h1{font-size:1.5rem}
.status-bar{width:min(860px,calc(100% - 0px))}
@media(max-width:860px){
  .sidebar{padding:0 14px;gap:10px}
  .side-brand b{white-space:nowrap}
  .side-link{padding:0 10px;font-size:.78rem;height:32px}
  .content{padding:22px 14px 24px}
}
/* 手机端顶栏：导航换行到品牌下方满宽展开，避免 flex-end+溢出滚动把
   「管理台」截断成单字且无滚动提示（2026-11-20 手机实测）。
   主题按钮上提与品牌同行（order 调整），导航独占下方两行。 */
@media(max-width:560px){
  .sidebar{flex-wrap:wrap;row-gap:0;gap:10px}
  .side-nav{order:3;flex-basis:100%;justify-content:flex-start;flex-wrap:wrap;padding:0 0 8px}
  .side-foot{order:2;margin-left:auto}
  .side-link{height:32px}
}

</style>
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<div class="app">
<aside class="sidebar">
  <div class="side-brand"><div class="brand-mark" aria-hidden="true">TG</div><div><b>TG 工具箱</b><small>图库采集中心</small></div></div>
  <nav class="side-nav" aria-label="主导航">
    <div class="side-group">图库</div>
    <a class="side-link" href="/gallery">🖼 图库画廊</a>
    <a class="side-link" href="/gallery?fav=1">★ 我的收藏</a>
    <a class="side-link" href="/gallery?untagged=1">🏷 未标注</a>
    <div class="side-group">统计</div>
    <a class="side-link" href="/admin/stats">📊 图库统计</a>
    <div class="side-group">账号</div>
    <a class="side-link" href="/tg/login">🔑 TG 账号登录</a>
    <div class="side-group">管理</div>
    <a class="side-link" href="/admin">⚙ 管理控制台</a>
    <a class="side-link" href="/admin/ai-classify">🤖 AI 分类</a>
    <a class="side-link" href="/admin/export">📦 数据导出</a>
  </nav>
  <div class="side-foot">
    <button id="themeToggle" class="theme-toggle" type="button" aria-label="切换主题" title="切换深浅主题"><span class="theme-icon">🌙</span></button>
  </div>
</aside>
<main class="content" id="main-content">
  <div class="hero-title">
    <h1>TG 图片采集中心</h1>
    <p>统一入口 — 浏览图库 · 登录采集账号 · 管理运行状态</p>
  </div>

  <div class="overview" id="overview" hidden>
    <div class="ov-item" id="ov-total"><span class="ov-dot"></span><div class="ov-meta"><span>图库总量</span><strong id="ov-total-v">–</strong></div></div>
    <div class="ov-item" id="ov-today"><span class="ov-dot"></span><div class="ov-meta"><span>今日新增</span><strong id="ov-today-v">–</strong></div></div>
    <div class="ov-item" id="ov-ch"><span class="ov-dot"></span><div class="ov-meta"><span>监控频道</span><strong id="ov-ch-v">–</strong></div></div>
    <div class="ov-item" id="ov-tg"><span class="ov-dot"></span><div class="ov-meta"><span>采集器连接</span><strong id="ov-tg-v">–</strong></div></div>
  </div>
  <div class="overview guest" id="overview-guest">
    <div class="ov-item"><span class="ov-dot"></span><div class="ov-meta"><span>登录管理控制台后可查看运行统计</span><strong>当前为访客视图</strong></div></div>
  </div>

  <div class="cards">
    <a class="card" href="/gallery">
      <div class="card-icon gallery">&#x1F5BC;</div>
      <div class="card-body"><h2>图库画廊</h2><p>浏览图库分类、随机图片展示与分类筛选</p><span class="card-status" id="st-gallery" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="card" href="/tg/login">
      <div class="card-icon login">&#x2708;</div>
      <div class="card-body"><h2>TG 账号登录</h2><p>扫码或手机号登录 Telegram，成功后自动切换采集器账号并重启生效</p><span class="card-status" id="st-tg" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="card" href="/admin">
      <div class="card-icon admin">&#x2699;</div>
      <div class="card-body"><h2>管理控制台</h2><p>运行仪表盘、分类监控配置、公开 API 秘钥与维护操作</p><span class="card-status" id="st-admin" hidden><i></i><em></em></span></div>
      <span class="card-arrow">↗</span>
    </a>
  </div>
  <div class="status-bar">
    <p class="status-line" id="status-web">正在检测服务状态…</p>
    <p class="status-line" id="status-session" style="display:none"></p>
  </div>
</main>
</div>

<script>
(function(){
var themeToggle=document.getElementById("themeToggle");
var themeIcon=themeToggle.querySelector(".theme-icon");
function updateThemeIcon(){var d=document.documentElement.dataset.theme==="dark";themeIcon.textContent=d?"☀":"🌙";}
updateThemeIcon();
themeToggle.addEventListener("click",function(){
  var n=document.documentElement.dataset.theme==="dark"?"light":"dark";
  document.documentElement.dataset.theme=n;
  try{localStorage.setItem("tg-theme",n);}catch(_){}
  updateThemeIcon();
});
/* Web API 健康 */
var webEl=document.getElementById('status-web');
fetch('/api/health').then(function(r){
  if(r.ok){webEl.textContent='Web API 服务正常';webEl.className='status-line ok';}
  else{webEl.textContent='Web API 服务异常';webEl.className='status-line err';}
}).catch(function(){webEl.textContent='Web API 服务异常';webEl.className='status-line err';});
/* 采集器会话信息 */
var sessionEl=document.getElementById('status-session');
fetch('/api/tg/session/info').then(function(r){if(!r.ok)return;return r.json();}).then(function(data){
  if(data&&data.code===200&&data.data){
    var d=data.data,parts=['会话目录: '+d.session_dir];
    if(d.api_id)parts.unshift('API ID 已配置');
    if(d.api_hash_configured)parts.unshift('API Hash 已配置');
    sessionEl.textContent='采集器会话: '+parts.join(' | ');
    sessionEl.className='status-line ok';sessionEl.style.display='';
  }
}).catch(function(){});
/* 卡片状态 + 概览统计（需登录） */
function setCardStatus(id,tone,text){var el=document.getElementById(id);if(!el)return;el.hidden=false;el.className='card-status '+(tone||'');el.querySelector('em').textContent=text||'';}
function setOv(id,tone,label,val){var el=document.getElementById(id);if(!el)return;el.className='ov-item '+(tone||'');var m=el.querySelector('.ov-meta');if(!m)return;m.querySelector('span').textContent=label;m.querySelector('strong').textContent=val||'–';}
fetch('/api/status',{credentials:'same-origin'}).then(function(r){
  if(r.ok){
    return r.json().then(function(j){
      var s=(j&&j.data)?j.data:(j||{});
      setCardStatus('st-admin','ok','已登录');
      setCardStatus('st-gallery','ok','已登录可浏览');
      document.getElementById('overview').hidden=false;
      document.getElementById('overview-guest').hidden=true;
      var tgConnected = !!s.telegram_connected;
      setOv('ov-total','ok','图库总量',(s.total_images!=null? s.total_images+' 张':'–'));
      setOv('ov-today',(s.today_saved>0?'ok':''),'今日新增',(s.today_saved!=null? s.today_saved+' 张':'–'));
      setOv('ov-ch','','监控频道',(s.monitored_channels!=null? s.monitored_channels+' 个':'–'));
      setOv('ov-tg',(tgConnected?'ok':'err'),'采集器连接',(tgConnected?'已连接':'重连中'));
      setCardStatus('st-tg',(tgConnected?'ok':'warn'),(tgConnected?'已连接':'重连中'));
    });
  } else {
    setCardStatus('st-admin','','未登录');
    setCardStatus('st-gallery','','需登录后浏览');
    setCardStatus('st-tg','','扫码 / 手机号登录');
  }
}).catch(function(){setCardStatus('st-admin','err','服务异常');setCardStatus('st-gallery','err','服务异常');});

})();
</script>
</body>
</html>"""
