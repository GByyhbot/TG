INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#0e1024">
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
/* 页面专属样式（门户）：仅布局，颜色全部来自 tokens/ui 令牌 */
html{scroll-behavior:smooth}
body{margin:0;min-height:100vh;color:var(--text-main);
  background:
    radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 14%,transparent),transparent 60%),
    radial-gradient(ellipse 50% 40% at 90% 8%,color-mix(in srgb,var(--info) 9%,transparent),transparent 60%),
    radial-gradient(ellipse 60% 50% at 50% 115%,color-mix(in srgb,var(--chart-6) 10%,transparent),transparent 60%),
    var(--bg-base);
  font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;display:flex;flex-direction:column}
.skip-link{position:fixed;left:12px;top:-60px;z-index:60;padding:10px 14px;border-radius:var(--radius-md);background:var(--bg-panel);border:1px solid var(--border);color:var(--text-main);text-decoration:none;transition:top var(--dur-fast) var(--ease-out)}
.skip-link:focus{top:12px}

/* ── Hero：标题 + 实时统计 chips ── */
.ui-portal{flex:1;width:min(860px,calc(100% - var(--space-12)));margin:0 auto;padding:var(--space-8) 0 var(--space-6);display:flex;flex-direction:column}
.ui-hero{text-align:center;margin-top:var(--space-4)}
.ui-hero-title{margin:0 0 var(--space-2);font-size:var(--fs-24);font-weight:750;letter-spacing:-.02em;color:var(--text-main)}
.ui-hero-sub{margin:0;color:var(--text-sub);font-size:var(--fs-14);line-height:1.55}
.ui-hero-stats{display:flex;justify-content:center;flex-wrap:wrap;gap:var(--space-2);margin-top:var(--space-4)}

/* ── 概览统计条（保留原 DOM 契约：#overview/#overview-guest/.ov-item/.ov-meta） ── */
.overview{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:var(--space-3);width:100%;margin:var(--space-6) 0 var(--space-2)}
.ov-item{display:flex;align-items:center;gap:var(--space-3);padding:var(--space-4);border:1px solid var(--border);border-radius:var(--radius-lg);background:var(--bg-panel);min-width:0}
.ov-dot{width:10px;height:10px;flex:none;border-radius:50%}
.ov-item.off .ov-dot{background:var(--text-weak)}
.ov-item.ok .ov-dot{background:var(--success);box-shadow:0 0 10px color-mix(in srgb,var(--success) 55%,transparent)}
.ov-item.err .ov-dot{background:var(--danger);box-shadow:0 0 10px color-mix(in srgb,var(--danger) 50%,transparent)}
.ov-meta{min-width:0;display:flex;flex-direction:column;justify-content:center;line-height:1.45}
.ov-meta span{display:block;color:var(--text-sub);font-size:var(--fs-12);line-height:1.4}
.ov-meta strong{display:block;font-size:var(--fs-16);font-weight:700;margin-top:2px;line-height:1.3;color:var(--text-main)}
.overview.guest .ov-item{justify-content:center;padding:var(--space-3) var(--space-4)}
.overview.guest .ov-meta span{font-size:var(--fs-13)}
.overview.guest .ov-meta strong{font-size:var(--fs-14);color:var(--text-sub);font-weight:500}

