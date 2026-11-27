GALLERY_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark light">
<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<title>TG 私人图库</title>
<script src="/ui-theme.js"></script>
<script>if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){})}</script>
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<style>
/* 页面专属样式（图库）：瀑布流/筛选/灯箱/选择模式；颜色全部来自 tokens/ui 令牌 */
*{box-sizing:border-box}
body{margin:0;min-height:100vh;color:var(--text-main);background:radial-gradient(ellipse 60% 42% at 15% 0%,color-mix(in srgb,var(--accent) 13%,transparent),transparent 60%),radial-gradient(ellipse 50% 40% at 85% 8%,color-mix(in srgb,var(--info) 9%,transparent),transparent 60%),radial-gradient(ellipse 60% 50% at 50% 115%,color-mix(in srgb,var(--chart-6) 10%,transparent),transparent 60%),var(--bg-base);font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif}
button,input,select{font:inherit}
.page-backdrop{position:fixed;inset:0;z-index:var(--z-backdrop);pointer-events:none;background-position:center;background-size:cover;opacity:0;transform:scale(1.035);transition:opacity 700ms var(--ease-out),background-image 300ms var(--ease-out)}
.page-backdrop::after{content:"";position:absolute;inset:0;background:linear-gradient(180deg,color-mix(in srgb,var(--bg-base) 55%,transparent),color-mix(in srgb,var(--bg-base) 20%,transparent)),linear-gradient(to bottom,color-mix(in srgb,var(--bg-base) 5%,transparent),color-mix(in srgb,var(--bg-base) 35%,transparent));backdrop-filter:blur(2px)}
[data-theme="light"] .page-backdrop::after{background:linear-gradient(180deg,color-mix(in srgb,var(--bg-base) 50%,transparent),color-mix(in srgb,var(--bg-base) 15%,transparent)),linear-gradient(to bottom,color-mix(in srgb,var(--bg-base) 4%,transparent),color-mix(in srgb,var(--bg-base) 30%,transparent))}
.page-backdrop.visible{opacity:.96}
/* .skip-link 全站唯一定义在 ui.css（H5：页内副本 z 低于顶栏，聚焦后不可见） */

