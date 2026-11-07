GALLERY_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta name="theme-color" content="#0b0d12">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>TG 私人图库</title>
<script>
(function(){
  try{
    var s=localStorage.getItem("tg-theme");
    if(!s){s=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}
    document.documentElement.dataset.theme=s;
  }catch(_){}
})();
if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){})}
</script>
<style>
:root{--bg:#0b0d12;--panel:rgba(24,27,36,.78);--surface:rgba(22,25,33,.92);--line:rgba(255,255,255,.09);--text:#f6f4ee;--muted:#9da3b2;--accent:#f1c453;--accent-strong:#ffd978;--danger:#ff8585;--success:#85ddb0;--radius:22px}
[data-theme="light"]{--bg:#f5f5f7;--panel:rgba(255,255,255,.88);--surface:rgba(255,255,255,.92);--line:rgba(0,0,0,.08);--text:#1d1d1f;--muted:#6e6e73;--accent:#d4a017;--accent-strong:#c8920a;--danger:#d33f49;--success:#0a8f5b}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;min-height:100vh;color:var(--text);background:radial-gradient(circle at 12% 10%,rgba(91,74,40,.4),transparent 34rem),radial-gradient(circle at 88% 90%,rgba(55,78,103,.34),transparent 34rem),var(--bg);font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
[data-theme="light"] body{background:linear-gradient(135deg,rgba(212,160,23,.06),transparent 28rem),linear-gradient(225deg,rgba(10,143,91,.05),transparent 28rem),var(--bg)}
button,input,select{font:inherit}
.page-backdrop{position:fixed;inset:0;z-index:0;pointer-events:none;background-position:center;background-size:cover;opacity:0;transform:scale(1.035);transition:opacity 700ms ease,background-image 300ms ease}
.page-backdrop::after{content:"";position:absolute;inset:0;background:linear-gradient(135deg,rgba(8,10,15,.4),rgba(8,10,15,.16)),linear-gradient(to bottom,rgba(8,10,15,.04),rgba(8,10,15,.3));backdrop-filter:blur(1px)}
[data-theme="light"] .page-backdrop::after{background:linear-gradient(135deg,rgba(255,255,255,.25),rgba(255,255,255,.1)),linear-gradient(to bottom,rgba(255,255,255,.02),rgba(255,255,255,.18))}
.page-backdrop.visible{opacity:.96}
.skip-link{position:fixed;left:12px;top:-60px;z-index:130;padding:10px 14px;border-radius:10px;background:var(--panel);border:1px solid var(--line);color:var(--text);text-decoration:none;transition:top .15s}
.skip-link:focus{top:12px}
.shell{position:relative;z-index:1;display:flex;flex-direction:column;width:min(2400px,calc(100% - 32px));min-height:100svh;margin:0 auto;padding:18px 0 92px}
body.sel-mode .shell{padding-bottom:150px}
@media(max-width:640px){body.sel-mode .shell{padding-bottom:210px}}
header{display:flex;justify-content:space-between;align-items:center;gap:18px;margin-bottom:12px}
.brand{display:flex;align-items:center;gap:14px}
.mark{display:grid;place-items:center;width:38px;height:38px;border-radius:12px;color:#17130a;background:linear-gradient(145deg,var(--accent-strong),#ce952b);box-shadow:0 10px 28px rgba(223,169,54,.2)}
.mark svg{width:20px;height:20px}
h1{margin:0;font-size:clamp(1.05rem,2.4vw,1.4rem);letter-spacing:.03em}
.subtitle{margin:2px 0 0;color:var(--muted);font-size:.82rem}
.header-actions{display:flex;align-items:center;gap:10px}
.home-link{padding:7px 12px;color:var(--muted);border:1px solid var(--line);border-radius:10px;text-decoration:none;font-size:.82rem;transition:background .12s}
.home-link:hover{background:rgba(255,255,255,.09);color:var(--text)}
[data-theme="light"] .home-link:hover{background:rgba(0,0,0,.05)}
.theme-toggle-btn{display:grid;place-items:center;width:42px;height:42px;color:var(--text);border:1px solid var(--line);border-radius:13px;background:rgba(255,255,255,.07);backdrop-filter:blur(12px);cursor:pointer;font-size:1.1rem;transition:background .15s}.theme-toggle-btn:hover{background:rgba(255,255,255,.13)}[data-theme="light"] .theme-toggle-btn:hover{background:rgba(0,0,0,.06)}
.settings-wrap{position:relative}
.settings-trigger{display:grid;place-items:center;width:42px;height:42px;color:var(--text);border:1px solid var(--line);border-radius:13px;background:rgba(255,255,255,.07);backdrop-filter:blur(12px);cursor:pointer}
.settings-trigger:hover{background:rgba(255,255,255,.13)}
.settings-trigger svg{width:20px;height:20px}
.settings-popover{position:absolute;z-index:20;top:calc(100% + 12px);right:0;width:min(340px,calc(100vw - 22px));padding:20px;border:1px solid var(--line);border-radius:var(--radius);background:var(--panel);box-shadow:0 24px 80px rgba(0,0,0,.25);backdrop-filter:blur(18px)}
.settings-popover[hidden]{display:none}
.section-label{margin:0 0 18px;font-size:.78rem;color:var(--muted);letter-spacing:.14em;text-transform:uppercase}
.field{margin-bottom:18px}
.field label{display:block;margin-bottom:8px;color:#d8d9de;font-size:.86rem}
.input-row{display:flex;gap:8px}
input,select{width:100%;height:46px;border:1px solid var(--line);border-radius:12px;outline:none;color:var(--text);background:rgba(7,9,13,.68);padding:0 13px;transition:border-color 160ms ease}
select{padding:0 36px 0 13px}
input:focus,select:focus{border-color:rgba(241,196,83,.7);box-shadow:0 0 0 3px rgba(241,196,83,.1)}
.icon-button{flex:0 0 46px;height:46px;color:var(--muted);background:rgba(255,255,255,.07);border:0;border-radius:12px;cursor:pointer;font-size:1rem}
.secondary{width:100%;height:46px;color:var(--text);font-weight:650;border:1px solid var(--line);background:rgba(255,255,255,.07);border-radius:12px;cursor:pointer}
.hint{min-height:38px;margin:14px 0 0;color:var(--muted);font-size:.82rem;line-height:1.55}
.hint.error{color:var(--danger)}.hint.success{color:var(--success)}
.auto-note{margin:10px 0 0;color:var(--muted);text-align:center;font-size:.72rem}
.category-bar{display:flex;align-items:center;gap:6px;margin-bottom:12px}
.category-bar .category-tabs{flex:1 1 auto;min-width:0;margin-bottom:0}
.category-bar .filter-toggle{flex:none}
.category-bar .view-toggle{flex:none}
.sel-toggle-btn{padding:7px 12px;color:var(--text);border:1px solid var(--line);border-radius:10px;background:rgba(255,255,255,.07);cursor:pointer;font-size:.82rem;transition:background .12s}
.sel-toggle-btn:hover{background:rgba(255,255,255,.13)}
.sel-toggle-btn.active{color:#17130a;background:var(--accent-strong);border-color:transparent}
[data-theme="light"] .sel-toggle-btn{background:rgba(0,0,0,.05)}
[data-theme="light"] .sel-toggle-btn:hover{background:rgba(0,0,0,.09)}
.sel-mode .image-card{outline:2px solid transparent;outline-offset:-2px}
.sel-mode .image-card.sel{outline:2px solid var(--accent-strong);box-shadow:0 0 0 3px rgba(241,196,83,.18)}
.sel-mode .image-card.sel::after{content:"✓";position:absolute;top:10px;right:10px;z-index:2;display:grid;place-items:center;width:26px;height:26px;border-radius:50%;color:#17130a;background:var(--accent-strong);font-size:.9rem;font-weight:800}
.sel-bar{position:fixed;left:0;right:0;bottom:0;z-index:70;display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:10px;padding:10px 14px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--line);background:var(--panel);box-shadow:0 -10px 30px rgba(0,0,0,.28)}
.sel-count{color:var(--text);font-size:.9rem;font-weight:600}
.sel-actions{display:flex;gap:10px}
.sel-delete-btn{padding:9px 18px;color:#fff;border:0;border-radius:11px;background:var(--danger);cursor:pointer;font-weight:650}
.sel-delete-btn:hover{filter:brightness(1.08)}
.sel-tag-btn{padding:9px 18px;color:#17130a;border:0;border-radius:11px;background:var(--accent);cursor:pointer;font-weight:650}
.sel-tag-btn:hover{filter:brightness(1.06)}
.sel-tag-btn:disabled{opacity:.55;cursor:not-allowed}
.sel-cancel-btn{padding:9px 16px;color:var(--text);border:1px solid var(--line);border-radius:11px;background:transparent;cursor:pointer}
.tab-scroll-btn{flex:none;position:relative;width:32px;height:32px;display:grid;place-items:center;color:var(--muted);border:1px solid var(--line);border-radius:10px;background:rgba(255,255,255,.05);cursor:pointer;font-size:.78rem;line-height:1;padding:0;transition:background .12s,color .12s}
.tab-scroll-btn::after{content:'';position:absolute;inset:-5px}
.tab-scroll-btn:hover{color:var(--text);background:rgba(255,255,255,.12)}
.tab-scroll-btn:disabled{opacity:.35;cursor:default}
.tag-bar{display:flex;align-items:center;gap:6px;margin-bottom:10px}
.tag-bar .tag-tabs{flex:1 1 auto;min-width:0;margin-bottom:0}
.view-toggle{display:flex;gap:6px;padding:4px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.05)}
.view-toggle button{width:44px;height:36px;display:grid;place-items:center;color:var(--muted);border:0;border-radius:9px;background:transparent;cursor:pointer;font-size:1rem}
.view-toggle button.active{color:#17130a;background:var(--accent)}
.filter-toggle{height:44px;padding:0 16px;display:inline-flex;align-items:center;gap:8px;color:var(--text);border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.06);cursor:pointer;font-size:.86rem;font-weight:600}
.filter-toggle.active{color:#17130a;background:var(--accent);border-color:var(--accent)}
.filter-toggle .badge{margin-left:2px;padding:1px 7px;border-radius:999px;background:rgba(255,255,255,.14);font-size:.72rem}
.filter-panel{display:none;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:-6px 0 16px;padding:18px;border:1px solid var(--line);border-radius:18px;background:var(--panel);backdrop-filter:blur(12px)}
.filter-panel.open{display:grid}
.filter-panel .f-label{display:block;margin-bottom:7px;color:var(--muted);font-size:.76rem}
.filter-panel input,.filter-panel select{height:40px;font-size:.85rem}
.filter-actions{display:flex;gap:8px;grid-column:1/-1;margin-top:4px}
.filter-actions .primary{flex:1;height:42px;color:#17130a;font-weight:700;border:0;border-radius:11px;background:linear-gradient(145deg,var(--accent-strong),#ce952b);cursor:pointer}
.filter-actions .reset{flex:1;height:42px;color:var(--muted);font-weight:650;border:1px solid var(--line);border-radius:11px;background:transparent;cursor:pointer}
.active-filters{display:flex;flex-wrap:wrap;gap:8px;margin:-2px 0 14px}
.gallery-tools{display:flex;align-items:center;gap:10px;margin-bottom:12px}
.gallery-search{position:relative;display:flex;align-items:center;flex:1;width:100%;min-width:0;max-width:560px}
.gallery-search input{flex:1 1 0;width:0;min-width:0;height:44px;padding:0 13px 0 42px;background:var(--panel);backdrop-filter:blur(12px)}
.gallery-search::before{content:"⌕";position:absolute;left:15px;z-index:1;color:var(--muted);font-size:1.15rem}
.gallery-search button{flex:none;height:44px;margin-left:8px;padding:0 16px;border:0;border-radius:12px;color:#17130a;background:var(--accent);cursor:pointer;font-weight:700}
.gallery-search-clear{height:44px;padding:0 14px;color:var(--muted);border:1px solid var(--line);border-radius:12px;background:var(--panel);cursor:pointer}
.filter-chip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;color:var(--text);border:1px solid rgba(241,196,83,.4);background:rgba(241,196,83,.12);font-size:.76rem}
.filter-chip button{margin:0;padding:0;border:0;background:none;color:var(--muted);cursor:pointer;font-size:.9rem;line-height:1}
.filter-chip button:hover{color:var(--danger)}
.category-tabs{display:flex;gap:8px;overflow-x:auto;margin-bottom:12px;padding-bottom:2px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
.category-tabs::-webkit-scrollbar{display:none}
.category-tab{flex:none;padding:8px 18px;border:1px solid var(--line);border-radius:999px;color:var(--muted);background:transparent;cursor:pointer;font-size:.84rem;font-weight:540;white-space:nowrap;transition:all .15s;user-select:none}
.category-tab.active{color:#17130a;background:var(--accent);border-color:var(--accent)}
.category-tab:hover:not(.active){background:rgba(255,255,255,.06);color:var(--text)}
.tag-tabs{display:flex;gap:8px;overflow-x:auto;margin-bottom:10px;padding:4px 0 2px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
.tag-tabs::-webkit-scrollbar{display:none}
.tag-tabs-head{flex:none;font-size:.76rem;color:var(--muted);padding:7px 4px 7px 0;display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.tag-tab{flex:none;padding:6px 13px;border:1px dashed var(--line);border-radius:999px;color:var(--muted);background:transparent;cursor:pointer;font-size:.76rem;white-space:nowrap;transition:all .15s;user-select:none}
.tag-tab.active{color:#17130a;background:var(--accent);border-color:var(--accent);border-style:solid}
.tag-tab:hover:not(.active){background:rgba(255,255,255,.06);color:var(--text)}
.tag-tab .tag-cnt{opacity:.7;font-size:.7em;margin-left:3px}
.image-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px;margin-bottom:8px;min-height:200px}
.image-card{aspect-ratio:1/1;border-radius:14px;overflow:hidden;cursor:pointer;background:rgba(255,255,255,.04);border:1px solid var(--line);transition:transform .15s,border-color .15s,box-shadow .15s;position:relative}
.image-card:hover{transform:translateY(-2px);border-color:var(--accent);box-shadow:0 14px 34px rgba(0,0,0,.18)}
.image-card img{width:100%;height:100%;object-fit:cover;display:block}
.image-card .card-meta{position:absolute;left:0;right:0;bottom:0;padding:14px 8px 6px;font-size:.68rem;color:#fff;background:linear-gradient(transparent,rgba(0,0,0,.72));opacity:0;transition:opacity .15s}
.image-card:hover .card-meta{opacity:1}
.image-card:focus-within .fav-btn,.image-card:focus-within .tag-btn,.image-card:focus-within .card-meta{opacity:1}
.image-card.loading{animation:shimmer 1.5s infinite;background:linear-gradient(90deg,rgba(255,255,255,.03) 25%,rgba(255,255,255,.07) 50%,rgba(255,255,255,.03) 75%);background-size:200% 100%}
.image-card.img-error::before{content:'加载失败 · 点击重试';position:absolute;inset:0;display:grid;place-items:center;color:var(--muted);font-size:.72rem;background:rgba(255,255,255,.03);pointer-events:none}

@keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
.grid-empty{grid-column:1/-1;display:flex;align-items:center;justify-content:center;padding:48px 20px;color:var(--muted);font-size:.9rem}
.grid-empty a{color:var(--accent);text-decoration:none;font-weight:600}
.grid-empty a:hover{text-decoration:underline}
.grid-sentinel{grid-column:1/-1;height:40px;display:flex;align-items:center;justify-content:center;color:var(--muted);font-size:.82rem}
.grid-sentinel[hidden]{display:none}
.gallery-frame{border:1px solid var(--line);border-radius:18px;background:var(--surface);padding:12px;min-height:120px;margin-bottom:12px;box-shadow:0 12px 36px rgba(0,0,0,.08)}
.gallery-frame::-webkit-scrollbar{width:8px}
.gallery-frame::-webkit-scrollbar-thumb{background:rgba(128,128,128,.35);border-radius:4px}
.grid-footer{display:flex;flex-direction:column;align-items:center;gap:8px;margin:2px 0 18px}
.grid-footer[hidden]{display:none}
.load-more-btn{padding:10px 30px;border-radius:999px;border:1px solid var(--line);background:var(--surface);color:var(--text);font-size:13px;font-weight:600;cursor:pointer;transition:background .15s,transform .1s,border-color .15s}
.load-more-btn:hover{background:rgba(128,128,128,.1);border-color:var(--accent)}
.load-more-btn:disabled{opacity:.55;cursor:default}
.grid-progress{font-size:12px;color:var(--muted)}

.album-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:14px;margin-bottom:8px;min-height:120px}
.album-card{border-radius:16px;overflow:hidden;cursor:pointer;border:1px solid var(--line);background:rgba(255,255,255,.04);transition:transform .15s,border-color .15s}
.album-card:hover{transform:translateY(-2px);border-color:var(--accent)}
.album-cover{aspect-ratio:4/3;overflow:hidden;background:rgba(255,255,255,.04);position:relative}
.album-cover img{width:100%;height:100%;object-fit:cover;display:block}
.album-cover .count-badge{position:absolute;right:8px;bottom:8px;padding:3px 9px;border-radius:999px;color:#fff;background:rgba(0,0,0,.65);font-size:.72rem;font-weight:600;backdrop-filter:blur(4px)}
.album-info{padding:10px 12px 12px}
.album-info strong{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:.86rem}
.album-info small{display:block;margin-top:2px;color:var(--muted);font-size:.72rem}
.lightbox{position:fixed;inset:0;z-index:1000;background:rgba(0,0,0,.94);display:flex;align-items:center;justify-content:center;cursor:pointer;animation:lbIn .2s}
.lightbox[hidden]{display:none}

@keyframes lbIn{from{opacity:0}to{opacity:1}}
.lightbox img{max-width:92vw;max-height:86vh;object-fit:contain;border-radius:4px;box-shadow:0 20px 60px rgba(0,0,0,.5);pointer-events:none}
.lightbox-close{position:fixed;top:16px;right:16px;width:44px;height:44px;display:flex;align-items:center;justify-content:center;border:1px solid rgba(255,255,255,.2);border-radius:12px;color:var(--text);background:rgba(0,0,0,.5);cursor:pointer;font-size:1.3rem;z-index:1001;transition:background .15s}
.lightbox-close:hover{background:rgba(255,255,255,.15)}
.lightbox-nav{position:fixed;top:50%;transform:translateY(-50%);width:44px;height:44px;display:flex;align-items:center;justify-content:center;border:1px solid rgba(255,255,255,.2);border-radius:50%;color:var(--text);background:rgba(0,0,0,.5);cursor:pointer;font-size:1.3rem;z-index:1001;transition:background .15s}
.lightbox-nav.prev{left:16px}.lightbox-nav.next{right:16px}
.lightbox-nav:hover{background:rgba(255,255,255,.15)}
.lightbox-bottom{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:1001;display:flex;align-items:center;gap:12px;padding:9px 16px;border-radius:999px;background:rgba(0,0,0,.6);backdrop-filter:blur(8px)}
.lightbox-info{color:#fff;font-size:.82rem;max-width:60vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;pointer-events:none}
.lightbox-counter{color:rgba(255,255,255,.75);font-size:.76rem;white-space:nowrap}
.lightbox-play{width:38px;height:38px;display:grid;place-items:center;color:#fff;border:1px solid rgba(255,255,255,.25);border-radius:50%;background:rgba(255,255,255,.12);cursor:pointer;font-size:1rem;transition:background .15s}
.lightbox-play:hover{background:rgba(255,255,255,.25)}
.lightbox-full{width:38px;height:38px;display:grid;place-items:center;color:#fff;border:1px solid rgba(255,255,255,.25);border-radius:50%;background:rgba(255,255,255,.12);cursor:pointer;font-size:1rem;transition:background .15s}
.lightbox-full:hover{background:rgba(255,255,255,.25)}
.lightbox-fav{width:38px;height:38px;display:grid;place-items:center;color:#fff;border:1px solid rgba(255,255,255,.25);border-radius:50%;background:rgba(255,255,255,.12);cursor:pointer;font-size:1.05rem;transition:background .15s}
.lightbox-fav:hover{background:rgba(255,255,255,.25)}
.lightbox-fav.on{color:#ffd43b;border-color:rgba(255,212,59,.6)}

/* 轻提示 toast（替代 alert） */
.toast-box{position:fixed;left:50%;bottom:84px;transform:translateX(-50%);z-index:1100;display:flex;flex-direction:column;align-items:center;gap:8px;pointer-events:none}
.toast{max-width:min(420px,90vw);padding:10px 16px;border-radius:11px;font-size:.86rem;line-height:1.45;box-shadow:0 10px 32px rgba(0,0,0,.35);animation:toast-in .18s ease-out;word-break:break-all}
.toast.success{background:rgba(38,142,90,.94);color:#fff}
.toast.error{background:rgba(196,60,60,.94);color:#fff}
.toast.info{background:rgba(38,46,64,.94);color:#fff}
.toast.out{opacity:0;transition:opacity .3s}
@keyframes toast-in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}

/* 返回顶部 */
.back-top{position:fixed;right:22px;bottom:84px;z-index:110;width:42px;height:42px;border-radius:50%;border:1px solid var(--line);background:var(--panel);color:var(--text);font-size:1.1rem;cursor:pointer;box-shadow:0 8px 24px rgba(0,0,0,.28);backdrop-filter:blur(10px);transition:opacity .15s,transform .15s}
.back-top:hover{transform:translateY(-2px);border-color:var(--accent)}


@media(max-width:760px){.shell{width:min(620px,calc(100% - 18px));padding:14px 0}header{margin-bottom:12px;align-items:flex-start;flex-direction:column}.header-actions{width:100%;gap:6px;flex-wrap:nowrap;justify-content:flex-start;overflow-x:auto;scrollbar-width:none}.header-actions::-webkit-scrollbar{display:none}.home-link{padding:7px 9px;flex:none}.auth-badge{flex:none}.image-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.image-card{border-radius:11px}.album-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.category-bar{flex-wrap:wrap}.category-bar .category-tabs,.category-bar .tab-scroll-btn{order:1}.category-bar .category-tabs{flex-basis:calc(100% - 76px)}.category-bar .filter-toggle,.category-bar .view-toggle{order:2}.filter-panel{grid-template-columns:1fr 1fr}.gallery-tools{align-items:stretch}.gallery-search{flex:1 1 0;width:auto;max-width:none}.gallery-search input{min-width:0}.gallery-search button{display:none}.gallery-search-clear{padding-inline:10px}.lightbox-bottom{width:calc(100% - 32px);justify-content:center}}
@media(max-width:420px){.subtitle{display:none}.header-actions .home-link:first-child{display:none}.filter-panel{grid-template-columns:1fr}.filter-toggle{flex:1}.image-grid{gap:6px}.gallery-frame{padding:6px;border-radius:13px}}

.auth-badge{display:inline-flex;align-items:center;padding:5px 10px;border-radius:999px;font-size:.75rem;font-weight:600;line-height:1;white-space:nowrap;cursor:default}
.auth-badge.auth-ok{color:#3ecf8e;background:rgba(62,207,142,.12);border:1px solid rgba(62,207,142,.35)}
.auth-badge.auth-no{color:#ff6b6b;background:rgba(255,107,107,.12);border:1px solid rgba(255,107,107,.35);cursor:pointer}
.auth-badge.auth-unknown{color:var(--muted);background:rgba(255,255,255,.06);border:1px solid var(--line)}
[data-theme="light"] .auth-badge.auth-unknown{background:rgba(0,0,0,.04)}
@media(max-width:640px){.auth-badge{display:none}}


.fav-btn{position:absolute;top:8px;right:8px;z-index:3;width:30px;height:30px;border-radius:50%;border:1px solid rgba(255,255,255,.35);background:rgba(0,0,0,.45);color:#fff;font-size:16px;line-height:1;cursor:pointer;display:grid;place-items:center;opacity:0;transition:opacity .15s,background .15s}
.image-card:hover .fav-btn{opacity:1}
.tag-btn{position:absolute;top:8px;right:44px;z-index:3;width:30px;height:30px;border-radius:50%;border:1px solid rgba(255,255,255,.35);background:rgba(0,0,0,.45);color:#fff;font-size:14px;line-height:1;cursor:pointer;display:grid;place-items:center;opacity:0;transition:opacity .15s,background .15s}
.image-card:hover .tag-btn{opacity:1}
.tag-btn:hover{background:rgba(0,0,0,.65)}
.tag-modal{position:fixed;inset:0;z-index:80;display:none;align-items:center;justify-content:center;background:rgba(0,0,0,.55)}
.tag-modal.open{display:flex}
.tag-modal-box{width:min(430px,92vw);background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;box-shadow:0 18px 50px rgba(0,0,0,.35);color:var(--text)}
.tag-modal-box h4{margin:0 0 4px;font-size:.98rem}
.tag-modal-box .tm-hint{font-size:.72rem;color:var(--muted);margin:0 0 10px}
.tag-modal-box input{width:100%;box-sizing:border-box;padding:9px 11px;border-radius:9px;border:1px solid var(--line);background:rgba(255,255,255,.05);color:var(--text);font-size:.9rem;outline:none}
.tag-modal-box input:focus{border-color:var(--accent)}
.tm-current{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 10px;padding:8px 10px;background:rgba(128,128,128,.08);border-radius:9px}
.tm-cur-label{font-size:.74rem;color:var(--muted);margin-right:2px}
.tm-chip{display:inline-flex;align-items:center;gap:4px;background:rgba(241,196,83,.16);color:var(--text);border-radius:12px;padding:2px 4px 2px 9px;font-size:.78rem}
.tm-chip-x{border:none;background:transparent;color:var(--muted);cursor:pointer;font-size:.95rem;line-height:1;padding:2px 3px;border-radius:50%}
.tm-chip-x:hover{color:#e05555;background:rgba(224,85,85,.12)}
.sel-drag-box{position:fixed;z-index:75;border:1px dashed var(--accent-strong,#f1c453);background:rgba(241,196,83,.12);pointer-events:none;border-radius:4px}
.sel-dragging{user-select:none;-webkit-user-select:none}
.sel-dragging img{pointer-events:none}
.tm-actions{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}
.tm-actions button{padding:8px 14px;border-radius:9px;border:1px solid var(--line);cursor:pointer;background:rgba(255,255,255,.07);color:var(--text)}
.tm-actions .tm-save{background:var(--accent);color:#17130a;border-color:transparent;font-weight:600}
.fav-btn.on{opacity:1;color:#ffd43b;background:rgba(0,0,0,.55);border-color:rgba(255,212,59,.5)}
.image-card.faved{border-color:rgba(255,212,59,.55)}
.card-tags{display:flex;flex-wrap:wrap;gap:4px;margin:6px 4px 0;padding-bottom:6px}
.card-tag{font-size:.68rem;color:var(--muted);border:1px solid var(--line);border-radius:999px;padding:2px 7px;cursor:pointer;background:rgba(255,255,255,.04);transition:background .12s}
.card-tag:hover{background:rgba(255,255,255,.1);color:var(--text)}
.category-tab.fav-tab{color:#ffd43b;border-color:rgba(255,212,59,.45);background:rgba(255,212,59,.1)}
.category-tab.fav-tab.active{background:rgba(255,212,59,.22);color:#ffd43b}
@media(max-width:640px){.fav-btn,.tag-btn{opacity:1}}

/* ============================================================
   设计系统·统一控件层（MP v3 方正紧凑）—— 唯一权威，勿再逐轮追加覆盖
   顶部工具栏控件统一 34px 高；目录/标签 chip 统一 30px；圆角统一 9px
   ============================================================ */
button{transition:transform .12s,background .15s,border-color .15s,box-shadow .15s,color .15s}
button:active:not(:disabled){transform:scale(.96)}
button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button:disabled{cursor:not-allowed;opacity:.5}

/* —— 顶部工具栏 —— */
header{margin-bottom:8px;gap:12px}
.brand{gap:10px}
.mark{width:32px;height:32px;border-radius:9px}
.header-actions{align-items:center;gap:8px}
.home-link{height:34px;display:inline-flex;align-items:center;padding:0 12px;border-radius:9px;font-size:.78rem;font-weight:550;flex:none}
.auth-badge{height:34px;display:inline-flex!important;align-items:center;padding:0 12px;border-radius:9px;font-size:.74rem;font-weight:600;line-height:1;white-space:nowrap;flex:none;cursor:default}
.theme-toggle-btn,.settings-trigger{width:34px;height:34px;border-radius:9px;font-size:.95rem;flex:none}
.gallery-tools{flex:1;margin:0;justify-content:flex-end;max-width:520px;min-width:0}
.gallery-search{max-width:520px}
.gallery-search input{height:34px;padding:0 12px 0 36px;border-radius:9px;font-size:.82rem}
.gallery-search::before{left:13px;font-size:1.02rem}
.gallery-search button{height:34px;padding:0 14px;border-radius:9px;font-size:.8rem}
.gallery-search-clear{height:34px;padding:0 12px;border-radius:9px;font-size:.78rem}

/* —— 目录栏 / 标签栏（统一 30px 方形 chip） —— */
.category-bar{display:flex;align-items:center;gap:6px;margin-bottom:8px;flex-wrap:wrap}
.tag-bar{display:flex;align-items:center;gap:6px;margin-bottom:6px}
.category-tab{border-radius:9px!important}
.tag-tab{border-radius:9px!important;border-style:solid}
.category-bar .category-tab{height:30px;display:inline-flex;align-items:center;padding:0 13px;font-size:.78rem;font-weight:550}
.tag-bar .tag-tab{height:30px;display:inline-flex;align-items:center;padding:0 11px;font-size:.74rem}
.tag-bar .tag-tabs-head{height:30px;font-size:.74rem}
.category-bar .tab-scroll-btn{width:32px;height:32px;border-radius:9px;font-size:.8rem}
.category-bar .filter-toggle{height:32px;padding:0 12px;border-radius:9px;font-size:.78rem}
.category-bar .view-toggle{height:34px;padding:2px;border-radius:9px}
.category-bar .view-toggle button{width:38px;height:30px;border-radius:7px}
.tag-tabs{margin-bottom:6px}
.tag-tab .tag-cnt{opacity:.7;font-size:.7em;margin-left:3px}
.category-tab:hover:not(.active){transform:translateY(-1px)}
.tag-toggle{flex:none;height:30px;padding:0 12px;display:inline-flex;align-items:center;gap:6px;color:var(--muted);border:1px solid var(--line);border-radius:9px;background:transparent;cursor:pointer;font-size:.74rem;white-space:nowrap;transition:all .15s;user-select:none}
.tag-toggle:hover{color:var(--text);border-color:var(--accent)}
.tag-toggle.active{color:#17130a;background:var(--accent);border-style:solid}
.tag-toggle .tag-caret{transition:transform .18s;font-size:.68rem}
.tag-toggle.active .tag-caret{transform:rotate(180deg)}
.tag-bar[hidden]{display:none}

/* —— 卡片角标 / 底部选择条 / 灯箱 / 加载更多（与顶部无关，保留） —— */
.fav-btn,.tag-btn{width:32px;height:32px;font-size:17px;box-shadow:0 4px 12px rgba(0,0,0,.25)}
.tag-btn{right:46px}
.sel-bar{gap:12px;padding:12px 16px calc(12px + env(safe-area-inset-bottom))}
.sel-toggle-btn{padding:8px 15px;border-radius:9px;font-size:.84rem;font-weight:600}
.sel-count{font-size:.9rem}
.sel-actions{gap:10px}
.sel-delete-btn,.sel-tag-btn{padding:9px 18px;border-radius:9px;font-size:.84rem}
.sel-cancel-btn{padding:9px 16px;border-radius:9px;font-size:.84rem}
.lightbox-close,.lightbox-nav{width:44px;height:44px}
.lightbox-play,.lightbox-full{width:38px;height:38px}
.load-more-btn{padding:10px 32px;font-size:13px;border-radius:9px}
.tm-actions button{padding:8px 15px;border-radius:9px}

@media(max-width:640px){
  .sel-bar{gap:8px;padding:10px 10px calc(10px + env(safe-area-inset-bottom))}
  .sel-delete-btn,.sel-tag-btn{padding:8px 13px;font-size:.82rem}
  .sel-cancel-btn{padding:8px 11px;font-size:.82rem}
  .sel-toggle-btn{padding:7px 11px;font-size:.82rem}
  .home-link{padding:0 10px;font-size:.76rem}
  .category-bar .category-tab{padding:0 11px;font-size:.74rem}
  .tag-bar .tag-tab{padding:0 9px;font-size:.72rem}
}

/* ===== 2026-09-15 卡片 hover 增强（MP 风格） ===== */
.image-card{transition:transform .18s ease,border-color .18s,box-shadow .18s}
.image-card:hover{transform:translateY(-3px);border-color:var(--accent);box-shadow:0 18px 40px rgba(0,0,0,.28)}
.image-card img{transition:transform .3s ease}
.image-card:hover img{transform:scale(1.04)}
.image-card:active{transform:translateY(-1px) scale(.99)}

</style>
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<div id="pageBackdrop" class="page-backdrop" aria-hidden="true"></div>
<div id="lightbox" class="lightbox" role="dialog" aria-modal="true" aria-label="图片查看" hidden>
<button class="lightbox-close" onclick="closeLightbox()" aria-label="关闭">&times;</button>
<button class="lightbox-nav prev" id="lightboxPrev" onclick="navLightbox(-1)" aria-label="上一张">&lsaquo;</button>
<button class="lightbox-nav next" id="lightboxNext" onclick="navLightbox(1)" aria-label="下一张">&rsaquo;</button>
<img id="lightboxImg" alt="">
<div class="lightbox-bottom">
<button class="lightbox-play" id="lightboxPlay" onclick="toggleAutoplay()" title="自动播放" aria-label="自动播放">&#9654;</button>
<div id="lightboxInfo" class="lightbox-info"></div>
<span id="lightboxCounter" class="lightbox-counter"></span>
<button class="lightbox-fav" id="lightboxFav" onclick="toggleLightboxFav()" title="收藏 (F)" aria-label="收藏">&#9734;</button>
<button class="lightbox-full" id="lightboxFull" onclick="toggleFullscreen()" title="全屏" aria-label="全屏">&#9974;</button>
</div>
</div>
<main class="shell" id="main-content">
<header>
<div class="brand">
<div class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="9" cy="10" r="2"></circle><path d="m5 18 4.4-4.3a2 2 0 0 1 2.8 0l1.4 1.4 1.2-1.2a2 2 0 0 1 2.8 0L20 16.3"></path></svg></div>
<div><h1>私人图库</h1><p class="subtitle">浏览与发现</p></div>
</div>
<div class="header-actions">
<a class="home-link" href="/">&larr; 首页</a>
<a class="home-link" href="/admin">⚙ 管理</a>
<span id="authBadge" class="auth-badge auth-unknown" title="认证状态">…</span>
<button id="themeToggle" class="theme-toggle-btn" type="button" title="切换主题">🌙</button>
<div class="settings-wrap">
<button id="settingsToggle" class="settings-trigger" type="button" aria-expanded="false" aria-controls="backgroundSettings" title="随机背景设置"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="9" cy="10" r="2"></circle><path d="m5 18 4.4-4.3a2 2 0 0 1 2.8 0l1.4 1.4 1.2-1.2a2 2 0 0 1 2.8 0L20 16.3"></path></svg></button>
<aside id="backgroundSettings" class="settings-popover" hidden>
<p class="section-label">随机背景设置</p>
<div class="field"><label for="backgroundCategory">背景分类</label><div class="input-row"><select id="backgroundCategory" disabled><option value="">请先加载分类</option></select><button id="bgRefresh" class="icon-button" type="button" title="重新加载分类">&#8635;</button></div></div>
<div class="input-row"><button id="randomBackground" class="secondary" style="flex:1" type="button">更换随机背景</button><button id="bgPauseToggle" class="secondary" style="flex:0 0 46px;font-size:1rem" type="button" title="暂停/继续自动切换">&#10074;&#10074;</button></div>
<p class="auto-note" id="bgAutoNote">背景每 15-30 秒自动切换</p>
<p id="bgMessage" class="hint"></p>
</aside>
</div>
<div class="gallery-tools">
<search class="gallery-search" aria-label="搜索图库">
<input id="gallerySearch" type="search" placeholder="搜索文件名、频道或日期" autocomplete="off">
<button id="gallerySearchButton" type="button">搜索</button>
</search>
<button id="gallerySearchClear" class="gallery-search-clear" type="button" hidden>清除</button>
</div>
</div>
</header>
<div class="category-bar" id="categoryBar">
<button class="tab-scroll-btn" id="catScrollL" type="button" title="向左滚动分类" aria-label="向左滚动分类" hidden>&#9664;</button>
<nav class="category-tabs" id="categoryTabs" hidden></nav>
<button class="tab-scroll-btn" id="catScrollR" type="button" title="向右滚动分类" aria-label="向右滚动分类" hidden>&#9654;</button>
<button class="filter-toggle" id="filterToggle" type="button" aria-expanded="false" aria-controls="filterPanel">筛选 <span class="badge" id="filterBadge" hidden>0</span></button>
<div class="view-toggle" id="viewToggle" role="group" aria-label="视图切换">
<button id="viewGridBtn" class="active" type="button" title="网格视图" aria-label="网格视图" aria-pressed="true">&#128444;</button>
<button id="viewAlbumBtn" type="button" title="相册视图" aria-label="相册视图" aria-pressed="false">&#128193;</button>
</div>
<button class="tag-toggle" id="tagToggle" type="button" aria-expanded="false" aria-controls="tagBar" hidden>&#10024; AI 标签 <span class="tag-caret">&#9662;</span></button>
</div>
<div class="filter-panel" id="filterPanel">
<div><label class="f-label" for="filterChannel">来源频道</label><select id="filterChannel"><option value="">全部频道</option></select></div>
<div><label class="f-label" for="filterMinW">最小宽度</label><input id="filterMinW" type="number" min="0" placeholder="不限" value=""></div>
<div><label class="f-label" for="filterMaxW">最大宽度</label><input id="filterMaxW" type="number" min="0" placeholder="不限" value=""></div>
<div><label class="f-label" for="filterMinH">最小高度</label><input id="filterMinH" type="number" min="0" placeholder="不限" value=""></div>
<div><label class="f-label" for="filterMaxH">最大高度</label><input id="filterMaxH" type="number" min="0" placeholder="不限" value=""></div>
<div><label class="f-label" for="filterRatio">宽高比</label><select id="filterRatio"><option value="">全部</option><option value="landscape">横图</option><option value="portrait">竖图</option><option value="square">方形</option></select></div>
<div><label class="f-label" for="filterDateFrom">起始日期</label><input id="filterDateFrom" type="date"></div>
<div><label class="f-label" for="filterDateTo">结束日期</label><input id="filterDateTo" type="date"></div>
<div class="filter-actions">
<button class="primary" id="filterApply" type="button">应用筛选</button>
<button class="reset" id="filterReset" type="button">重置</button>
</div>
</div>
<div class="active-filters" id="activeFilters" hidden></div>
<div class="tag-bar" id="tagBar" hidden>
<button class="tab-scroll-btn" id="tagScrollL" type="button" title="向左滚动标签" aria-label="向左滚动标签">&#9664;</button>
<div class="tag-tabs" id="tagTabs"></div>
<button class="tab-scroll-btn" id="tagScrollR" type="button" title="向右滚动标签" aria-label="向右滚动标签">&#9654;</button>
</div>
<div class="gallery-frame">
<div class="album-grid" id="albumGrid" hidden></div>
<div class="image-grid" id="imageGrid"><p class="grid-empty">正在加载分类...</p></div>
</div>
<div class="grid-footer" id="gridFooter" hidden>
<button id="loadMoreBtn" class="load-more-btn" type="button">加载更多</button>
<span id="gridProgress" class="grid-progress"></span>
</div>
<div class="sel-bar" id="selBar">
<button id="selToggle" class="sel-toggle-btn" type="button" title="选择图片">选择</button>
<span id="selCount" class="sel-count">已选 0 张</span>
<div class="sel-actions" id="selActions" hidden>
<button id="selDelete" class="sel-delete-btn" type="button">删除选中</button>
<button id="selFav" class="sel-tag-btn" type="button" title="收藏选中图片">★ 收藏</button>
<button id="selUnfav" class="sel-tag-btn" type="button" title="取消收藏选中图片">☆ 取消收藏</button>
<button id="selDelTag" class="sel-tag-btn" type="button">删除标签</button> <button id="selTag" class="sel-tag-btn" type="button">添加标签</button> <button id="selCancel" class="sel-cancel-btn" type="button">取消</button>
</div>
</div>
<button id="backTop" class="back-top" type="button" title="返回顶部" aria-label="返回顶部" hidden>&uarr;</button>
<div id="toastBox" class="toast-box" aria-live="polite"></div>

</main>
<script>
(function(){
var themeToggle=document.getElementById("themeToggle");
function updateThemeIcon(){var d=document.documentElement.dataset.theme==="dark";themeToggle.textContent=d?"\u2600":"🌙";}
updateThemeIcon();
themeToggle.addEventListener("click",function(){var n=document.documentElement.dataset.theme==="dark"?"light":"dark";document.documentElement.dataset.theme=n;try{localStorage.setItem("tg-theme",n);}catch(_){}updateThemeIcon();});
var currentCat='',currentPage=1,pageSize=60,totalPages=0,allItems=[],loadedIds=new Set(),loading=false,albumLoading=false,noMore=false,lightboxIdx=-1,currentView='grid',autoplay=false,autoplayTimer=null,activeFilterCount=0,favOnly=false,untaggedOnly=false,currentTags=[],currentSearch='',tagList=[];
var $=function(id){return document.getElementById(id)};
var grid=$('imageGrid'),tabs=$('categoryTabs'),gridFooter=$('gridFooter'),loadMoreBtn=$('loadMoreBtn'),gridProgress=$('gridProgress');var tagTabs=$('tagTabs'),tagBar=$('tagBar');var catScrollL=$('catScrollL'),catScrollR=$('catScrollR'),tagScrollL=$('tagScrollL'),tagScrollR=$('tagScrollR');
var lb=$('lightbox'),lbImg=$('lightboxImg'),lbInfo=$('lightboxInfo'),lbPrev=$('lightboxPrev'),lbNext=$('lightboxNext');
lbImg.onerror=function(){if(!lb.hidden)notify('大图加载失败，请稍后重试','error');};
var bgCat=$('backgroundCategory'),bgMsg=$('bgMessage'),bgBtn=$('randomBackground'),bgRefresh=$('bgRefresh'),bgPauseBtn=$('bgPauseToggle'),bgAutoNote=$('bgAutoNote'),bgPaused=false;
var bgSettings=$('backgroundSettings'),settingsToggle=$('settingsToggle');
var pageBackdrop=$('pageBackdrop');
var filterToggle=$('filterToggle'),filterPanel=$('filterPanel'),filterBadge=$('filterBadge');
var filterChannel=$('filterChannel'),filterMinW=$('filterMinW'),filterMaxW=$('filterMaxW'),filterMinH=$('filterMinH'),filterMaxH=$('filterMaxH'),filterRatio=$('filterRatio'),filterDateFrom=$('filterDateFrom'),filterDateTo=$('filterDateTo');
var filterApply=$('filterApply'),filterReset=$('filterReset'),activeFilters=$('activeFilters');
var albumGrid=$('albumGrid'),viewGridBtn=$('viewGridBtn'),viewAlbumBtn=$('viewAlbumBtn');
var gallerySearch=$('gallerySearch'),gallerySearchButton=$('gallerySearchButton'),gallerySearchClear=$('gallerySearchClear'),searchTimer=null;
function applySearch(){clearTimeout(searchTimer);currentSearch=gallerySearch.value.trim();gallerySearchClear.hidden=!currentSearch;updateFilterCount();syncUrl();if(currentView==='album')loadAlbums();else loadImages(true);}
gallerySearchButton.onclick=applySearch;
gallerySearchClear.onclick=function(){gallerySearch.value='';applySearch();gallerySearch.focus();};
gallerySearch.addEventListener('keydown',function(event){if(event.key==='Enter'){event.preventDefault();applySearch();}});
gallerySearch.addEventListener('input',function(){clearTimeout(searchTimer);searchTimer=setTimeout(applySearch,350);});
function fmtBytes(b){if(!Number.isFinite(b)||b<0)return'\u2014';if(b===0)return'0 B';var u=['B','KB','MB','GB','TB'];var i=Math.min(Math.floor(Math.log(b)/Math.log(1024)),u.length-1);var v=b/Math.pow(1024,i);return(v>=100||i===0?v.toFixed(0):v>=10?v.toFixed(1):v.toFixed(2))+' '+u[i];}
// 轻提示（替代 alert）：success/error/info 三种，3 秒自动消失
function notify(msg,kind){var box=$('toastBox');if(!box){alert(msg);return;}var t=document.createElement('div');t.className='toast '+(kind||'info');t.textContent=msg;box.append(t);setTimeout(function(){t.classList.add('out');setTimeout(function(){t.remove();},300);},3000);}
// 筛选状态同步到 URL：刷新/分享不丢状态
function syncUrl(){try{var f=currentFilters();var p=new URLSearchParams();if(f.category)p.set('category',f.category);if(f.tag)p.set('tag',f.tag);if(f.favorite)p.set('fav','1');if(f.untagged)p.set('untagged','1');if(f.q)p.set('q',f.q);if(f.channel)p.set('channel',f.channel);if(f.min_width)p.set('min_w',f.min_width);if(f.max_width)p.set('max_w',f.max_width);if(f.min_height)p.set('min_h',f.min_height);if(f.max_height)p.set('max_h',f.max_height);if(f.ratio)p.set('ratio',f.ratio);if(f.date_from)p.set('from',f.date_from);if(f.date_to)p.set('to',f.date_to);var s=p.toString();history.replaceState(null,'',location.pathname+(s?'?'+s:''));}catch(_){}}
function setAuthBadge(state){var el=document.getElementById('authBadge');if(!el)return;if(state==='ok'){el.textContent='会话已认证';el.className='auth-badge auth-ok';}else if(state==='no'){el.textContent='未登录 · 去登录';el.className='auth-badge auth-no';el.onclick=function(){location.href='/admin';};}else{el.textContent='…';el.className='auth-badge auth-unknown';}}
async function api(path,params,options){var u=path,q=[];for(var k in params||{}){q.push(encodeURIComponent(k)+'='+encodeURIComponent(params[k]));}var sk='';try{sk=sessionStorage.getItem('tg-api-key')||'';}catch(_){sk='';}if(sk)q.push('key='+encodeURIComponent(sk));if(q.length)u+='?'+q.join('&');var r=await fetch(u,options);if(!r.ok){var d=await r.json().catch(function(){return{detail:r.statusText}});throw new Error(d.detail||d.msg||'请求失败');}return r.json();}
function buildTabs(cats){tabs.hidden=false;catScrollL.hidden=false;catScrollR.hidden=false;tabs.replaceChildren();var favBtn=document.createElement('button');favBtn.id='favTab';favBtn.className='category-tab fav-tab';favBtn.textContent='\u2605 收藏';favBtn.onclick=function(){favOnly=!favOnly;toggleFavTab();};tabs.append(favBtn);var untagBtn=document.createElement('button');untagBtn.className='category-tab';untagBtn.id='untaggedTab';untagBtn.textContent='未标注';untagBtn.onclick=function(){untaggedOnly=!untaggedOnly;toggleUntaggedTab();};tabs.append(untagBtn);
if(favOnly)favBtn.classList.add('active');
if(untaggedOnly)untagBtn.classList.add('active');
var allBtn=document.createElement('button');allBtn.className='category-tab';allBtn.textContent='全部';allBtn.dataset.cat='';allBtn.onclick=function(){switchCategory('');};tabs.append(allBtn);cats.forEach(function(c){var btn=document.createElement('button');btn.className='category-tab';btn.textContent=c.name+' ('+c.count+')';btn.dataset.cat=c.name;btn.onclick=function(){switchCategory(c.name);};tabs.append(btn);});}
function buildTagTabs(tags){
  if(!tagBar)return;
  tags=tags||[];
  var tg=document.getElementById('tagToggle');
  if(!tags.length){tagBar.hidden=true;if(tg)tg.hidden=true;return;}
  tagBar.hidden=true;
  if(tg){tg.hidden=false;tg.classList.remove('active');
    tg.replaceChildren(document.createTextNode('\u2728 AI 标签 ('+tags.length+') '),makeCaret());}
  tagTabs.replaceChildren();
  var head=document.createElement('span');head.className='tag-tabs-head';head.textContent='\u2728 AI 标签';tagTabs.append(head);
  tags.forEach(function(t){
    var btn=document.createElement('button');
    btn.className='tag-tab'+(currentTags.indexOf(t.tag)>=0?' active':'');
    btn.dataset.tag=t.tag;
    btn.textContent=t.tag;
    var cnt=document.createElement('span');cnt.className='tag-cnt';cnt.textContent=t.count;
    btn.append(cnt);
    btn.onclick=function(){switchTag(t.tag);};
    tagTabs.append(btn);
  });
}
function switchTag(tag){
  var i=currentTags.indexOf(tag);if(i>=0)currentTags.splice(i,1);else currentTags.push(tag);
  buildTagTabs(tagList);syncUrl();
  if(currentView==='album')loadAlbums();else loadImages(true);
}
async function loadTagTabs(){
  try{
    var d=await api('/api/tags',{limit:50});
    // 标签过滤由服务端 config.yaml gallery_tags.hide 控制，这里只取前 12 个
    tagList=(d.data||[]).slice(0,12);
    buildTagTabs(tagList);
  }catch(e){if(tagBar)tagBar.hidden=true;}
}
function toggleFavTab(){var el=document.getElementById('favTab');if(el)el.classList.toggle('active',favOnly);syncUrl();loadImages(true);}
function toggleUntaggedTab(){var el=document.getElementById('untaggedTab');if(el)el.classList.toggle('active',untaggedOnly);syncUrl();loadImages(true);}
function updateActiveTab(cat){Array.from(tabs.children).forEach(function(b){
  if(b.id==='favTab'){b.classList.toggle('active',favOnly);return;}
  if(b.id==='untaggedTab'){b.classList.toggle('active',untaggedOnly);return;}
  b.classList.toggle('active',b.dataset.cat===cat);
});}
function currentFilters(){var f={category:currentCat};var q=currentSearch.trim();if(q)f.q=q;if(filterChannel.value)f.channel=filterChannel.value;if(filterMinW.value)f.min_width=filterMinW.value;if(filterMaxW.value)f.max_width=filterMaxW.value;if(filterMinH.value)f.min_height=filterMinH.value;if(filterMaxH.value)f.max_height=filterMaxH.value;if(filterRatio.value)f.ratio=filterRatio.value;if(filterDateFrom.value)f.date_from=filterDateFrom.value;if(filterDateTo.value)f.date_to=filterDateTo.value;if(favOnly)f.favorite=1;if(untaggedOnly)f.untagged=1;if(currentTags.length)f.tag=currentTags.join(',');return f;}
function updateFilterCount(){var f=currentFilters();var n=0;['q','channel','min_width','max_width','min_height','max_height','ratio','date_from','date_to','favorite','untagged','tag'].forEach(function(k){if(f[k])n++;});activeFilterCount=n;if(n>0){filterBadge.hidden=false;filterBadge.textContent=n;filterToggle.classList.add('active');}else{filterBadge.hidden=true;filterToggle.classList.remove('active');}renderActiveChips();}
function renderActiveChips(){var f=currentFilters();var chips=[];if(f.q)chips.push({label:'搜索: '+f.q,key:'q'});if(f.channel)chips.push({label:'频道: '+f.channel,key:'channel'});var dims=[];if(f.min_width)dims.push('宽≥'+f.min_width);if(f.max_width)dims.push('宽≤'+f.max_width);if(f.min_height)dims.push('高≥'+f.min_height);if(f.max_height)dims.push('高≤'+f.max_height);if(dims.length)chips.push({label:dims.join(' '),key:'dims'});var ratios={landscape:'横图',portrait:'竖图',square:'方形'};if(f.ratio)chips.push({label:'比例: '+(ratios[f.ratio]||f.ratio),key:'ratio'});var dates=[];if(f.date_from)dates.push('从 '+f.date_from);if(f.date_to)dates.push('至 '+f.date_to);if(dates.length)chips.push({label:dates.join(' '),key:'dates'});if(f.tag)chips.push({label:'标签: '+f.tag,key:'tag'});activeFilters.replaceChildren();if(!chips.length){activeFilters.hidden=true;return;}activeFilters.hidden=false;chips.forEach(function(c){var chip=document.createElement('span');chip.className='filter-chip';chip.textContent=c.label;var btn=document.createElement('button');btn.type='button';btn.innerHTML='&times;';btn.title='移除该条件';btn.onclick=function(){removeChip(c.key);};chip.append(btn);activeFilters.append(chip);});}
function removeChip(key){if(key==='q'){currentSearch='';gallerySearch.value='';gallerySearchClear.hidden=true;}else if(key==='channel'){filterChannel.value='';}else if(key==='dims'){filterMinW.value='';filterMaxW.value='';filterMinH.value='';filterMaxH.value='';}else if(key==='ratio'){filterRatio.value='';}else if(key==='dates'){filterDateFrom.value='';filterDateTo.value='';}else if(key==='tag'){currentTags=[];if(typeof buildTagTabs==='function')buildTagTabs(tagList);}updateFilterCount();syncUrl();loadImages(true);}
function renderItems(items){if(!items.length)return;items.forEach(function(item){var card=document.createElement('div');card.className='image-card loading'+(item.favorite?' faved':'');var img=document.createElement('img');img.loading='lazy';img.src=item.thumbnail_url||item.url;img.alt=item.filename||'';img.onload=function(){card.classList.remove('loading');};img.onerror=function(){card.classList.remove('loading');card.classList.add('img-error');};card.dataset.id=String(item.id);card._item=item;card.tabIndex=0;card.setAttribute('role','button');card.setAttribute('aria-label',(item.filename||'图片')+(item.favorite?'（已收藏）':''));card.onclick=function(){if(card.classList.contains('img-error')){retryImage(card,img,item);return;}if(selMode){toggleSel(item,card);}else{openLightbox(allItems.indexOf(item));}};card.onkeydown=function(ev){if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();card.click();}};var favBtn=document.createElement('button');favBtn.className='fav-btn'+(item.favorite?' on':'');favBtn.title=item.favorite?'取消收藏':'收藏';favBtn.setAttribute('aria-label',favBtn.title);favBtn.textContent=item.favorite?'\u2605':'\u2606';favBtn.onclick=function(ev){ev.stopPropagation();toggleFav(item,card,favBtn);};var meta=document.createElement('div');meta.className='card-meta';var dims='';if(item.width&&item.height)dims=item.width+'×'+item.height+' · ';meta.textContent=dims+(item.channel||'');var tagBtn=document.createElement('button');tagBtn.className='tag-btn';tagBtn.title='编辑标签';tagBtn.setAttribute('aria-label','编辑标签');tagBtn.textContent='✎';tagBtn.onclick=function(ev){ev.stopPropagation();openTagModal(item,card);};card.append(img,favBtn,tagBtn,meta);refreshCardTags(card,item);grid.append(card);});}
var _tagModalEl=null;
function closeTagModal(){if(!_tagModalEl||!_tagModalEl.classList.contains('open'))return;_tagModalEl.classList.remove('open');var rf=_tagModalEl._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}_tagModalEl._returnFocus=null;}
function openTagModal(item,card){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('input').value='';_tagModalEl.querySelector('.tm-title').textContent='编辑标签 #'+item.id;_tagModalEl._item=item;_tagModalEl._card=card;_tagModalEl._batch=false;_tagModalEl._mode='set';renderTmCurrent(item.tags);_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');setTimeout(function(){_tagModalEl.querySelector('input').focus();},30);}
function openSelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量添加标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
function renderTmCurrent(tags){var box=_tagModalEl.querySelector('.tm-current');if(!box)return;box.innerHTML='';var parts=String(tags||'').split(',').map(function(s){return s.trim();}).filter(Boolean);if(!parts.length){box.style.display='none';return;}box.style.display='';var label=document.createElement('span');label.className='tm-cur-label';label.textContent='当前标签：';box.append(label);parts.forEach(function(t){var c=document.createElement('span');c.className='tm-chip';c.textContent=t;var x=document.createElement('button');x.className='tm-chip-x';x.type='button';x.textContent='×';x.title='删除标签 '+t;x.onclick=function(ev){ev.stopPropagation();removeSingleTag(t);};c.append(x);box.append(c);});}
function removeSingleTag(tag){var item=_tagModalEl._item;if(!item)return;postTags({id:item.id,tags:tag,mode:'remove'}).then(function(d){item.tags=d.data.tags||'';renderTmCurrent(item.tags);if(_tagModalEl._card)refreshCardTags(_tagModalEl._card,item);}).catch(function(e){notify('删除标签失败：'+e.message,'error');});}
function openSelDelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量删除标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._mode='remove';var box=_tagModalEl.querySelector('.tm-current');if(box)box.style.display='none';_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
function galleryWrite(path,payload){return fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},body:JSON.stringify(payload)}).then(async function(r){var d=await r.json();if(!r.ok)throw new Error(d.detail||'操作失败');return d;});}
function postTags(payload){return galleryWrite('/api/gallery/tags',payload);}
function buildTagModal(){
  _tagModalEl=document.createElement('div');_tagModalEl.className='tag-modal';
  _tagModalEl.innerHTML='<div class="tag-modal-box" role="dialog" aria-modal="true" aria-labelledby="tmTitle"><h4 class="tm-title" id="tmTitle">编辑标签</h4><p class="tm-hint">逗号分隔多个标签，如：黑丝,美乳</p><div class="tm-current"></div><input type="text" placeholder="输入标签，逗号分隔"><div class="tm-actions"><button class="tm-cancel">取消</button><button class="tm-save">保存</button></div></div>';
  _tagModalEl.querySelector('.tm-cancel').onclick=closeTagModal;
  _tagModalEl.onclick=function(ev){if(ev.target===_tagModalEl)closeTagModal();};
  _tagModalEl.querySelector('.tm-save').onclick=function(){
    var saveBtn=_tagModalEl.querySelector('.tm-save');
    var mode=_tagModalEl._mode||'set';
    var val=_tagModalEl.querySelector('input').value.split(',').map(function(s){return s.trim();}).filter(Boolean).join(',');
    if(!val){closeTagModal();return;}
    if(_tagModalEl._batch){
      var ids=_tagModalEl._batchIds;
      if(!ids.length){closeTagModal();return;}
      saveBtn.disabled=true;saveBtn.textContent='处理中...';
      // allSettled：部分失败时如实汇报成功/失败数量，不整批报错
      Promise.allSettled(ids.map(function(id){return postTags({id:id,tags:val,mode:mode});})).then(function(rs){
        var ok=rs.filter(function(r){return r.status==='fulfilled';}).length,fail=rs.length-ok;
        saveBtn.disabled=false;saveBtn.textContent='保存';_tagModalEl._batch=false;_tagModalEl._mode='set';
        if(!ok){notify('操作失败'+(fail?'（'+fail+' 张）':''),'error');return;}
        if(fail)notify((mode==='remove'?'删除':'添加')+'标签：成功 '+ok+' 张，失败 '+fail+' 张','error');
        else notify(mode==='remove'?'已为 '+ok+' 张图片删除标签':'已为 '+ok+' 张图片添加标签','success');
        closeTagModal();setSelMode(false);loadImages(true);
      });
      return;
    }
    var item=_tagModalEl._item,card=_tagModalEl._card;
    postTags({id:item.id,tags:val,mode:mode}).then(function(d){item.tags=d.data.tags||'';refreshCardTags(card,item);closeTagModal();}).catch(function(e){notify('操作失败：'+e.message,'error');});
  };
  document.body.appendChild(_tagModalEl);
}
document.addEventListener('keydown',function(ev){if(ev.key==='Escape')closeTagModal();});
function refreshCardTags(card,item){var old=card.querySelector('.card-tags');if(old)old.remove();if(!item.tags)return;var tg=document.createElement('div');tg.className='card-tags';item.tags.split(',').forEach(function(t){if(!t)return;var s=document.createElement('span');s.className='card-tag';s.textContent=t;s.onclick=function(ev){ev.stopPropagation();gallerySearch.value=t;applySearch();};tg.append(s);});card.append(tg);}
function retryImage(card,img,item){card.classList.remove('img-error');card.classList.add('loading');img.src='';img.src=item.thumbnail_url||item.url;}
function toggleFav(item,card,btn){var fav=item.favorite?0:1;galleryWrite('/api/gallery/favorite',{id:item.id,favorite:fav}).then(function(){item.favorite=fav;if(btn){btn.classList.toggle('on',!!fav);btn.textContent=fav?'\u2605':'\u2606';btn.title=fav?'取消收藏':'收藏';}if(card)card.classList.toggle('faved',!!fav);if(favOnly&&!fav){if(card)card.remove();}}).catch(function(e){notify('操作失败: '+e.message,'error');});}
var selMode=false,selSet=new Set(),selToggle=$('selToggle'),selBar=$('selBar'),selCount=$('selCount'),selDelete=$('selDelete'),selCancel=$('selCancel'),selTag=$('selTag'),selDelTag=$('selDelTag'),selFav=$('selFav'),selUnfav=$('selUnfav');
async function batchFavorite(fav){
  if(!selSet.size)return;
  var ids=Array.from(selSet);
  selFav.disabled=selUnfav.disabled=true;
  try{
    // allSettled：部分失败时如实汇报成功/失败数量
    var results=await Promise.allSettled(ids.map(function(id){return galleryWrite('/api/gallery/favorite',{id:id,favorite:fav});}));
    var okSet=new Set(ids.filter(function(id,i){return results[i].status==='fulfilled';}));
    var failed=ids.length-okSet.size;
    Array.from(grid.children).forEach(function(c){
      var it=c._item;
      if(it&&okSet.has(it.id)){it.favorite=fav;c.classList.toggle('faved',!!fav);var b=c.querySelector('.fav-btn');if(b){b.classList.toggle('on',!!fav);b.textContent=fav?'★':'☆';b.title=fav?'取消收藏':'收藏';}}
    });
    if(failed)notify('已'+(fav?'收藏':'取消收藏')+' '+okSet.size+' 张，失败 '+failed+' 张','error');
    else notify('已'+(fav?'收藏':'取消收藏')+' '+okSet.size+' 张','success');
    if(okSet.size){
      if(favOnly&&!fav){Array.from(grid.children).forEach(function(c){var it=c._item;if(it&&okSet.has(it.id))c.remove();});}
      setSelMode(false);
    }
  }finally{selFav.disabled=selUnfav.disabled=false;}
}
if(selFav)selFav.addEventListener('click',function(){batchFavorite(1);});
if(selUnfav)selUnfav.addEventListener('click',function(){batchFavorite(0);});
function setSelMode(on){selMode=on;if(!on)selSet.clear();document.body.classList.toggle('sel-mode',on);if(selBar)selBar.hidden=false;var sa=document.getElementById('selActions');if(sa)sa.hidden=!on;if(selToggle){selToggle.classList.toggle('active',on);selToggle.textContent=on?'完成':'选择';}updateSelCount();if(!on)Array.from(grid.children).forEach(function(c){c.classList.remove('sel');});}
function toggleSel(item,card){if(selSet.has(item.id)){selSet.delete(item.id);card.classList.remove('sel');}else{selSet.add(item.id);card.classList.add('sel');}updateSelCount();}
function updateSelCount(){if(selCount)selCount.textContent='已选 '+selSet.size+' 张';}
var selDrag=false,selDragTimer=null,selDragBox=null,selDragStart=null,justDragged=false;
function gridPDown(ev){if(ev.pointerType!=='mouse'||ev.button!==0)return;var t=ev.target;if(t.closest&&t.closest('a,button,input,textarea,.fav-btn,.tag-btn,.card-tags,.sel-bar,.category-tab,.tag-tab'))return;selDragStart={x:ev.clientX,y:ev.clientY};selDragTimer=setTimeout(function(){selDrag=true;justDragged=true;try{grid.setPointerCapture(ev.pointerId);}catch(_){}if(!selMode)setSelMode(true);document.body.classList.add('sel-dragging');if(!selDragBox){selDragBox=document.createElement('div');selDragBox.className='sel-drag-box';document.body.append(selDragBox);}moveSelDrag(ev.clientX,ev.clientY);},250);}
function moveSelDrag(x,y){var s=selDragStart;if(!selDragBox||!s)return;var l=Math.min(s.x,x),t=Math.min(s.y,y);selDragBox.style.left=l+'px';selDragBox.style.top=t+'px';selDragBox.style.width=Math.abs(x-s.x)+'px';selDragBox.style.height=Math.abs(y-s.y)+'px';}
function gridPMove(ev){if(selDrag)moveSelDrag(ev.clientX,ev.clientY);}
function gridPUp(ev){if(selDragTimer){clearTimeout(selDragTimer);selDragTimer=null;}if(selDrag&&selDragStart){var s=selDragStart;var l=Math.min(s.x,ev.clientX),t=Math.min(s.y,ev.clientY),r=Math.max(s.x,ev.clientX),b=Math.max(s.y,ev.clientY);if(selDragBox){selDragBox.remove();selDragBox=null;}Array.from(grid.children).forEach(function(card){if(!card._item)return;var cr=card.getBoundingClientRect();if(cr.right>l&&cr.left<r&&cr.bottom>t&&cr.top<b){selSet.add(card._item.id);card.classList.add('sel');}});updateSelCount();selDrag=false;selDragStart=null;document.body.classList.remove('sel-dragging');setTimeout(function(){justDragged=false;},0);}else{selDragStart=null;}}
grid.addEventListener('pointerdown',gridPDown);grid.addEventListener('pointermove',gridPMove);grid.addEventListener('pointerup',gridPUp);grid.addEventListener('pointercancel',gridPUp);
document.addEventListener('click',function(ev){if(justDragged){ev.stopPropagation();ev.preventDefault();justDragged=false;}},true);
if(selToggle)selToggle.addEventListener('click',function(){setSelMode(!selMode);});
if(selCancel)selCancel.addEventListener('click',function(){setSelMode(false);});
if(selTag)selTag.addEventListener('click',function(){if(!selSet.size){notify('请先选择图片','info');return;}openSelTagModal();});
if(selDelTag)selDelTag.addEventListener('click',function(){if(!selSet.size){notify('请先选择图片','info');return;}openSelDelTagModal();});
if(selDelete)selDelete.addEventListener('click',function(){
  if(!selSet.size)return;
  var ids=Array.from(selSet);
  var _f=currentFilters?currentFilters():null;var _tag=_f?String(_f.tag||'').trim():'';var _warn=_tag?('将从整个图库删除（移入回收站），不仅是移出「'+_tag+'」标签。'):'删除后移入回收站，7 天内可在管理端恢复。';if(!confirm('确定删除选中的 '+ids.length+' 张图片？\\n'+_warn))return;
  selDelete.disabled=true;selDelete.textContent='删除中...';
  (function(){var sk='';try{sk=sessionStorage.getItem('tg-api-key')||'';}catch(_){sk='';}return fetch('/api/gallery/delete'+(sk?'?key='+encodeURIComponent(sk):''),{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},body:JSON.stringify({ids:ids})});})()
  .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})
  .then(function(d){selDelete.disabled=false;selDelete.textContent='删除选中';
    if(d.data&&d.data.ok&&d.data.ok.length){var okSet=new Set(d.data.ok.map(String));allItems=allItems.filter(function(it){return !okSet.has(String(it.id));});Array.from(grid.children).forEach(function(c){var id=c.dataset.id;if(id&&okSet.has(id))c.remove();});setSelMode(false);notify('已删除 '+d.data.ok.length+' 张'+(d.data.failed&&d.data.failed.length?('，失败 '+d.data.failed.length+' 张'):''),'success');}
    else{notify('删除失败','error');}
  }).catch(function(e){selDelete.disabled=false;selDelete.textContent='删除选中';notify('操作失败: '+e.message,'error');});
});
function renderAlbums(groups){albumGrid.replaceChildren();grid.hidden=true;albumGrid.hidden=false;if(!groups.length){albumGrid.innerHTML='<p class="grid-empty">没有匹配的相册</p>';return;}groups.forEach(function(g){var card=document.createElement('div');card.className='album-card';card.onclick=function(){enterAlbum(g);};var cover=document.createElement('div');cover.className='album-cover';var img=document.createElement('img');img.loading='lazy';img.src=g.cover;img.alt=g.name;img.onerror=function(){cover.innerHTML='<div style="display:grid;place-items:center;height:100%;color:var(--muted);font-size:.8rem">无封面</div>';};cover.append(img);var badge=document.createElement('span');badge.className='count-badge';badge.textContent=g.count+' 张';cover.append(badge);var info=document.createElement('div');info.className='album-info';var name=document.createElement('strong');name.textContent=g.name;var sub=document.createElement('small');sub.textContent=g.group_by==='date'?'按日期':'来源频道';info.append(name,sub);card.append(cover,info);albumGrid.append(card);});}
function enterAlbum(g){if(g.group_by==='date'){filterDateFrom.value=g.key;filterDateTo.value=g.key;}else{filterChannel.value=g.key;}updateFilterCount();setView('grid');loadImages(true);}
function setView(v){currentView=v;if(v==='album'){viewGridBtn.classList.remove('active');viewAlbumBtn.classList.add('active');viewGridBtn.setAttribute('aria-pressed','false');viewAlbumBtn.setAttribute('aria-pressed','true');loadAlbums();}else{viewAlbumBtn.classList.remove('active');viewGridBtn.classList.add('active');viewAlbumBtn.setAttribute('aria-pressed','false');viewGridBtn.setAttribute('aria-pressed','true');albumGrid.hidden=true;grid.hidden=false;loadImages(true);}}
var albumRequestId=0,albumAbort=null;
async function loadAlbums(){
  if(albumAbort)albumAbort.abort();
  var requestId=++albumRequestId;albumAbort=new AbortController();albumLoading=true;
  albumGrid.textContent='正在加载相册...';
  try{var f=currentFilters();var d=await api('/api/gallery/groups',{category:f.category,q:f.q||'',group_by:'channel'},{signal:albumAbort.signal});
    if(requestId===albumRequestId&&currentView==='album')renderAlbums(d.groups);
  }catch(e){if(requestId===albumRequestId&&e.name!=='AbortError')albumGrid.textContent='加载失败: '+(e.message||'');}
  finally{if(requestId===albumRequestId)albumLoading=false;}
}
var imageRequestId=0,imageAbort=null;
async function loadImages(reset){
  if(!reset&&(loading||noMore))return;
  if(reset&&imageAbort)imageAbort.abort();
  var requestId=++imageRequestId;
  imageAbort=new AbortController();
  loading=true;
  if(reset){grid.replaceChildren();allItems=[];loadedIds.clear();noMore=false;currentPage=1;gridFooter.hidden=true;}
  loadMoreBtn.disabled=true;loadMoreBtn.textContent='加载中...';
  try{
    var f=currentFilters();f.page=currentPage;f.page_size=pageSize;
    var d=await api('/api/gallery',f,{signal:imageAbort.signal});
    if(requestId!==imageRequestId||currentView!=='grid')return;
    totalPages=d.pages||0;
    var newItems=[];
    (d.items||[]).forEach(function(it){var id=it.file_id||it.id;if(!loadedIds.has(id)){loadedIds.add(id);newItems.push(it);allItems.push(it);}});
    if(reset&&newItems.length===0){
  grid.textContent=favOnly?'暂无收藏图片，点击卡片右上角 ★ 收藏':(untaggedOnly?'暂无未标注图片':(currentTags.length?'没有符合标签的图片':'没有符合条件的图片'));
  noMore=true;
}
    else{renderItems(newItems);setAuthBadge('ok');}
    if(currentPage>=totalPages||(d.items||[]).length===0){noMore=true;gridFooter.hidden=true;}
    else{loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载更多';gridFooter.hidden=false;gridProgress.textContent='第 '+currentPage+' / '+totalPages+' 页 · 已加载 '+allItems.length+' 张';currentPage++;}
  }catch(e){
    if(requestId!==imageRequestId||e.name==='AbortError')return;
    if(reset){grid.textContent='加载失败: '+(e.message||'');}
    loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载失败，重试';
  }finally{if(requestId===imageRequestId)loading=false;}
}
function loadNext(){if(!loading&&!noMore)loadImages(false);}
function switchCategory(cat){currentCat=cat;updateActiveTab(cat);updateFilterMeta();syncUrl();if(favOnly){loadImages(true);}else if(currentView==='album'){loadAlbums();}else{loadImages(true);}}
var metaRequestId=0;
async function updateFilterMeta(){var requestId=++metaRequestId;try{var d=await api('/api/gallery/meta',{category:currentCat});if(requestId!==metaRequestId)return;var prev=filterChannel.value;filterChannel.replaceChildren();var o0=document.createElement('option');o0.value='';o0.textContent='全部频道';filterChannel.append(o0);(d.channels||[]).forEach(function(c){var o=document.createElement('option');o.value=c.key;o.textContent=c.name+' ('+c.count+')';filterChannel.append(o);});if(prev)filterChannel.value=prev;if(d.date_min){filterDateFrom.min=d.date_min;filterDateFrom.max=d.date_max;filterDateTo.min=d.date_min;filterDateTo.max=d.date_max;}}catch(_){}}
function openLightbox(idx){lightboxIdx=idx;var item=allItems[idx];if(!item)return;lbImg.src=item.url;lbInfo.textContent=(item.category||'')+' · '+(item.channel||'');lbInfo.title=(item.filename||'');lbCounter.textContent=(idx+1)+' / '+allItems.length;updateLightboxFav();lb.hidden=false;lbPrev.style.visibility=idx>0?'visible':'hidden';lbNext.style.visibility=idx<allItems.length-1?'visible':'hidden';document.body.style.overflow='hidden';lb._returnFocus=document.activeElement;var c=lb.querySelector('.lightbox-close');if(c)c.focus();if(autoplay)startAutoplay();}
function closeLightbox(){lb.hidden=true;lbImg.src='';lbInfo.textContent='';lbCounter.textContent='';lightboxIdx=-1;document.body.style.overflow='';stopAutoplay();lbPlay.textContent='\u25B6';var rf=lb._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}lb._returnFocus=null;}
function navLightbox(dir){var n=lightboxIdx+dir;if(n>=0&&n<allItems.length)openLightbox(n);}
function startAutoplay(){stopAutoplay();if(autoplay&&allItems.length>1)autoplayTimer=setTimeout(function(){navLightbox(1);},4000);}
function stopAutoplay(){clearTimeout(autoplayTimer);autoplayTimer=null;}
function toggleAutoplay(){autoplay=!autoplay;lbPlay.textContent=autoplay?'\u275A\u275A':'\u25B6';lbPlay.title=autoplay?'暂停播放':'自动播放';if(autoplay)startAutoplay();else stopAutoplay();}
function toggleFullscreen(){if(document.fullscreenElement){document.exitFullscreen().catch(function(){});}else{document.documentElement.requestFullscreen().catch(function(){});}}
lb.onclick=function(e){if(e.target===lb)closeLightbox();};
document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!lb.hidden)closeLightbox();if(e.key==='ArrowLeft'&&!lb.hidden)navLightbox(-1);if(e.key==='ArrowRight'&&!lb.hidden)navLightbox(1);if((e.key==='f'||e.key==='F')&&!lb.hidden){e.preventDefault();toggleLightboxFav();}if(e.key===' '&&!lb.hidden){e.preventDefault();toggleAutoplay();}});
loadMoreBtn.addEventListener('click',function(){if(!loading&&!noMore)loadImages(false);});
if('IntersectionObserver' in window){
  var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting&&!loading&&!noMore)loadNext();});},{rootMargin:'700px 0px'});
  io.observe(loadMoreBtn);
}
var backTop=$('backTop');
window.addEventListener('scroll',function(){if(backTop)backTop.hidden=window.scrollY<800;},{passive:true});
if(backTop)backTop.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'});});
catScrollL.addEventListener('click',function(){tabs.scrollBy({left:-260,behavior:'smooth'});});
catScrollR.addEventListener('click',function(){tabs.scrollBy({left:260,behavior:'smooth'});});
tagScrollL.addEventListener('click',function(){tagTabs.scrollBy({left:-260,behavior:'smooth'});});
tagScrollR.addEventListener('click',function(){tagTabs.scrollBy({left:260,behavior:'smooth'});});

filterToggle.addEventListener('click',function(){filterPanel.classList.toggle('open');filterToggle.setAttribute('aria-expanded',filterPanel.classList.contains('open')?'true':'false');});
filterApply.addEventListener('click',function(){updateFilterCount();syncUrl();filterPanel.classList.remove('open');filterToggle.setAttribute('aria-expanded','false');loadImages(true);});
filterReset.addEventListener('click',function(){filterChannel.value='';filterMinW.value='';filterMaxW.value='';filterMinH.value='';filterMaxH.value='';filterRatio.value='';filterDateFrom.value='';filterDateTo.value='';updateFilterCount();syncUrl();filterPanel.classList.remove('open');loadImages(true);});
viewGridBtn.addEventListener('click',function(){if(currentView!=='grid')setView('grid');});
viewAlbumBtn.addEventListener('click',function(){if(currentView!=='album')setView('album');});
function setBgMsg(t,k){bgMsg.textContent=t;bgMsg.className='hint '+(k||'');}
async function randomBg(show){if(!bgCat.value){if(show)setBgMsg('请先选择背景分类','error');return;}bgBtn.disabled=true;if(show)setBgMsg('正在更换...');try{var d=await api('/api/image',{type:bgCat.value});var pre=new Image();await new Promise(function(ok,fail){pre.onload=ok;pre.onerror=function(){fail(new Error('加载失败'));};pre.src=d.data.url;});pageBackdrop.style.backgroundImage='url("'+d.data.url.replaceAll('"','%22')+'")';pageBackdrop.classList.add('visible');sessionStorage.setItem('gallery-bg-cat',bgCat.value);if(show)setBgMsg('已更换','success');}catch(e){if(show)setBgMsg(e.message,'error');}finally{bgBtn.disabled=false;scheduleBg();}}
var bgTimer=null;
function scheduleBg(){clearTimeout(bgTimer);if(!bgCat.value||bgPaused)return;bgTimer=setTimeout(function(){if(document.hidden){scheduleBg();return;}randomBg(false);},15000+Math.random()*15000);}
function updateBgPause(){bgPauseBtn.textContent=bgPaused?'\u25B6':'\u275A\u275A';bgPauseBtn.title=bgPaused?'继续自动切换':'暂停自动切换';bgAutoNote.textContent=bgPaused?'已暂停自动切换（点击 ▶ 继续）':'背景每 15-30 秒自动切换';if(!bgPaused)scheduleBg();}
bgRefresh.onclick=loadCategories;bgBtn.onclick=function(){randomBg(true);};
bgPauseBtn.onclick=function(){bgPaused=!bgPaused;if(!bgPaused)randomBg(false);else clearTimeout(bgTimer);updateBgPause();};
bgCat.onchange=function(){sessionStorage.setItem('gallery-bg-cat',bgCat.value);randomBg(true);};
function setSettingsOpen(o){bgSettings.hidden=!o;settingsToggle.setAttribute('aria-expanded',String(o));}
settingsToggle.onclick=function(e){e.stopPropagation();setSettingsOpen(bgSettings.hidden);};
bgSettings.onclick=function(e){e.stopPropagation();};
document.addEventListener('click',function(){setSettingsOpen(false);});
var lbPlay=$('lightboxPlay'),lbCounter=$('lightboxCounter'),lbFav=$('lightboxFav');
function updateLightboxFav(){var item=allItems[lightboxIdx];if(lbFav&&item){lbFav.textContent=item.favorite?'★':'☆';lbFav.classList.toggle('on',!!item.favorite);lbFav.title=item.favorite?'取消收藏 (F)':'收藏 (F)';}}
function toggleLightboxFav(){var item=allItems[lightboxIdx];if(!item)return;var fav=item.favorite?0:1;galleryWrite('/api/gallery/favorite',{id:item.id,favorite:fav}).then(function(){item.favorite=fav;updateLightboxFav();var card=Array.from(grid.children).find(function(c){return c._item===item;});if(card){card.classList.toggle('faved',!!fav);var b=card.querySelector('.fav-btn');if(b){b.classList.toggle('on',!!fav);b.textContent=fav?'★':'☆';}}notify(fav?'已收藏':'已取消收藏','success');}).catch(function(e){notify('操作失败: '+e.message,'error');});}
async function loadCategories(){try{var d=await api('/api/stats/analytics',{days:14});var cats=d.categories;bgCat.replaceChildren();bgCat.add(new Option('全部分类',''));cats.forEach(function(c){bgCat.add(new Option(c.name+' \u00b7 '+c.count.toLocaleString()+'张 \u00b7 '+fmtBytes(c.size_bytes),c.name));});bgCat.disabled=false;buildTabs(cats);updateFilterMeta();if(cats.length>0){if(!currentCat){switchCategory('');}else{updateActiveTab(currentCat);if(currentView==='album')loadAlbums();else loadImages(true);}}else{grid.innerHTML='<p class="grid-empty">图库中还没有分类</p>';gridFooter.hidden=true;}setBgMsg(cats.length+' 个分类已加载','success');var saved=sessionStorage.getItem('gallery-bg-cat');if(saved&&cats.some(function(c){return c.name===saved;})){bgCat.value=saved;randomBg(false);}}catch(e){setBgMsg(e.message,'error');var m=e.message||'';if(/登录|API Key/.test(m)){setAuthBadge('no');grid.innerHTML='<p class="grid-empty">需要登录：<a href="/admin">前往管理控制台登录</a> 后即可浏览图库</p>';}else{grid.innerHTML='<p class="grid-empty">加载失败: '+m+'</p>';}gridFooter.hidden=true;}}
// 支持 URL 参数直达分类：/gallery?category=coser
var urlCat=(new URLSearchParams(location.search)).get("category")||"";
var urlTag=(new URLSearchParams(location.search)).get("tag")||"";if(urlTag){currentTags=String(urlTag).split(",").filter(Boolean);}
if(urlCat){currentCat=urlCat;}
var urlFav=(new URLSearchParams(location.search)).get("fav")==="1";
var urlUntag=(new URLSearchParams(location.search)).get("untagged")==="1";
if(urlFav)favOnly=true;
if(urlUntag)untaggedOnly=true;
// 恢复完整筛选状态（搜索/频道/尺寸/比例/日期）
(function(){var q=new URLSearchParams(location.search);var v;
if(v=q.get("q")){currentSearch=v;gallerySearch.value=v;gallerySearchClear.hidden=false;}
if(v=q.get("channel"))filterChannel.value=v;
if(v=q.get("min_w"))filterMinW.value=v;
if(v=q.get("max_w"))filterMaxW.value=v;
if(v=q.get("min_h"))filterMinH.value=v;
if(v=q.get("max_h"))filterMaxH.value=v;
if(v=q.get("ratio"))filterRatio.value=v;
if(v=q.get("from"))filterDateFrom.value=v;
if(v=q.get("to"))filterDateTo.value=v;})();
window.openLightbox=openLightbox;window.closeLightbox=closeLightbox;window.navLightbox=navLightbox;window.toggleAutoplay=toggleAutoplay;window.toggleFullscreen=toggleFullscreen;window.toggleLightboxFav=toggleLightboxFav;
loadTagTabs();
loadCategories();
})();
function makeCaret(){var s=document.createElement('span');s.className='tag-caret';s.textContent='\u25be';return s;}
(function(){var tg=document.getElementById('tagToggle');if(!tg)return;tg.addEventListener('click',function(){
  var b=document.getElementById('tagBar');if(!b)return;
  b.hidden=!b.hidden;tg.classList.toggle('active',!b.hidden);
  tg.setAttribute('aria-expanded',b.hidden?'false':'true');
});})();
</script>
</body>
</html>
"""