/* ── 入口卡（保留 .cards/.card 契约类与 st-* 状态位） ── */
.cards{display:grid;grid-template-columns:1fr;gap:var(--space-4);width:100%;margin:var(--space-5) 0 var(--space-2)}
.card{display:flex;align-items:center;gap:var(--space-4);padding:var(--space-5) var(--space-6);border:1px solid var(--border);border-radius:var(--radius-lg);
  background:var(--bg-panel);text-decoration:none;color:var(--text-main);
  box-shadow:var(--shadow-2);transition:border-color var(--dur-fast) var(--ease-out),transform var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
.card:hover{border-color:color-mix(in srgb,var(--accent) 55%,var(--border));transform:translateY(-2px);box-shadow:var(--shadow-3)}
.card-icon{width:54px;height:54px;flex:none;display:grid;place-items:center;border-radius:var(--radius-lg);font-size:var(--fs-20);line-height:1}
.card-icon.gallery{background:var(--grad);color:var(--btn-primary-text)}
.card-icon.login{background:linear-gradient(145deg,var(--accent-hover),var(--accent-active));color:var(--btn-primary-text)}
.card-icon.admin{background:linear-gradient(145deg,var(--success),var(--accent-active));color:var(--btn-primary-text)}
.card-body{flex:1;min-width:0}
.card-body h2{margin:0 0 var(--space-1);font-size:var(--fs-16);font-weight:650}
.card-body p{margin:0;color:var(--text-sub);font-size:var(--fs-13);line-height:1.5}
.card-status{display:inline-flex;align-items:center;gap:6px;margin-top:var(--space-2);font-size:var(--fs-12);color:var(--text-sub)}
.card-status i{width:8px;height:8px;border-radius:50%;background:var(--text-weak);flex:none}
.card-status.ok{color:var(--success)}
.card-status.ok i{background:var(--success);box-shadow:0 0 8px color-mix(in srgb,var(--success) 50%,transparent)}
.card-status.err{color:var(--danger)}
.card-status.err i{background:var(--danger);box-shadow:0 0 8px color-mix(in srgb,var(--danger) 45%,transparent)}
.card-status.warn{color:var(--warning)}
.card-status.warn i{background:var(--warning);box-shadow:0 0 8px color-mix(in srgb,var(--warning) 50%,transparent)}
.card-arrow{color:var(--text-sub);font-size:var(--fs-16);flex:none;transition:transform var(--dur-fast) var(--ease-out)}
.card:hover .card-arrow{transform:translateX(3px)}

/* ── 次级入口行（门户其余入口，D2 裁决保留在内容区） ── */
.portal-links{display:flex;flex-wrap:wrap;gap:var(--space-2);justify-content:center;width:100%;margin:var(--space-3) 0 var(--space-2)}
.portal-links a{display:inline-flex;align-items:center;gap:var(--space-1);min-height:36px;padding:0 var(--space-4);border:1px solid var(--border);border-radius:var(--radius-pill);color:var(--text-sub);text-decoration:none;font-size:var(--fs-13);transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.portal-links a:hover{background:var(--accent-soft);color:var(--text-main);border-color:color-mix(in srgb,var(--accent) 45%,var(--border))}

/* ── 状态条（服务状态 + 推理设备 + 采集器会话） ── */
.status-bar{width:100%;padding:var(--space-2) 0 var(--space-6);text-align:center}
.status-line{font-size:var(--fs-12);color:var(--text-sub);margin:0 0 5px;line-height:1.6}
.status-line.ok{color:var(--success)}
.status-line.err{color:var(--danger)}

@media(max-width:720px){
  .overview{grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--space-2)}
  .ui-hero-title{font-size:var(--fs-20)}
}
@media(max-width:520px){
  .ui-portal{width:calc(100% - var(--space-8))}
  .overview{grid-template-columns:1fr 1fr}
  .ov-item{padding:var(--space-3)}
  .card{padding:var(--space-4)}
  .card-icon{width:46px;height:46px}
}
</style>
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<header class="ui-topbar">
  <div class="ui-topbar-inner">
    <div class="ui-brand"><span class="ui-brand-mark" aria-hidden="true">TG</span><span class="ui-brand-name">TG 工具箱</span></div>
    <nav class="ui-nav" aria-label="主导航">
      <a class="ui-nav-link active" href="/" aria-current="page">🧰 工具箱</a>
      <a class="ui-nav-link" href="/gallery">🖼 图库</a>
      <a class="ui-nav-link" href="/admin">⚙ 控制台</a>
      <a class="ui-nav-link" href="/admin/similar">🔍 相似审核</a>
    </nav>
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
      <span class="ui-chip" id="hero-total">图库 –</span>
      <span class="ui-chip" id="hero-channels">频道 –</span>
      <span class="ui-chip" id="hero-last">最近入库 –</span>
    </div>
  </section>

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
    <a class="card hover-lift" href="/gallery">
      <div class="card-icon gallery">&#x1F5BC;</div>
      <div class="card-body"><h2>图库画廊</h2><p>浏览图库分类、随机图片展示与分类筛选</p><span class="card-status" id="st-gallery" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="card hover-lift" href="/tg/login">
      <div class="card-icon login">&#x2708;</div>
      <div class="card-body"><h2>TG 账号登录</h2><p>扫码或手机号登录 Telegram，成功后自动切换采集器账号并重启生效</p><span class="card-status" id="st-tg" hidden><i></i><em></em></span></div>
      <span class="card-arrow">→</span>
    </a>
    <a class="card hover-lift" href="/admin">
      <div class="card-icon admin">&#x2699;</div>
      <div class="card-body"><h2>管理控制台</h2><p>运行仪表盘、分类监控配置、公开 API 秘钥与维护操作</p><span class="card-status" id="st-admin" hidden><i></i><em></em></span></div>
      <span class="card-arrow">↗</span>
    </a>
  </div>
  <nav class="portal-links" aria-label="更多入口">
    <a href="/gallery?fav=1">★ 我的收藏</a>
    <a href="/gallery?untagged=1">🏷 未标注</a>
    <a href="/admin/stats">📊 图库统计</a>
    <a href="/admin/ai-classify">🤖 AI 分类</a>
    <a href="/admin/export">📦 数据导出</a>
    <a href="/admin/similar">🔍 相似审核</a>
  </nav>
  <div class="status-bar">
    <p class="status-line" id="status-web">正在检测服务状态…</p>
    <p class="status-line" id="status-inference" hidden></p>
    <p class="status-line" id="status-session" style="display:none"></p>
  </div>
</main>
<footer class="ui-footer" id="portalFooter" hidden></footer>

<script src="/ui-dialog.js"></script>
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
/* 卡片状态 + 概览统计 + Hero chips + 推理设备（需登录） */
function setCardStatus(id,tone,text){var el=document.getElementById(id);if(!el)return;el.hidden=false;el.className='card-status '+(tone||'');el.querySelector('em').textContent=text||'';}
function setOv(id,tone,label,val){var el=document.getElementById(id);if(!el)return;el.className='ov-item '+(tone||'');var m=el.querySelector('.ov-meta');if(!m)return;m.querySelector('span').textContent=label;m.querySelector('strong').textContent=val||'–';}
var backendText={ 'ov-gpu':'核显 GPU（OpenVINO）','ort-cpu':'CPU（onnxruntime）' };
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
      /* Hero 实时统计 chips（复用 /api/status 既有字段） */
      var hs=document.getElementById('heroStats');
      if(hs){
        document.getElementById('hero-total').textContent='图库 '+(s.total_images!=null?s.total_images.toLocaleString()+' 张':'–');
        document.getElementById('hero-channels').textContent='频道 '+(s.monitored_channels!=null?s.monitored_channels+' 个':'–');
        var last=(s.last_image&&s.last_image.time)?s.last_image.time:'–';
        document.getElementById('hero-last').textContent='最近入库 '+last;
        hs.hidden=false;
      }
      /* 推理设备状态条（/api/status.inference_backend，D3 裁决口径） */
      var inf=document.getElementById('status-inference');
      if(inf){
        var b=s.inference_backend;
        inf.textContent='服务状态：运行中 · 推理设备：'+(backendText[b]||(b?'未知':'尚未加载模型'));
        inf.className='status-line ok';inf.hidden=false;
      }
      /* 页脚：图片总数（仅已有数据源；版本号无数据源，省略） */
      var foot=document.getElementById('portalFooter');
      if(foot&&s.total_images!=null){foot.textContent='TG 图库 · '+s.total_images.toLocaleString()+' 张';foot.hidden=false;}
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