/* ── 布局骨架：吸顶簇（头部+分类条+标签条） ── */
.shell{position:relative;z-index:var(--z-content);display:flex;flex-direction:column;width:min(2400px,calc(100% - var(--space-8)));min-height:100svh;margin:0 auto;padding:var(--space-5) 0 96px}
body.sel-mode .shell{padding-bottom:156px}
.gallery-sticky{position:sticky;top:0;z-index:var(--z-sticky);/* 吸顶层基准 60，弹窗 1000+ 在其上（注释口径见 ui.css） */display:flex;flex-direction:column;gap:var(--space-3);padding-top:var(--space-3);background:var(--bg-base);border-bottom:1px solid var(--border);box-shadow:var(--shadow-2)}
/* 图库页顶栏不吸顶：筛选簇自行吸顶（避免双层粘叠） */
.ui-topbar{position:static}
.gallery-sticky header{display:flex;justify-content:space-between;align-items:center;gap:var(--space-4);padding:10px var(--space-4);border:1px solid var(--border);border-radius:var(--radius-lg);background:var(--bg-base);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);box-shadow:var(--shadow-1)}
.brand{display:flex;align-items:center;gap:var(--space-3)}
.mark{display:grid;place-items:center;width:36px;height:36px;border-radius:var(--radius-md);color:var(--btn-primary-text);background:var(--grad);box-shadow:var(--shadow-1)}
.mark svg{width:19px;height:19px}
h1{margin:0;font-size:clamp(var(--fs-16),2.2vw,var(--fs-20));letter-spacing:.04em;font-weight:700}
.subtitle{margin:2px 0 0;color:var(--text-sub);font-size:var(--fs-12)}
.header-actions{--gallery-control-h:38px;display:flex;align-items:center;gap:var(--space-2)}
.theme-toggle-btn,.settings-trigger{display:grid;place-items:center;width:var(--gallery-control-h,38px);height:var(--gallery-control-h,38px);color:var(--text-main);border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer;font-size:var(--fs-14);flex:none;transition:background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.theme-toggle-btn:hover,.settings-trigger:hover{background:var(--soft);border-color:color-mix(in srgb,var(--accent) 40%,var(--border))}
.settings-trigger svg{width:18px;height:18px}
.settings-wrap{position:relative}
.settings-popover{position:absolute;z-index:var(--z-popover);top:calc(100% + 10px);right:0;width:min(340px,calc(100vw - 22px));padding:var(--space-5);border:1px solid var(--border);border-radius:var(--radius-lg);background:color-mix(in srgb,var(--bg-base) 94%,var(--text-main));box-shadow:var(--shadow-3)}
.settings-popover[hidden]{display:none}
.section-label{margin:0 0 var(--space-4);font-size:var(--fs-12);color:var(--text-sub);letter-spacing:.16em;text-transform:uppercase;font-weight:650}
.field{margin-bottom:var(--space-4)}
.field label{display:block;margin-bottom:var(--space-2);color:var(--text-sub);font-size:var(--fs-13)}
.input-row{display:flex;gap:var(--space-2)}
/* M20：背景行两个按钮的宽度分工原是内联 style，收进规则里。 */
.input-row .bg-random{flex:1}
.input-row .bg-pause{flex:0 0 46px;font-size:var(--fs-16)}
input,select{width:100%;height:42px;border:1px solid var(--border);border-radius:var(--radius-md);outline:none;color:var(--text-main);background:var(--soft);padding:0 var(--space-3);transition:border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
select{padding:0 var(--space-8) 0 var(--space-3)}
input:focus,select:focus{border-color:color-mix(in srgb,var(--accent) 60%,var(--border));box-shadow:0 0 0 3px var(--accent-soft)}
.icon-button{flex:0 0 42px;height:42px;color:var(--text-sub);background:var(--soft);border:0;border-radius:var(--radius-md);cursor:pointer;font-size:var(--fs-16)}
.icon-button:hover{color:var(--text-main);background:var(--fill-track)}
.secondary{width:100%;height:42px;color:var(--text-main);font-weight:600;border:1px solid var(--border);background:var(--soft);border-radius:var(--radius-md);cursor:pointer}
.secondary:hover{border-color:color-mix(in srgb,var(--accent) 40%,var(--border))}
.hint{min-height:36px;margin:var(--space-3) 0 0;color:var(--text-sub);font-size:var(--fs-13);line-height:1.55}
.hint.error{color:var(--danger)}.hint.success{color:var(--success)}
.auto-note{margin:var(--space-3) 0 0;color:var(--text-weak);text-align:center;font-size:var(--fs-12)}

/* ── 工具栏：搜索 / 分类 / 标签 / 视图 ── */
.gallery-tools{display:flex;align-items:center;gap:var(--space-3);flex:1;justify-content:flex-end;max-width:520px;min-width:0}
.gallery-search{position:relative;display:flex;align-items:center;flex:1;width:100%;min-width:0}
.gallery-search input{flex:1 1 0;width:0;min-width:0;height:var(--gallery-control-h);padding:0 var(--space-3) 0 38px;background:var(--bg-raised);border-color:var(--border);font-size:var(--fs-13)}
.gallery-search::before{content:"⌕";position:absolute;left:13px;z-index:var(--z-content);color:var(--text-weak);font-size:var(--fs-16)}
.gallery-search input:focus{border-color:color-mix(in srgb,var(--accent) 55%,var(--border))}
.gallery-search button{display:inline-flex;align-items:center;justify-content:center;flex:none;height:var(--gallery-control-h);margin-left:var(--space-2);padding:0 15px;border:0;border-radius:var(--radius-md);color:var(--btn-primary-text);background:var(--grad);cursor:pointer;font-weight:700;font-size:var(--fs-13);line-height:1}
.gallery-search-clear{height:var(--gallery-control-h);padding:0 var(--space-3);color:var(--text-sub);border:1px solid var(--border);border-radius:var(--radius-md);background:var(--bg-raised);cursor:pointer;font-size:var(--fs-12)}
.category-bar{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;background:var(--bg-base)}
.category-bar .category-tabs{flex:1 1 auto;min-width:0;margin-bottom:0}
.category-bar .filter-toggle,.category-bar .view-toggle{flex:none}
.category-tabs{display:flex;gap:var(--space-2);overflow-x:auto;padding-bottom:2px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
.category-tabs::-webkit-scrollbar{display:none}
.category-tab{flex:none;height:32px;display:inline-flex;align-items:center;padding:0 var(--space-4);border:1px solid var(--border);border-radius:var(--radius-pill);color:var(--text-sub);background:transparent;cursor:pointer;font-size:var(--fs-13);font-weight:550;white-space:nowrap;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out);user-select:none}
.category-tab.active{color:var(--btn-primary-text);background:var(--grad);border-color:transparent;box-shadow:var(--shadow-1)}
.category-tab:hover:not(.active){background:var(--soft);color:var(--text-main)}
.category-tab.fav-tab{color:var(--chart-3);border-color:color-mix(in srgb,var(--chart-3) 45%,var(--border));background:color-mix(in srgb,var(--chart-3) 12%,transparent)}
.category-tab.fav-tab.active{background:var(--grad);color:var(--btn-primary-text)}
.tag-bar{display:flex;align-items:center;gap:var(--space-2);background:var(--bg-base)}
.tag-bar .tag-tabs{flex:1 1 auto;min-width:0;margin-bottom:0}
.tag-tabs{display:flex;gap:var(--space-2);overflow-x:auto;padding:4px 0 2px;-webkit-overflow-scrolling:touch;scrollbar-width:none}
.tag-tabs::-webkit-scrollbar{display:none}
.tag-tabs-head{flex:none;font-size:var(--fs-12);color:var(--text-weak);padding:7px 4px 7px 0;display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.tag-tab{flex:none;height:30px;display:inline-flex;align-items:center;padding:0 var(--space-3);border:1px solid var(--border);border-radius:var(--radius-pill);color:var(--text-sub);background:transparent;cursor:pointer;font-size:var(--fs-12);white-space:nowrap;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out);user-select:none}
.tag-tab.active{color:var(--btn-primary-text);background:var(--grad);border-color:transparent}
.tag-tab:hover:not(.active){background:var(--soft);color:var(--text-main)}
.tag-tab .tag-cnt{opacity:.65;font-size:var(--fs-11);margin-left:3px}
.tag-toggle{flex:none;height:32px;padding:0 var(--space-3);display:inline-flex;align-items:center;gap:6px;color:var(--text-sub);border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer;font-size:var(--fs-12);white-space:nowrap;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out);user-select:none}
.tag-toggle:hover{color:var(--text-main);border-color:color-mix(in srgb,var(--accent) 45%,var(--border))}
.tag-toggle.active{color:var(--btn-primary-text);background:var(--grad);border-color:transparent}
.tag-toggle .tag-caret{transition:transform 180ms var(--ease-out);font-size:var(--fs-11)}
.tag-toggle.active .tag-caret{transform:rotate(180deg)}
.tag-bar[hidden]{display:none}
.tab-scroll-btn{flex:none;position:relative;width:32px;height:32px;display:grid;place-items:center;color:var(--text-sub);border:1px solid var(--border);border-radius:var(--radius-md);background:var(--bg-base);cursor:pointer;font-size:var(--fs-12);line-height:1;padding:0;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out)}
.tab-scroll-btn::after{content:'';position:absolute;inset:-5px}
.tab-scroll-btn:hover{color:var(--text-main);background:var(--soft)}
.tab-scroll-btn:disabled{opacity:.35;cursor:default}
.view-toggle{display:flex;gap:4px;padding:2px;border:1px solid var(--border);border-radius:var(--radius-md);background:var(--soft)}
.view-toggle button{width:40px;height:28px;display:grid;place-items:center;color:var(--text-sub);border:0;border-radius:var(--radius-sm);background:transparent;cursor:pointer;font-size:var(--fs-14);transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out)}
.view-toggle button.active{color:var(--btn-primary-text);background:var(--grad)}
.filter-toggle{height:32px;padding:0 13px;display:inline-flex;align-items:center;gap:7px;color:var(--text-main);border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer;font-size:var(--fs-12);font-weight:600;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.filter-toggle.active{color:var(--btn-primary-text);background:var(--grad);border-color:transparent}
.filter-toggle .badge{margin-left:2px;padding:1px 7px;border-radius:var(--radius-pill);background:var(--accent-soft);color:var(--accent);font-size:var(--fs-12);font-weight:700}
.filter-toggle.active .badge{background:color-mix(in srgb,var(--bg-base) 25%,transparent);color:inherit}
.sel-toggle-btn{height:32px;padding:0 var(--space-4);color:var(--text-main);border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer;font-size:var(--fs-12);font-weight:600;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out)}
.sel-toggle-btn:hover{background:var(--soft)}
.sel-toggle-btn.active{color:var(--btn-primary-text);background:var(--grad);border-color:transparent}
.filter-panel{display:none;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:var(--space-4);margin:-4px 0 var(--space-4);padding:var(--space-4);border:1px solid var(--border);border-radius:var(--radius-lg);background:var(--bg-raised)}
.filter-panel.open{display:grid}
.filter-panel .f-label{display:block;margin-bottom:7px;color:var(--text-sub);font-size:var(--fs-12);font-weight:600}
.filter-panel input,.filter-panel select{height:38px;font-size:var(--fs-13)}
.filter-actions{display:flex;gap:var(--space-2);grid-column:1/-1;margin-top:var(--space-1)}
.filter-actions .primary{flex:1;height:40px;color:var(--btn-primary-text);font-weight:700;border:0;border-radius:var(--radius-md);background:var(--grad);cursor:pointer}
.filter-actions .reset{flex:1;height:40px;color:var(--text-sub);font-weight:600;border:1px solid var(--border);border-radius:var(--radius-md);background:transparent;cursor:pointer}
.filter-actions .reset:hover{color:var(--text-main)}
.active-filters{display:flex;flex-wrap:wrap;gap:var(--space-2);margin:-2px 0 var(--space-3)}
.filter-chip{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:var(--radius-pill);color:var(--accent);border:1px solid color-mix(in srgb,var(--accent) 35%,transparent);background:var(--accent-soft);font-size:var(--fs-12)}
.filter-chip button{margin:0;padding:0;border:0;background:none;color:var(--text-sub);cursor:pointer;font-size:var(--fs-14);line-height:1}
.filter-chip button:hover{color:var(--danger)}
.filter-chip.ui-clear-all{cursor:pointer;color:var(--text-sub);background:transparent;border-style:dashed}

