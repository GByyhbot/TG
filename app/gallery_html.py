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
<link rel="stylesheet" href="/tokens.css?v=20261121a">
<link rel="stylesheet" href="/ui.css?v=20261121a">
<link rel="stylesheet" href="/gallery.css">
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
<button class="lightbox-close" data-gallery-action="close" aria-label="关闭">&times;</button>
<button class="lightbox-nav prev" id="lightboxPrev" data-gallery-action="prev" aria-label="上一张">&lsaquo;</button>
<button class="lightbox-nav next" id="lightboxNext" data-gallery-action="next" aria-label="下一张">&rsaquo;</button>
<img id="lightboxImg" alt="">
<div class="lightbox-bottom">
<button class="lightbox-play" id="lightboxPlay" data-gallery-action="autoplay" title="自动播放" aria-label="自动播放">&#9654;</button>
<div id="lightboxInfo" class="lightbox-info"></div>
<span id="lightboxCounter" class="lightbox-counter"></span>
<button class="lightbox-fav" id="lightboxFav" data-gallery-action="fav" title="收藏 (F)" aria-label="收藏">&#9734;</button>
<button class="lightbox-full" id="lightboxFull" data-gallery-action="fullscreen" title="全屏" aria-label="全屏">&#9974;</button>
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
<script src="/gallery.js"></script>
</body>
</html>
"""

# M2：静态资产 URL 统一重写为内容 hash 版本（导入时一次执行）
from .static_rev import apply as _static_apply
# M27：主导航单一来源
from .ui_nav import inject_static_nav as _inject_nav

GALLERY_HTML = _inject_nav(_static_apply(GALLERY_HTML), "/gallery")
