INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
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
<style>
:root{
  --bg:#0b0d12; --panel:rgba(24,27,36,0.8); --panel-solid:#181b24; --line:rgba(255,255,255,0.09);
  --text:#f6f4ee; --muted:#9da3b2; --accent:#f1c453; --accent-strong:#ffd978;
  --success:#3ddc84; --danger:#ff5a5a; --radius:20px;
}
[data-theme="light"]{
  --bg:#f5f5f7; --panel:rgba(255,255,255,.92); --panel-solid:#fff; --line:rgba(0,0,0,.08);
  --text:#1d1d1f; --muted:#6e6e73; --accent:#d4a017; --accent-strong:#b78a0a;
  --success:#0a8f5b; --danger:#d33f49;
}
*{box-sizing:border-box}
[hidden]{display:none!important}
html{scroll-behavior:smooth}
body{margin:0;min-height:100vh;color:var(--text);background:
  radial-gradient(circle at 12% 8%,rgba(91,74,40,0.28),transparent 30rem),
  radial-gradient(circle at 90% 92%,rgba(212,160,23,0.10),transparent 32rem),var(--bg);
  font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;display:flex;flex-direction:column}
[data-theme="light"] body{background:
  linear-gradient(135deg,rgba(212,160,23,.06),transparent 26rem),
  linear-gradient(225deg,rgba(212,160,23,.04),transparent 26rem),var(--bg)}
.topbar{position:sticky;top:0;z-index:20;display:flex;align-items:center;justify-content:space-between;
  gap:16px;padding:14px max(22px,calc((100% - 860px)/2));border-bottom:1px solid var(--line);
  background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(16px)}
.brand{display:flex;align-items:center;gap:12px;min-width:0}
.brand-mark{width:42px;height:42px;flex:none;display:grid;place-items:center;border-radius:13px;
  background:linear-gradient(145deg,#f1c453,#ce952b);color:#17130a;font-weight:850;font-size:15px;
  box-shadow:0 8px 22px rgba(241,196,83,.28)}
[data-theme="light"] .brand-mark{background:linear-gradient(145deg,#f1c453,#d4a017);color:#1d1d1f}
.brand b{display:block;font-size:17px;letter-spacing:-.01em}
.brand small{display:block;color:var(--muted);font-size:11.5px;margin-top:1px}
.top-actions{display:flex;align-items:center;gap:8px}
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
.card-icon.gallery{background:linear-gradient(145deg,#ffd978,#ce952b);color:#17130a}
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
.card-status.warn{color:#f5a623}
.card-status.warn i{background:#f5a623;box-shadow:0 0 8px rgba(245,166,35,.5)}
[data-theme="light"] .card-status.ok{color:var(--success)}
[data-theme="light"] .card-status.err{color:var(--danger)}
.card-arrow{color:var(--muted);font-size:1.15rem;flex:none;transition:transform .15s}
.card:hover .card-arrow{transform:translateX(3px)}
.status-bar{width:min(860px,calc(100% - 32px));margin:0 auto;padding:0 0 26px;text-align:center}
.status-bar .status-line{font-size:.76rem;color:var(--muted);margin:0 0 5px;line-height:1.6}
.status-bar .status-line.ok{color:var(--success)}
.status-bar .status-line.err{color:var(--danger)}
@media(min-width:640px){
  .cards{grid-template-columns:1fr}
  .card:nth-child(2){margin:0}
}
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

/* ===== 2026-09-15 侧边栏布局（MP v3 风格） ===== */
.app{display:flex;min-height:100vh;width:100%}
.sidebar{position:sticky;top:0;height:100vh;width:232px;flex:none;display:flex;flex-direction:column;padding:20px 14px 16px;gap:20px;background:linear-gradient(180deg,#10131b,#131a28 70%,#0e1119);border-right:1px solid var(--line)}
[data-theme="light"] .sidebar{background:linear-gradient(180deg,#f5f5f7,#eef0f4 70%,#e8eaef)}
.side-brand{display:flex;align-items:center;gap:12px;padding:0 6px}
.side-brand b{display:block;font-size:15px;color:var(--text)}
.side-brand small{display:block;color:var(--muted);font-size:11px;margin-top:2px}
.side-nav{display:flex;flex-direction:column;gap:2px;flex:1}
.side-group{font-size:.7rem;color:var(--muted);letter-spacing:.08em;padding:12px 10px 5px;text-transform:uppercase}
.side-link{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;color:var(--muted);text-decoration:none;font-size:.88rem;font-weight:550;transition:background .12s,color .12s}
.side-link:hover{background:rgba(255,255,255,.08);color:var(--text)}
[data-theme="light"] .side-link:hover{background:rgba(0,0,0,.05);color:var(--text)}
.side-foot{padding:0 6px}
.side-foot .theme-toggle{width:100%;height:38px;font-size:.86rem;border-radius:10px}
.content{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;padding:34px 24px 30px}
.content .hero-title{margin-top:6px}
.content .hero-title h1{font-size:1.5rem}
.status-bar{width:min(860px,calc(100% - 0px))}
@media(max-width:860px){
  .app{flex-direction:column}
  .sidebar{position:sticky;top:0;width:100%;height:auto;flex-direction:row;align-items:center;padding:10px 14px;gap:10px;border-right:0;border-bottom:1px solid var(--line);overflow-x:auto;scrollbar-width:none}
  .sidebar::-webkit-scrollbar{display:none}
  .side-brand{flex:none;white-space:nowrap;min-width:max-content}
  .side-brand b,.side-brand small{white-space:nowrap}
  .side-nav{flex-direction:row;gap:6px;flex:none}
  .side-group{display:none}
  .side-link{padding:7px 11px;font-size:.8rem;white-space:nowrap;border:1px solid var(--line);border-radius:9px;background:rgba(255,255,255,.03)}
  [data-theme="light"] .side-link{background:rgba(0,0,0,.02)}
  .side-foot{flex:none}
  .side-foot .theme-toggle{width:auto;padding:0 14px;white-space:nowrap}
  .content{padding:22px 14px 24px}
}

</style>
</head>
<body>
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
<main class="content">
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
function updateThemeIcon(){var d=document.documentElement.dataset.theme==="dark";themeIcon.textContent=d?"☀":"☾";}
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