/* ── 瀑布流网格与卡片（grid-row-span 机制不动，仅统一间距/圆角/浮层） ── */
.image-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));grid-auto-rows:1px;column-gap:var(--space-3);margin-bottom:var(--space-2);min-height:200px}
.image-card{align-self:start;position:relative;overflow:hidden;cursor:pointer;background:var(--bg-raised);border:1px solid var(--border);border-radius:var(--radius-md);transition:transform var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
.image-card:hover{transform:translateY(-2px);border-color:color-mix(in srgb,var(--accent) 55%,var(--border));box-shadow:var(--shadow-3);z-index:var(--z-card-hover)}
.image-card:active{transform:translateY(0) scale(.995)}
.image-card img{width:100%;height:100%;object-fit:cover;display:block;transition:transform 350ms var(--ease-out);color:transparent}
.image-card:hover img{transform:scale(1.03)}
/* 悬浮信息层：尺寸/频道/时间 + 标签 chips */
.image-card .m-overlay{position:absolute;left:0;right:0;bottom:0;z-index:var(--z-content);display:flex;flex-direction:column;gap:5px;padding:26px 10px 9px;font-size:var(--fs-11);color:var(--text-main);background:linear-gradient(transparent,color-mix(in srgb,var(--bg-base) 88%,transparent));opacity:0;transform:translateY(4px);transition:opacity var(--dur-fast) var(--ease-out),transform var(--dur-fast) var(--ease-out);pointer-events:none}
.image-card:hover .m-overlay,.image-card:focus-within .m-overlay{opacity:1;transform:none}
.image-card .card-meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
@media(hover:none){.image-card .m-overlay{opacity:1;transform:none}}
.image-card.loading{animation:shimmer 1.5s infinite;background:linear-gradient(90deg,var(--soft) 25%,var(--fill-track) 50%,var(--soft) 75%);background-size:200% 100%}
.image-card.img-error::before{content:'加载失败 · 点击重试';position:absolute;inset:0;display:grid;place-items:center;color:var(--text-sub);font-size:var(--fs-12);background:var(--soft);pointer-events:none}
@keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
.fav-btn,.tag-btn{position:absolute;top:8px;z-index:var(--z-card-badge);width:32px;height:32px;border-radius:50%;border:1px solid color-mix(in srgb,var(--text-main) 30%,transparent);background:color-mix(in srgb,var(--bg-base) 55%,transparent);backdrop-filter:blur(6px);color:var(--text-main);font-size:var(--fs-16);line-height:1;cursor:pointer;display:grid;place-items:center;opacity:0;transition:opacity var(--dur-fast) var(--ease-out),background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.fav-btn{right:8px}
.tag-btn{right:46px;font-size:var(--fs-14)}
.image-card:hover .fav-btn,.image-card:hover .tag-btn{opacity:1}
.fav-btn:hover,.tag-btn:hover{background:color-mix(in srgb,var(--bg-base) 78%,transparent);border-color:color-mix(in srgb,var(--text-main) 50%,transparent)}
.fav-btn.on{opacity:1;color:var(--chart-3);border-color:color-mix(in srgb,var(--chart-3) 60%,transparent)}
.image-card.faved{border-color:color-mix(in srgb,var(--chart-3) 50%,transparent)}
.image-card:focus-within .fav-btn,.image-card:focus-within .tag-btn{opacity:1}
@media(max-width:640px){.fav-btn,.tag-btn{opacity:1}}
.card-tags{display:flex;flex-wrap:wrap;gap:4px;pointer-events:auto}
.card-tag{font-size:var(--fs-11);color:var(--accent-hover);border:1px solid color-mix(in srgb,var(--accent) 40%,transparent);border-radius:var(--radius-pill);padding:2px 8px;cursor:pointer;background:color-mix(in srgb,var(--bg-base) 55%,transparent);transition:background var(--dur-fast) var(--ease-out)}
.card-tag:hover{background:var(--accent-soft);color:var(--text-main)}

/* ── 选择模式 ── */
.sel-mode .image-card{cursor:crosshair}
.sel-mode .image-card.sel{outline:2px solid var(--accent);outline-offset:-2px;box-shadow:0 0 0 3px var(--accent-soft)}
.sel-mode .image-card.sel::after{content:"✓";position:absolute;top:10px;right:10px;z-index:var(--z-card-hover);display:grid;place-items:center;width:26px;height:26px;border-radius:50%;color:var(--btn-primary-text);background:var(--accent);font-size:var(--fs-14);font-weight:800}
.sel-drag-box{position:fixed;z-index:var(--z-drag);border:1px dashed var(--accent);background:var(--accent-soft);pointer-events:none;border-radius:var(--radius-sm)}
.sel-dragging{user-select:none;-webkit-user-select:none}
.sel-dragging img{pointer-events:none}
/* 选择模式操作栏（历史无样式缺口，本次补齐） */
.sel-bar{position:fixed;left:50%;bottom:calc(18px + var(--safe-b));transform:translateX(-50%);z-index:var(--z-dock);display:flex;align-items:center;gap:var(--space-3);padding:var(--space-3) var(--space-4);border:1px solid var(--border);border-radius:var(--radius-pill);background:color-mix(in srgb,var(--bg-base) 94%,transparent);backdrop-filter:blur(14px);box-shadow:var(--shadow-3)}
.sel-count{color:var(--text-sub);font-size:var(--fs-13);white-space:nowrap}
.sel-actions{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap}
.sel-delete-btn,.sel-tag-btn,.sel-cancel-btn{min-height:36px;padding:0 var(--space-4);border-radius:var(--radius-pill);font-size:var(--fs-12);font-weight:600;cursor:pointer;transition:background var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.sel-delete-btn{color:var(--btn-primary-text);background:var(--danger);border:1px solid transparent}
.sel-delete-btn:hover{filter:brightness(1.08)}
.sel-tag-btn{color:var(--text-main);background:var(--bg-raised);border:1px solid var(--border)}
.sel-tag-btn:hover{border-color:color-mix(in srgb,var(--accent) 45%,var(--border));background:var(--accent-soft)}
.sel-cancel-btn{color:var(--text-sub);background:transparent;border:1px solid var(--border)}
.sel-cancel-btn:hover{color:var(--text-main)}
@media(max-width:760px){.sel-bar{width:calc(100% - var(--space-6));flex-wrap:wrap;justify-content:center}}

/* ── 相册视图 ── */
.album-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:var(--space-4);margin-bottom:var(--space-2);min-height:120px}
.album-card{border-radius:var(--radius-lg);overflow:hidden;cursor:pointer;border:1px solid var(--border);background:var(--bg-panel);transition:transform var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out)}
.album-card:hover{transform:translateY(-2px);border-color:color-mix(in srgb,var(--accent) 50%,var(--border));box-shadow:var(--shadow-3)}
.album-cover{aspect-ratio:4/3;overflow:hidden;background:var(--soft);position:relative}
.album-cover img{width:100%;height:100%;object-fit:cover;display:block;color:transparent}
.album-cover .no-cover{display:grid;place-items:center;height:100%;color:var(--muted);font-size:var(--fs-13)}
.album-cover .count-badge{position:absolute;right:8px;bottom:8px;padding:3px 9px;border-radius:var(--radius-pill);color:var(--text-main);background:color-mix(in srgb,var(--bg-base) 62%,transparent);font-size:var(--fs-12);font-weight:600;backdrop-filter:blur(4px)}
.album-info{padding:10px 12px 12px}
.album-info strong{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:var(--fs-14);color:var(--text-main)}
.album-info small{display:block;margin-top:2px;color:var(--text-sub);font-size:var(--fs-12)}

/* ── 网格容器与页脚 ── */
.gallery-frame{border:1px solid var(--border);border-radius:var(--radius-lg);background:color-mix(in srgb,var(--bg-panel) 55%,transparent);padding:var(--space-3);min-height:120px;margin-bottom:var(--space-3)}
.grid-empty{grid-column:1/-1;display:flex;align-items:center;justify-content:center;padding:var(--space-10) var(--space-5);color:var(--text-sub);font-size:var(--fs-14)}
.image-grid .grid-empty{grid-row-end:span 220}
.grid-empty a{color:var(--accent);text-decoration:none;font-weight:600}
.grid-empty a:hover{text-decoration:underline}
.grid-empty.ui-empty{flex-direction:column;gap:var(--space-3);border-style:dashed;background:var(--bg-panel)}
.grid-empty.ui-empty p{margin:0}
/* M19：.grid-sentinel 已删——图库续页用的是 .grid-footer + 加载更多按钮，JS 从未创建该节点 */
.grid-footer{display:flex;flex-direction:column;align-items:center;gap:var(--space-2);margin:2px 0 18px}
.grid-footer[hidden]{display:none}
.load-more-btn{padding:10px 30px;border-radius:var(--radius-pill);border:1px solid var(--border);background:var(--bg-panel);color:var(--text-main);font-size:var(--fs-13);font-weight:600;cursor:pointer;transition:background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.load-more-btn:hover{background:var(--accent-soft);border-color:color-mix(in srgb,var(--accent) 45%,var(--border))}
.load-more-btn:disabled{opacity:.55;cursor:default}
.grid-progress{font-size:var(--fs-12);color:var(--text-weak)}

/* ── 灯箱：毛玻璃背景 + 底部玻璃信息面板 ── */
.lightbox{position:fixed;inset:0;z-index:var(--z-modal);background:color-mix(in srgb,var(--bg-base) 62%,transparent);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);display:flex;align-items:center;justify-content:center;cursor:pointer;animation:lbIn var(--dur-fast) var(--ease-out)}
.lightbox[hidden]{display:none}
@keyframes lbIn{from{opacity:0}to{opacity:1}}
.lightbox img{max-width:92vw;max-height:86vh;object-fit:contain;border-radius:var(--radius-sm);box-shadow:var(--shadow-3);pointer-events:none}
.lightbox-close{position:fixed;top:16px;right:16px;width:44px;height:44px;display:flex;align-items:center;justify-content:center;border:1px solid color-mix(in srgb,var(--text-main) 16%,transparent);border-radius:var(--radius-md);color:var(--text-main);background:color-mix(in srgb,var(--bg-base) 90%,transparent);backdrop-filter:blur(10px);cursor:pointer;font-size:var(--fs-20);z-index:var(--z-modal-raised);transition:background var(--dur-fast) var(--ease-out)}
.lightbox-close:hover{background:color-mix(in srgb,var(--bg-raised) 85%,transparent)}
.lightbox-nav{position:fixed;top:50%;transform:translateY(-50%);width:44px;height:44px;display:flex;align-items:center;justify-content:center;border:1px solid color-mix(in srgb,var(--text-main) 16%,transparent);border-radius:50%;color:var(--text-main);background:color-mix(in srgb,var(--bg-base) 90%,transparent);backdrop-filter:blur(10px);cursor:pointer;font-size:var(--fs-20);z-index:var(--z-modal-raised);transition:background var(--dur-fast) var(--ease-out)}
.lightbox-nav.prev{left:16px}.lightbox-nav.next{right:16px}
.lightbox-nav:hover{background:color-mix(in srgb,var(--bg-raised) 85%,transparent)}
.lightbox-bottom{position:fixed;left:50%;bottom:calc(18px + var(--safe-b));transform:translateX(-50%);z-index:var(--z-modal-raised);display:flex;align-items:center;gap:var(--space-3);padding:var(--space-3) var(--space-4);border-radius:var(--radius-lg);background:color-mix(in srgb,var(--bg-base) 94%,transparent);border:1px solid color-mix(in srgb,var(--text-main) 8%,transparent);backdrop-filter:blur(14px)}
.lightbox-info{color:var(--text-main);font-size:var(--fs-13);max-width:60vw;display:flex;flex-direction:column;gap:2px;min-width:0;pointer-events:none}
.lightbox-info b{font-size:var(--fs-13);font-weight:650;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lightbox-info .lb-meta{color:var(--text-sub);font-size:var(--fs-12);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lightbox-info .lb-tags{display:flex;gap:4px;flex-wrap:wrap;overflow:hidden;max-height:26px}
.lightbox-info .lb-tag{font-size:var(--fs-11);padding:1px 8px}
.lightbox-counter{color:color-mix(in srgb,var(--text-main) 70%,transparent);font-size:var(--fs-12);white-space:nowrap;font-variant-numeric:tabular-nums}
.lightbox-play,.lightbox-full,.lightbox-fav{width:38px;height:38px;flex:none;display:grid;place-items:center;color:var(--text-main);border:1px solid color-mix(in srgb,var(--text-main) 20%,transparent);border-radius:50%;background:color-mix(in srgb,var(--text-main) 8%,transparent);cursor:pointer;font-size:var(--fs-16);transition:background var(--dur-fast) var(--ease-out)}
.lightbox-play:hover,.lightbox-full:hover,.lightbox-fav:hover{background:color-mix(in srgb,var(--text-main) 20%,transparent)}
.lightbox-fav.on{color:var(--chart-3);border-color:color-mix(in srgb,var(--chart-3) 60%,transparent)}

/* ── toast / 返回顶部 / 认证徽章 ── */
/* M1：浮层提示本体用 ui.css 的 `.ui-toast-box` / `.ui-toast`（原页内 `.toast-box`/`.toast`
   六条规则与其逐字重复，bottom:84px + z:1100 完全一致）。这里只保留图库特有的
   「让开右侧返回顶部按钮」宽度差——90vw 在窄屏会压住 .back-top（right:22px + 42px 宽）。 */
.ui-toast-box .ui-toast{max-width:min(420px,calc(100vw - 88px))}
.back-top{position:fixed;right:calc(22px + var(--safe-r));bottom:calc(84px + var(--safe-b));z-index:var(--z-backtop);width:42px;height:42px;border-radius:50%;border:1px solid var(--border);background:var(--bg-panel);color:var(--text-main);font-size:var(--fs-18);cursor:pointer;box-shadow:var(--shadow-2);backdrop-filter:blur(10px);transition:opacity var(--dur-fast) var(--ease-out),transform var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out)}
.back-top:hover{transform:translateY(-2px);border-color:color-mix(in srgb,var(--accent) 50%,var(--border))}
.auth-badge{display:inline-flex;align-items:center;height:var(--gallery-control-h);padding:0 var(--space-3);border-radius:var(--radius-md);font-size:var(--fs-12);font-weight:600;line-height:1;white-space:nowrap;cursor:default;flex:none}
.auth-badge.auth-ok{color:var(--success);background:var(--success-soft);border:1px solid color-mix(in srgb,var(--success) 35%,transparent)}
.auth-badge.auth-no{color:var(--danger);background:var(--danger-soft);border:1px solid color-mix(in srgb,var(--danger) 35%,transparent);cursor:pointer}
.auth-badge.auth-unknown{color:var(--text-sub);background:var(--soft);border:1px solid var(--border)}
@media(max-width:760px){.auth-badge{display:none}}

/* ── 标签弹窗 ── */
.tag-modal{position:fixed;inset:0;z-index:var(--z-modal);display:none;align-items:center;justify-content:center;background:color-mix(in srgb,var(--bg-base) 60%,transparent);backdrop-filter:blur(3px)}
.tag-modal.open{display:flex}
.tag-modal-box{width:min(430px,92vw);background:var(--bg-raised);border:1px solid var(--border);border-radius:var(--radius-lg);padding:18px;box-shadow:var(--shadow-3);color:var(--text-main)}
.tag-modal-box h4{margin:0 0 4px;font-size:var(--fs-16)}
.tag-modal-box .tm-hint{font-size:var(--fs-12);color:var(--text-sub);margin:0 0 10px}
.tag-modal-box input{width:100%;box-sizing:border-box;padding:9px 11px;border-radius:var(--radius-md);border:1px solid var(--border);background:var(--soft);color:var(--text-main);font-size:var(--fs-14);outline:none}
.tag-modal-box input:focus{border-color:color-mix(in srgb,var(--accent) 60%,var(--border))}
.tm-current{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 10px;padding:8px 10px;background:var(--soft);border-radius:var(--radius-md)}
.tm-cur-label{font-size:var(--fs-12);color:var(--text-sub);margin-right:2px}
.tm-chip{display:inline-flex;align-items:center;gap:4px;background:var(--accent-soft);color:var(--accent);border-radius:var(--radius-pill);padding:2px 4px 2px 9px;font-size:var(--fs-13)}
.tm-chip-x{border:none;background:transparent;color:var(--text-sub);cursor:pointer;font-size:var(--fs-14);line-height:1;padding:2px 3px;border-radius:50%}
.tm-chip-x:hover{color:var(--danger);background:var(--danger-soft)}
.tm-actions{display:flex;gap:var(--space-2);justify-content:flex-end;margin-top:var(--space-3)}
.tm-actions button{padding:8px 15px;border-radius:var(--radius-md);border:1px solid var(--border);cursor:pointer;background:var(--soft);color:var(--text-main)}
.tm-actions .tm-save{background:var(--grad);color:var(--btn-primary-text);border-color:transparent;font-weight:700}

/* ── 响应式（1100 由 ui.css 外壳承接；页内 760/520） ── */
@media(max-width:760px){.shell{width:min(620px,calc(100% - 18px));padding:var(--space-4) 0 96px}.gallery-sticky{gap:var(--space-1);padding-top:var(--space-1)}.gallery-sticky header{flex-wrap:wrap;row-gap:var(--space-1);align-items:center;padding:6px var(--space-4)}.brand{flex:none;min-width:0;white-space:nowrap}.brand h1{white-space:nowrap}.brand .mark{width:30px;height:30px}.brand .mark svg{width:16px;height:16px}.header-actions{display:contents}.settings-wrap{order:1;flex:none;margin-left:auto}.settings-trigger{width:32px;height:32px}.gallery-tools{order:2;flex:1 1 100%;max-width:none;justify-content:flex-start;margin-bottom:0}.gallery-search input{height:36px;font-size:var(--fs-16)}.gallery-search-clear{height:36px}.image-grid{grid-template-columns:repeat(2,minmax(0,1fr));column-gap:var(--space-2)}.album-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.category-bar{flex-wrap:wrap}.category-bar .category-tabs,.category-bar .tab-scroll-btn{order:1}.category-bar .category-tabs{flex-basis:calc(100% - 80px)}.category-bar .filter-toggle,.category-bar .view-toggle,.category-bar .tag-toggle{order:2}.filter-panel{grid-template-columns:1fr 1fr}.gallery-tools{align-items:stretch}.gallery-search{flex:1 1 0;width:auto;max-width:none}.gallery-search input{min-width:0}.gallery-search #gallerySearchButton{display:none}.gallery-search-clear{display:inline-flex}.gallery-search-clear{padding-inline:10px}.lightbox-bottom{width:calc(100% - 32px);justify-content:center;flex-wrap:wrap}.lightbox-info{max-width:100%}}
@media(max-width:640px){.subtitle{display:none}.filter-panel{grid-template-columns:1fr}.filter-toggle{flex:1}.gallery-frame{padding:6px}}
/* M7：选择模式下 toast 抬到操作栏之上、返回顶部让位（216px 字串为测试钉死契约，勿改 .shell 规则） */
body.sel-mode .ui-toast-box{bottom:calc(156px + var(--safe-b))}
body.sel-mode .back-top{display:none}
@media(max-width:640px){body.sel-mode .shell{padding-bottom:216px}}
@media(max-width:640px){body.sel-mode .ui-toast-box{bottom:calc(216px + var(--safe-b))}}

button{transition:transform 120ms var(--ease-out),background var(--dur-fast) var(--ease-out),border-color var(--dur-fast) var(--ease-out),box-shadow var(--dur-fast) var(--ease-out),color var(--dur-fast) var(--ease-out)}
button:active:not(:disabled){transform:scale(.97)}
button:disabled{cursor:not-allowed;opacity:.5}
</style>
</head>
<body>
<a href="#main-content" class="skip-link">跳到主要内容</a>
<div id="pageBackdrop" class="page-backdrop" aria-hidden="true"></div>
<header class="ui-topbar">
<div class="ui-topbar-inner">
<div class="ui-brand"><span class="ui-brand-mark" aria-hidden="true">TG</span><span class="ui-brand-name">TG 图库</span></div>
<!--UI_NAV-->
<div class="ui-topbar-tools">
<button id="themeToggle" class="ui-btn ghost small" type="button" title="切换主题" aria-label="切换主题">🌙</button>
</div>
</div>
</header>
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
<div class="gallery-sticky">
<header>
<div class="brand">
<div class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="9" cy="10" r="2"></circle><path d="m5 18 4.4-4.3a2 2 0 0 1 2.8 0l1.4 1.4 1.2-1.2a2 2 0 0 1 2.8 0L20 16.3"></path></svg></div>
<div><h1>私人图库</h1><p class="subtitle">浏览与发现</p></div>
</div>
<div class="header-actions">
<span id="authBadge" class="auth-badge auth-unknown" title="认证状态">…</span>
<div class="settings-wrap">
<button id="settingsToggle" class="settings-trigger" type="button" aria-expanded="false" aria-controls="backgroundSettings" title="随机背景设置"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="9" cy="10" r="2"></circle><path d="m5 18 4.4-4.3a2 2 0 0 1 2.8 0l1.4 1.4 1.2-1.2a2 2 0 0 1 2.8 0L20 16.3"></path></svg></button>
<aside id="backgroundSettings" class="settings-popover" hidden>
<p class="section-label">随机背景设置</p>
<div class="field"><label for="backgroundCategory">背景分类</label><div class="input-row"><select id="backgroundCategory" disabled><option value="">请先加载分类</option></select><button id="bgRefresh" class="icon-button" type="button" title="重新加载分类">&#8635;</button></div></div>
<div class="input-row"><button id="randomBackground" class="secondary bg-random" type="button">更换随机背景</button><button id="bgPauseToggle" class="secondary bg-pause" type="button" title="暂停/继续自动切换">&#10074;&#10074;</button></div>
<p class="auto-note" id="bgAutoNote">背景每 15-30 秒自动切换</p>
<p id="bgMessage" class="hint"></p>
</aside>
</div>
<div class="gallery-tools">
<search class="gallery-search" aria-label="搜索图库">
<input id="gallerySearch" type="search" placeholder="搜索文件名 / 频道" autocomplete="off">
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

</main>
<!-- 全局反馈区必须在 <main> 之外：弹层打开时 main 会被设 inert（H7 焦点陷阱） -->
<div id="toastBox" class="ui-toast-box" aria-live="polite"></div>
<script src="/ui-dialog.js"></script>
<script>
(function(){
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
function notify(msg,kind){var box=$('toastBox');if(!box){window.uiAlert(msg);return;}var t=document.createElement('div');t.className='ui-toast '+(kind||'info');t.textContent=msg;box.append(t);setTimeout(function(){t.classList.add('out');setTimeout(function(){t.remove();},300);},3000);}
function emptyState(msg){var w=document.createElement('div');w.className='grid-empty ui-empty';var ic=document.createElement('div');ic.className='ui-empty-icon';ic.textContent='🖼️';var p=document.createElement('p');p.textContent=msg;w.append(ic,p);if((currentSearch||(filterChannel&&filterChannel.value)||currentTags.length||favOnly||untaggedOnly||(filterRatio&&filterRatio.value)||(filterDateFrom&&filterDateFrom.value)||(filterDateTo&&filterDateTo.value)||(filterMinW&&filterMinW.value)||(filterMaxW&&filterMaxW.value)||(filterMinH&&filterMinH.value)||(filterMaxH&&filterMaxH.value))&&typeof filterReset!=='undefined'){var b=document.createElement('button');b.type='button';b.className='ui-btn ghost small';b.textContent='清除筛选';b.onclick=function(){filterReset.click();};w.append(b);}return w.outerHTML;}
function gridEmpty(msg){var p=document.createElement('p');p.className='grid-empty';p.textContent=msg;grid.replaceChildren(p);}
// 筛选状态同步到 URL：刷新/分享不丢状态
function syncUrl(){try{var f=currentFilters();var p=new URLSearchParams();if(f.category)p.set('category',f.category);if(f.tag)p.set('tag',f.tag);if(f.favorite)p.set('fav','1');if(f.untagged)p.set('untagged','1');if(f.q)p.set('q',f.q);if(f.channel)p.set('channel',f.channel);if(f.min_width)p.set('min_w',f.min_width);if(f.max_width)p.set('max_w',f.max_width);if(f.min_height)p.set('min_h',f.min_height);if(f.max_height)p.set('max_h',f.max_height);if(f.ratio)p.set('ratio',f.ratio);if(f.date_from)p.set('from',f.date_from);if(f.date_to)p.set('to',f.date_to);var s=p.toString();history.replaceState(null,'',location.pathname+(s?'?'+s:''));}catch(_){}}
function setAuthBadge(state){var el=document.getElementById('authBadge');if(!el)return;if(state==='ok'){el.textContent='会话已认证';el.className='auth-badge auth-ok';}else if(state==='no'){el.textContent='未登录 · 去登录';el.className='auth-badge auth-no';el.onclick=function(){location.href='/admin';};}else{el.textContent='…';el.className='auth-badge auth-unknown';}}
async function api(path,params,options){var u=path,q=[];for(var k in params||{}){q.push(encodeURIComponent(k)+'='+encodeURIComponent(params[k]));}if(q.length)u+='?'+q.join('&');var opt=options||{};var sk='';try{sk=sessionStorage.getItem('tg-api-key')||'';}catch(_){sk='';}if(sk)opt=Object.assign({},opt,{headers:Object.assign({'X-API-Key':sk},opt.headers||{})});var r=await fetch(u,opt);if(!r.ok){var d=await r.json().catch(function(){return{detail:r.statusText}});throw new Error(d.detail||d.msg||'请求失败');}return r.json();}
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
function renderActiveChips(){var f=currentFilters();var chips=[];if(f.q)chips.push({label:'搜索: '+f.q,key:'q'});if(f.channel)chips.push({label:'频道: '+f.channel,key:'channel'});var dims=[];if(f.min_width)dims.push('宽≥'+f.min_width);if(f.max_width)dims.push('宽≤'+f.max_width);if(f.min_height)dims.push('高≥'+f.min_height);if(f.max_height)dims.push('高≤'+f.max_height);if(dims.length)chips.push({label:dims.join(' '),key:'dims'});var ratios={landscape:'横图',portrait:'竖图',square:'方形'};if(f.ratio)chips.push({label:'比例: '+(ratios[f.ratio]||f.ratio),key:'ratio'});var dates=[];if(f.date_from)dates.push('从 '+f.date_from);if(f.date_to)dates.push('至 '+f.date_to);if(dates.length)chips.push({label:dates.join(' '),key:'dates'});if(f.tag)chips.push({label:'标签: '+f.tag,key:'tag'});activeFilters.replaceChildren();if(!chips.length){activeFilters.hidden=true;return;}activeFilters.hidden=false;chips.forEach(function(c){var chip=document.createElement('span');chip.className='filter-chip';chip.textContent=c.label;var btn=document.createElement('button');btn.type='button';btn.innerHTML='&times;';btn.title='移除该条件';btn.onclick=function(){removeChip(c.key);};chip.append(btn);activeFilters.append(chip);});if(chips.length){var clearAll=document.createElement('button');clearAll.type='button';clearAll.className='filter-chip ui-clear-all';clearAll.textContent='清除全部';clearAll.title='一键清除全部筛选条件';clearAll.onclick=function(){filterReset.click();};activeFilters.append(clearAll);}}
function removeChip(key){if(key==='q'){currentSearch='';gallerySearch.value='';gallerySearchClear.hidden=true;}else if(key==='channel'){filterChannel.value='';}else if(key==='dims'){filterMinW.value='';filterMaxW.value='';filterMinH.value='';filterMaxH.value='';}else if(key==='ratio'){filterRatio.value='';}else if(key==='dates'){filterDateFrom.value='';filterDateTo.value='';}else if(key==='tag'){currentTags=[];if(typeof buildTagTabs==='function')buildTagTabs(tagList);}updateFilterCount();syncUrl();loadImages(true);}
var MEDIA_RETRY_BASE_MS=2000,MEDIA_RETRY_LIMIT=2;
function mediaUrl(value){if(!value)return '';try{var u=new URL(value,location.href);return u.pathname+u.search+u.hash;}catch(_){return value;}}
function setImageSource(img,src){img._mediaToken=(img._mediaToken||0)+1;img.src=mediaUrl(src);}
function imageLoaded(card,img,item){card.classList.remove('loading','img-error');correctRatio(card,img,item);}
function imageFailed(card,img){card.classList.remove('loading');card.classList.add('img-error');queueMasonryLayout();}
function mediaDelay(attempt){return Math.round(MEDIA_RETRY_BASE_MS*Math.pow(2,attempt)*(.75+Math.random()*.5));}
function waitForImage(img,token){return new Promise(function(resolve){
  var previousLoad=img.onload,previousError=img.onerror,done=false;
  function finish(ok){if(done)return;done=true;img.onload=previousLoad;img.onerror=previousError;if(ok&&previousLoad)previousLoad();resolve(ok);}
  img.onload=function(){if(token===img._mediaToken)finish(true);};
  img.onerror=function(){if(token===img._mediaToken)finish(false);};
});}
async function refreshGalleryMedia(item){var d=await api('/api/gallery/media',{id:item.id});if(d.data){item.url=d.data.url;item.thumbnail_url=d.data.thumbnail_url;}}
async function recoverImage(card,img,item){
  if(img._mediaRecovering)return;
  img._mediaRecovering=true;card.classList.remove('img-error');card.classList.add('loading');
  try{
    for(var attempt=0;attempt<MEDIA_RETRY_LIMIT;attempt++){
      await new Promise(function(resolve){setTimeout(resolve,mediaDelay(attempt));});
      if(card.isConnected===false)return;
      if(attempt===1){try{await refreshGalleryMedia(item);}catch(_){}}
      setImageSource(img,item.thumbnail_url||item.url);
      var loaded=await waitForImage(img,img._mediaToken);
      if(loaded)return;
      if(card.isConnected===false)return;
    }
    try{await refreshGalleryMedia(item);}catch(_){}
    if(card.isConnected===false)return;
    setImageSource(img,item.url);
    if(await waitForImage(img,img._mediaToken))return;
  }catch(_){}
  finally{img._mediaRecovering=false;}
  imageFailed(card,img);
}
function retryImage(card,img,item){return recoverImage(card,img,item);}
function renderItems(items){if(!items.length)return;items.forEach(function(item){
  var card=document.createElement('div');card.className='image-card loading'+(item.favorite?' faved':'');
  // 瀑布流：按原始宽高比预留空间；DB 缺失时回退 4/5，图片加载后校正
  var ratio=(item.width&&item.height)?(item.width/item.height):(4/5);
  card.style.aspectRatio=String(ratio);
  var img=document.createElement('img');img.loading='lazy';img.alt=item.filename||'';
  var mediaToken=(img._mediaToken||0)+1;img._mediaToken=mediaToken;
  img.onload=function(){imageLoaded(card,img,item);};
  img.onerror=function(){if(img._mediaToken!==mediaToken)return;recoverImage(card,img,item);};
  img.src=mediaUrl(item.thumbnail_url||item.url);
  card.dataset.id=String(item.id);card._item=item;card.tabIndex=0;card.setAttribute('role','button');
  card.setAttribute('aria-label',(item.filename||'图片')+(item.favorite?'（已收藏）':''));
  card.onclick=function(){if(card.classList.contains('img-error')){retryImage(card,img,item);return;}if(selMode){toggleSel(item,card);}else{openLightbox(allItems.indexOf(item));}};
  card.onkeydown=function(ev){if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();card.click();}};
  var favBtn=document.createElement('button');favBtn.className='fav-btn'+(item.favorite?' on':'');favBtn.title=item.favorite?'取消收藏':'收藏';favBtn.setAttribute('aria-label',favBtn.title);favBtn.textContent=item.favorite?'\u2605':'\u2606';favBtn.onclick=function(ev){ev.stopPropagation();toggleFav(item,card,favBtn);};
  var tagBtn=document.createElement('button');tagBtn.className='tag-btn';tagBtn.title='编辑标签';tagBtn.setAttribute('aria-label','编辑标签');tagBtn.textContent='✎';tagBtn.onclick=function(ev){ev.stopPropagation();openTagModal(item,card);};
  // 悬浮信息层：尺寸/频道 + 标签 chips
  var overlay=document.createElement('div');overlay.className='m-overlay';
  var meta=document.createElement('div');meta.className='card-meta';
  var dims='';if(item.width&&item.height)dims=item.width+'×'+item.height+' · ';
  meta.textContent=dims+(item.channel||'')+(item.created_at?' · '+String(item.created_at).slice(0,16):'');
  var tagsBox=document.createElement('div');tagsBox.className='card-tags';
  overlay.append(meta,tagsBox);
  card.append(img,favBtn,tagBtn,overlay);
  refreshCardTags(card,item);
  grid.append(card);
});queueMasonryLayout(true);}
var _tagModalEl=null;
function closeTagModal(){if(!_tagModalEl||!_tagModalEl.classList.contains('open'))return;_tagModalEl.classList.remove('open');if(_tagModalEl._trap){_tagModalEl._trap();_tagModalEl._trap=null;}var rf=_tagModalEl._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}_tagModalEl._returnFocus=null;}
function openTagModal(item,card){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('input').value='';_tagModalEl.querySelector('.tm-title').textContent='编辑标签 #'+item.id;_tagModalEl._item=item;_tagModalEl._card=card;_tagModalEl._batch=false;_tagModalEl._mode='set';renderTmCurrent(item.tags);_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});setTimeout(function(){_tagModalEl.querySelector('input').focus();},30);}
function openSelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量添加标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
function renderTmCurrent(tags){var box=_tagModalEl.querySelector('.tm-current');if(!box)return;box.innerHTML='';var parts=String(tags||'').split(',').map(function(s){return s.trim();}).filter(Boolean);if(!parts.length){box.style.display='none';return;}box.style.display='';var label=document.createElement('span');label.className='tm-cur-label';label.textContent='当前标签：';box.append(label);parts.forEach(function(t){var c=document.createElement('span');c.className='tm-chip';c.textContent=t;var x=document.createElement('button');x.className='tm-chip-x';x.type='button';x.textContent='×';x.title='删除标签 '+t;x.onclick=function(ev){ev.stopPropagation();removeSingleTag(t);};c.append(x);box.append(c);});}
function removeSingleTag(tag){var item=_tagModalEl._item;if(!item)return;postTags({id:item.id,tags:tag,mode:'remove'}).then(function(d){item.tags=d.data.tags||'';renderTmCurrent(item.tags);if(_tagModalEl._card)refreshCardTags(_tagModalEl._card,item);}).catch(function(e){notify('删除标签失败：'+e.message,'error');});}
function openSelDelTagModal(){if(!_tagModalEl)buildTagModal();_tagModalEl.querySelector('.tm-title').textContent='批量删除标签（已选 '+selSet.size+' 张）';_tagModalEl.querySelector('input').value='';_tagModalEl._batchIds=Array.from(selSet);_tagModalEl._batch=true;_tagModalEl._mode='remove';var box=_tagModalEl.querySelector('.tm-current');if(box)box.style.display='none';_tagModalEl._returnFocus=document.activeElement;_tagModalEl.classList.add('open');_tagModalEl._trap=window.uiTrapFocus(_tagModalEl.querySelector('.tag-modal-box'),{restore:false});var inp=_tagModalEl.querySelector('input');setTimeout(function(){inp.focus();},30);}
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
function refreshCardTags(card,item){var box=card.querySelector('.card-tags');if(!box)return;box.replaceChildren();if(!item.tags)return;item.tags.split(',').forEach(function(t){if(!t)return;var s=document.createElement('span');s.className='card-tag';s.textContent=t;s.onclick=function(ev){ev.stopPropagation();gallerySearch.value=t;applySearch();};box.append(s);});}
/* ---------- 瀑布流布局（保序 grid row-span 方案） ---------- */
/* M16：每帧最多排一次。以前每张图 onload 都会「同步排一遍 + rAF 一次 + 200ms 一次」，
   一页 60 张就是 180 次全量遍历，读到的是同一份容器尺寸，写的却是全部卡片。
   现在：容器尺寸每趟只读一次，跨度没变的卡片不再重写，`urgent` 才在渲染帧内先排一次。 */
var MASONRY_GAP_FALLBACK=12,masonryRaf=0,masonryTimer=0;
function layoutMasonry(){
  if(currentView!=='grid'||!grid)return;
  var cs=getComputedStyle(grid);
  var cols=cs.gridTemplateColumns.split(' ').filter(Boolean).length;
  if(!cols)return;
  // 列间距来自 CSS：桌面是 --space-3，移动端是 --space-2，JS 里再写死 12 就会错位
  var gap=parseFloat(cs.columnGap);
  if(!(gap>=0))gap=MASONRY_GAP_FALLBACK;
  var colW=(grid.clientWidth-(cols-1)*gap)/cols;
  if(colW<=0)return;
  Array.prototype.forEach.call(grid.querySelectorAll('.image-card'),function(c){
    var ratio=parseFloat(c.style.aspectRatio)||0.8;
    // grid-auto-rows:1px 且无行间距 → span 数即像素高度，外加一个列间距作留白
    var span='span '+Math.max(2,Math.ceil(colW/ratio+gap));
    if(c.style.gridRowEnd!==span)c.style.gridRowEnd=span;
  });
}
function queueMasonryLayout(urgent){
  if(urgent){
    // 刚追加的卡片默认只占 1px 行，必须在渲染帧内先排一次，否则会闪一下塌陷
    try{layoutMasonry();}catch(_){}
    // 200ms 兜底只在 urgent 时装：标签页被遮挡时 Chromium 暂停 rAF，
    // setTimeout 不受暂停影响，批量操作后 span 不会缺失。
    if(!masonryTimer)masonryTimer=setTimeout(function(){masonryTimer=0;try{layoutMasonry();}catch(_){}},200);
  }
  if(masonryRaf)return;
  masonryRaf=requestAnimationFrame(function(){masonryRaf=0;try{layoutMasonry();}catch(_){}});
}
window.addEventListener('resize',function(){queueMasonryLayout();});
function correctRatio(card,img,item){
  // DB 宽高缺失时用加载后的真实尺寸校正一次
  if(!(item.width&&item.height)&&img.naturalWidth&&img.naturalHeight){
    card.style.aspectRatio=String(img.naturalWidth/img.naturalHeight);
  }
  queueMasonryLayout();
}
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
if(selDelete)selDelete.addEventListener('click',async function(){
  if(!selSet.size)return;
  var ids=Array.from(selSet);
  var _f=currentFilters?currentFilters():null;var _tag=_f?String(_f.tag||'').trim():'';var _warn=_tag?('将从整个图库删除（移入回收站），不仅是移出「'+_tag+'」标签。'):'删除后移入回收站，7 天内可在管理端恢复。';if(!await uiConfirm('确定删除选中的 '+ids.length+' 张图片？\\n'+_warn,{danger:true}))return;
  selDelete.disabled=true;selDelete.textContent='删除中...';
  (function(){return fetch('/api/gallery/delete',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},body:JSON.stringify({ids:ids})});})()
  .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json();})
  .then(function(d){selDelete.disabled=false;selDelete.textContent='删除选中';
    if(d.data&&d.data.ok&&d.data.ok.length){var okSet=new Set(d.data.ok.map(String));allItems=allItems.filter(function(it){return !okSet.has(String(it.id));});Array.from(grid.children).forEach(function(c){var id=c.dataset.id;if(id&&okSet.has(id))c.remove();});setSelMode(false);notify('已删除 '+d.data.ok.length+' 张'+(d.data.failed&&d.data.failed.length?('，失败 '+d.data.failed.length+' 张'):''),'success');}
    else{notify('删除失败','error');}
  }).catch(function(e){selDelete.disabled=false;selDelete.textContent='删除选中';notify('操作失败: '+e.message,'error');});
});
function renderAlbums(groups){albumGrid.replaceChildren();grid.hidden=true;albumGrid.hidden=false;if(!groups.length){albumGrid.innerHTML='<p class="grid-empty">没有匹配的相册</p>';return;}groups.forEach(function(g){var card=document.createElement('div');card.className='album-card';card.onclick=function(){enterAlbum(g);};var cover=document.createElement('div');cover.className='album-cover';var img=document.createElement('img');img.loading='lazy';img.src=mediaUrl(g.cover);img.alt=g.name;img.onerror=function(){cover.innerHTML='<div class="no-cover">无封面</div>';};cover.append(img);var badge=document.createElement('span');badge.className='count-badge';badge.textContent=g.count+' 张';cover.append(badge);var info=document.createElement('div');info.className='album-info';var name=document.createElement('strong');name.textContent=g.name;var sub=document.createElement('small');sub.textContent=g.group_by==='date'?'按日期':'来源频道';info.append(name,sub);card.append(cover,info);albumGrid.append(card);});}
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
  grid.innerHTML=emptyState(favOnly?'暂无收藏图片，点击卡片右上角 ★ 收藏':(untaggedOnly?'暂无未标注图片':(currentTags.length?'没有符合标签的图片':'没有符合条件的图片')));
  noMore=true;
}
    else{renderItems(newItems);setAuthBadge('ok');}
    if(currentPage>=totalPages||(d.items||[]).length===0){noMore=true;gridFooter.hidden=true;}
    else{loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载更多';gridFooter.hidden=false;gridProgress.textContent='第 '+currentPage+' / '+totalPages+' 页 · 已加载 '+allItems.length+' 张';currentPage++;}
  }catch(e){
    if(requestId!==imageRequestId||e.name==='AbortError')return;
    if(reset){gridEmpty('加载失败: '+(e.message||''));}
    loadMoreBtn.disabled=false;loadMoreBtn.textContent='加载失败，重试';
  }finally{if(requestId===imageRequestId)loading=false;}
}
function loadNext(){if(!loading&&!noMore)loadImages(false);}
function switchCategory(cat){currentCat=cat;updateActiveTab(cat);updateFilterMeta();syncUrl();if(favOnly){loadImages(true);}else if(currentView==='album'){loadAlbums();}else{loadImages(true);}}
var metaRequestId=0;
async function updateFilterMeta(){var requestId=++metaRequestId;try{var d=await api('/api/gallery/meta',{category:currentCat});if(requestId!==metaRequestId)return;var prev=filterChannel.value;filterChannel.replaceChildren();var o0=document.createElement('option');o0.value='';o0.textContent='全部频道';filterChannel.append(o0);(d.channels||[]).forEach(function(c){var o=document.createElement('option');o.value=c.key;o.textContent=c.name+' ('+c.count+')';filterChannel.append(o);});if(prev)filterChannel.value=prev;if(d.date_min){filterDateFrom.min=d.date_min;filterDateFrom.max=d.date_max;filterDateTo.min=d.date_min;filterDateTo.max=d.date_max;}}catch(_){}}
function openLightbox(idx){lightboxIdx=idx;var item=allItems[idx];if(!item)return;lbImg.src=mediaUrl(item.url);lbImg.alt=(item.filename||item.file_path||'图片')+'，'+(item.width||'?')+'×'+(item.height||'?');lb.setAttribute('aria-label','图片查看：第 '+(idx+1)+' / '+allItems.length+' 张');lbInfo.replaceChildren();var lbT1=document.createElement('b');lbT1.textContent=item.filename||item.file_path||'';lbInfo.append(lbT1);var lbT2=document.createElement('span');lbT2.className='lb-meta';lbT2.textContent=[item.category,item.channel,item.created_at?String(item.created_at).slice(0,16):''].filter(Boolean).join(' · ');lbInfo.append(lbT2);var lbTagBox=document.createElement('span');lbTagBox.className='lb-tags';String(item.tags||'').split(',').forEach(function(tg){tg=tg.trim();if(!tg)return;var c=document.createElement('span');c.className='ui-chip lb-tag';c.textContent=tg;lbTagBox.append(c);});if(lbTagBox.childNodes.length)lbInfo.append(lbTagBox);lbInfo.title=item.filename||item.file_path||'';lbCounter.textContent=(idx+1)+' / '+allItems.length;updateLightboxFav();lb.hidden=false;lbPrev.style.visibility=idx>0?'visible':'hidden';lbNext.style.visibility=idx<allItems.length-1?'visible':'hidden';document.body.style.overflow='hidden';lb._returnFocus=document.activeElement;lb._trap=window.uiTrapFocus(lb,{restore:false});var c=lb.querySelector('.lightbox-close');if(c)c.focus();if(autoplay)startAutoplay();}
function closeLightbox(){lb.hidden=true;lbImg.src='';lbImg.alt='';lbInfo.textContent='';lbCounter.textContent='';lightboxIdx=-1;document.body.style.overflow='';stopAutoplay();lbPlay.textContent='\u25B6';if(lb._trap){lb._trap();lb._trap=null;}var rf=lb._returnFocus;if(rf&&document.contains(rf)){try{rf.focus();}catch(_){}}lb._returnFocus=null;}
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
async function randomBg(show){if(!bgCat.value){if(show)setBgMsg('请先选择背景分类','error');return;}bgBtn.disabled=true;if(show)setBgMsg('正在更换...');try{var d=await api('/api/image',{type:bgCat.value});var bgUrl=mediaUrl(d.data.url);var pre=new Image();await new Promise(function(ok,fail){pre.onload=ok;pre.onerror=function(){fail(new Error('加载失败'));};pre.src=bgUrl;});pageBackdrop.style.backgroundImage='url("'+bgUrl.replaceAll('"','%22')+'")';pageBackdrop.classList.add('visible');sessionStorage.setItem('gallery-bg-cat',bgCat.value);if(show)setBgMsg('已更换','success');}catch(e){if(show)setBgMsg(e.message,'error');}finally{bgBtn.disabled=false;scheduleBg();}}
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
async function loadCategories(){try{var d=await api('/api/stats/analytics',{days:14});var cats=d.categories;bgCat.replaceChildren();bgCat.add(new Option('全部分类',''));cats.forEach(function(c){bgCat.add(new Option(c.name+' \u00b7 '+c.count.toLocaleString()+'张 \u00b7 '+fmtBytes(c.size_bytes),c.name));});bgCat.disabled=false;buildTabs(cats);updateFilterMeta();if(cats.length>0){if(!currentCat){switchCategory('');}else{updateActiveTab(currentCat);if(currentView==='album')loadAlbums();else loadImages(true);}}else{grid.innerHTML=emptyState('图库中还没有分类');gridFooter.hidden=true;}setBgMsg(cats.length+' 个分类已加载','success');var saved=sessionStorage.getItem('gallery-bg-cat');if(saved&&cats.some(function(c){return c.name===saved;})){bgCat.value=saved;randomBg(false);}}catch(e){setBgMsg(e.message,'error');var m=e.message||'';if(/登录|API Key/.test(m)){setAuthBadge('no');grid.innerHTML='<p class="grid-empty">需要登录：<a href="/admin">前往管理控制台登录</a> 后即可浏览图库</p>';}else{gridEmpty('加载失败: '+m);}gridFooter.hidden=true;}}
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

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply
# M27：主导航单一来源
from .ui_nav import inject_static_nav as _inject_nav

GALLERY_HTML = _inject_nav(_static_apply(GALLERY_HTML), "/gallery")
