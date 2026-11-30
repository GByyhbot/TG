# 前端 UI / 布局 / 交互 / 无障碍深度审查

- 项目：TG Image Ingestor · HEAD `9f32cb7`（2026-11-22）· 审查日期 2026-11-24 · 只读审查，未改任何源码
- 范围：`app/static/{tokens,ui,admin}.css`、`admin.js`、`admin-theme.js`、`ui-dialog.js`、`similar.{html,js}`、`trash.html`；`app/gallery_html.py`（735 行）、`index_html.py`、`login_html.py`；`app/admin.py` 全部 `render_*`/`_render_*` 与版本常量；`app/admin_web.py` `LOGIN_HTML`；6 个 UI 相关测试文件
- 方法：逐文件通读 + 选择器/类名使用率脚本扫描 + WCAG 相对亮度对比度计算（附录 A）+ 渲染函数实际调用核对。**未做浏览器实测**，所有布局结论来自层叠/定位规则推导；涉及视口几何的条目（H4、M3、M5、M7）建议按 1280 / 768 / 390 三档实测确认。

## 0. 基线与已完成项（不重复报告）

- 测试基线：`py -3.14` 运行 `test_ui_refactor`(6) / `test_ui_radius_tokens`(2) / `test_ui_dialog_and_selection`(17) / `test_gallery_html`(4) / `test_admin`(16) / `test_admin_page_routes`(2)，**共 47 项全部通过**（本机无 pytest，用 `runpy.run_path(..., run_name='__main__')` 注入 `sys.path` 执行）。
- 已完成并核实仍在位、本文不再报：tokens.css 双主题令牌 + 别名；ui.css 统一顶栏/导航/按钮/badge/chip/empty；五页接入 `.ui-topbar/.ui-nav-link`；ui-dialog.js 替代原生弹窗（10 个源文件零 `confirm/alert/prompt`）；图库 URL 同步筛选、选择模式、lightbox 焦点归还、toast z 1100；admin.js 状态轮询（12s 超时、401 跳转、退避、visibilitychange）；圆角全部走令牌（护栏测试在位）。
- 与既有文档冲突的一点：`PROJECT_ANALYSIS.md §9.1` 写「标签弹窗/灯箱/频道选择器补 … 焦点陷阱」，**当前代码里没有任何 Tab 键循环或 inert 处理**（见 H7）。

## 1. 结论摘要（最重要的 10 条）

| # | 严重度 | 一句话 |
|---|---|---|
| H1 | 高 | API 管理页「用法示例」自初始提交起 HTML 就是坏的：`<code>` 未闭合、`<button` 缺失，4 个复制按钮从未渲染，示例行显示属性残文 |
| H2 | 高 | 浅色主题主按钮白字压在靛→紫→青渐变上，对比度 2.98 / 6.98 / **1.81**，全站 `.ui-btn.primary` 受影响 |
| H3 | 高 | 浅色主题语义色文字全部低于 4.5:1：success 3.32、danger 4.13、warning 4.42、info 3.60、accent 3.93 |
| H4 | 高 | 频道分类页吸顶工具条 `.toolbar{top:8px;z-index:5}` 整条被吸顶顶栏（60）与次级页签（50）盖住，任何宽度下滚动后「保存并应用」不可见 |
| H5 | 高 | 「跳到主要内容」skip-link 在控制台 5 页（z 20）与门户页（z 60 同级、DOM 在前）被顶栏遮住，键盘用户第一站不可见 |
| H6 | 高 | `--text-weak` 深色 3.60:1、浅色 2.74:1，却用于全站 9–12px 的说明/计数/页脚文字 |
| H7 | 高 | 统一弹窗、频道选择器、图库灯箱/标签弹窗、junk 灯箱全部没有焦点陷阱，背景不 inert；junk 灯箱打开后焦点不移入 |
| M1 | 中 | ui.css「共享组件层」27 个类全站零使用（卡片/表单/表格/模态/Toast/骨架/加载更多/进度条 ≈ 290 行），页面仍各用 `.card/.field/table/.sim-card/.trash-card` |
| M2 | 中 | 静态版本号三轨：admin.py 常量（admin.js 仍 `20261106a`，落后文件 16 天）、7 处硬编码 `ui.css?v=20261121a`、similar/trash 硬编码 `admin.css?v=20261121b`（落后 c）、`ui-dialog.js` 5 处无版本；静态路由无 Cache-Control |
| M5 | 中 | 移动端触控目标 <40px 共 15 处（次级页签 34/32px、底部操作坞 36px、分类/标签 chip 30–32px、视图切换 28px），且 `.ui-btn.small` 的 32px 在触屏上压过 coarse 规则 |

其余 50 余条见 §3；测试钉死清单见 §2（重构前必读）。

## 2. 测试钉死清单（重构时不能动的 DOM / CSS / JS 文本）

**属性说明（T-05）**：下表中的 `test_ui_refactor.py`（6 项）、`test_ui_radius_tokens.py`（2 项）、`test_gallery_html.py`（4 项）与 `test_ui_dialog_and_selection.py` 审查基线的前 17 项，合计 **29 项，均为结构护栏，不是浏览器行为测试**。它们证明源码/模板契约仍在，不证明点击、布局、焦点或视觉结果实际可用；四个模块的 docstring 也已标明该属性。后续新增用例同样按实际性质区分。

| 测试 | 钉死内容 | 对重构的约束 |
|---|---|---|
| `test_ui_refactor.py` | 5 页含 `/tokens.css?` 与 `/ui.css?`；带导航页含 `ui-topbar`/`ui-nav-link`；登录两页含 `ui-auth-shell`；图库含 `window.openLightbox=`/`closeLightbox=`/`navLightbox=`/`toggleAutoplay=`/`toggleFullscreen=`/`toggleLightboxFav=`、`onclick="closeLightbox()"`、`onclick="navLightbox(-1)"`、`id="loadMoreBtn"` 恰 1 次 + `loadMoreBtn.addEventListener('click'` + `IntersectionObserver` | 图库灯箱的 inline onclick 与 6 个 `window.*` 导出**是契约**；M11「去 inline onclick」只能先改 admin.py/login，gallery 需同步改测试 |
| `test_ui_dialog_and_selection.py` | 10 个源文件无原生 `confirm/alert/prompt(`；ui-dialog.js 暴露 5 个 `window.ui*`；图库 8 个选择模式 id、`function setSelMode/toggleSel/updateSelCount/gridPDown`、`if(selDelete)selDelete.addEventListener`、`batchFavorite`、`await uiConfirm` + `{danger:true}`；webapi 3 个路由；**精确字串** `@media(max-width:640px){body.sel-mode .shell{padding-bottom:216px}}`；similar 页 `.sim-actionbar.idle { opacity:.55; pointer-events:none; }`、`padding-bottom: 98px;`、`border-radius:var(--radius-lg)`、`title="悬停或点按候选卡片`；similar.js `el('sim-active').textContent=active?…`、`dock.classList.toggle('idle',!active)`；**`<script src="/ui-dialog.js"></script>` 精确无版本号**（similar/trash/gallery/index/admin.py）；图库 `.gallery-sticky header{display:flex` 且不得有裸 `header{`；admin.css 推理卡 `small` 规则含 `-webkit-line-clamp:2`；admin.py 精确 `'GPU 回退 %d 次 · CLIP·NudeNet · OCR：CPU' % _fb` 与 `<small title="{inference_title}">` | M2 给 ui-dialog.js 加 `?v=` **必须同步改这条断言**；M6/M7 改 sel-bar 定位要保持 216px 字串或同步改测试；H7 加焦点陷阱不影响这些字串 |
| `test_ui_radius_tokens.py` | 9 个源文件 `border-radius:` 只允许 `var(--radius*)`/`0`/`50%` | 新增任何圆角只能用令牌 |
| `test_gallery_html.py` | `gallerySearch/gallerySearchButton/gallerySearchClear` 各恰 1 个；`function applySearch()`、`gallerySearch.addEventListener('input'`、`gallerySearch.value='';applySearch()`；`id="catScrollL" type="button"`、`aria-label="向左滚动分类" hidden`、`id="categoryTabs" hidden`、`tabs.hidden=false;catScrollL.hidden=false;catScrollR.hidden=false`；`.gallery-frame{` 内不得有 `max-height`/`overflow-y`；含 `.image-card{` 与 `object-fit:cover` | 不能把搜索按钮改 id/删 id（即便 L4 建议隐藏范围收窄） |
| `test_admin.py` | `render_ai_queue` 转义 `last_error`；统计页 `aria-current="page"` **恰 2 个**；含 `fetch('/api/stats/analytics?days='`；分类页转义、`id="category-search"`、`有未保存修改`、`1 个来源`、`value="1080"`；控制台含 `id="theme-toggle"`、`id="refresh-status"`、`data-metric="memory"`、`恢复配置备份`；正则 `<script src="/admin.js?v=`；admin.js 含 `fetch('/api/status'`、`credentials:'same-origin'`、`response.status === 401`、`location.assign('/admin/login?expired=1')`、`if (statsBody)`，**不得含** `classList.add('stale')` | M28 若改「双 aria-current」会打破 `== 2`；M19 删 `.stale` 规则没问题（测试只查 JS） |
| `test_admin_page_routes.py` | 10 条管理页路由 GET 200 且 body 含 `ui-dialog.js`；ai-classify 含 `删除分类数据重新识别`、`{danger:true}`、无 `NameError` | M33 把脚本外移后仍要保留这些字串 |

## 3. 发现列表（按严重度）

格式：编号 · 严重度 · 位置 · 证据 · 问题 · 建议。证据为当前代码原文（长行截取关键段）。

### 高

#### H1 · ~~高~~ **已证伪（2026-11-24 主审复核）** · API 管理页「用法示例」HTML 结构损坏，复制按钮从未渲染
- **复核结论：误报，勿实施。** 原始字节核验 admin.py 422/424/426/428 四行：`<code>`×1、`</code>`×1、`<button`×1、`</button>`×1 均存在且 `</code>` 先于 `<button`，结构完整。本条是审查时读取工具对 `api_key=` 后内容做密钥打码、把 `</code><button` 一并吞掉造成的视觉误判。保留此条仅为留痕。
- 位置：`app/admin.py:422,424,426,428`；相关 `app/static/admin.css:105-106,272`、`app/static/admin.js:350`
- 证据：`<div class="code-line"><span class="code-tag">随机图</span><code>/api/random?api_key=[redacted] type="button" class="copy-btn" data-copy="…">复制</button></div>` —— `<code>` 后没有 `</code><button`。实际调用 `_render_api_panel('tok','MYKEY123',True)` 输出：`<button` 计数 1（仅「保存秘钥」），`</code>` 计数 0。`git log -L` 显示该行自初始提交 `a4a6c33` 即如此。
- 问题：浏览器把 `type="button" class="copy-btn" data-copy="…">复制` 当作 `<code>` 文本渲染（被 `.code-line code{white-space:nowrap;text-overflow:ellipsis}` 截成一行乱码），`</button>` 为孤立结束标签被忽略；admin.js:350 的 `.copy-btn` 点击复制处理器永远匹配不到元素。页面右上角却写着「点击复制」。
- 建议：改为 `<code>…</code><button type="button" class="copy-btn" data-copy="…">复制</button>`（4 行同改）；顺手把 `data-copy` 里的 key 保持与 input 同源；在 `test_admin.py` 加 `self.assertEqual(page.count('class="copy-btn"'), 4)` 与 `self.assertIn('</code><button', page)`，否则此类结构性错误测试永远抓不到（现有测试只查字符串存在，不查 HTML 合法性）。

#### H2 · 高 · 浅色主题主按钮文字对比度 1.81–2.98:1
- 位置：`app/static/tokens.css:81,116-117,130,192`
- 证据：`:root{--grad:linear-gradient(120deg,#818cf8,#c084fc 55%,#22d3ee);--btn-primary-bg:var(--grad);--btn-primary-text:#0e1024}`；`[data-theme="light"]{ … --btn-primary-text:#ffffff }`（L192），但 **`--btn-primary-bg` 未在 light 重定义**。
- 问题：白字压在同一渐变上：起 `#818cf8` 2.98、中 `#c084fc` 6.98、末 `#22d3ee` **1.81**（WCAG 2.1 AA 正文需 4.5）。影响登录「登 录」（login_html.py:45 `.btn-primary`、admin_web.py:116 `.btn`）、「保存并应用」「开始全库分类」「重新计算指标」「开始相似图扫描」等全部 `.ui-btn.primary/.btn.primary`。深色主题同位置为 6.30 / 7.11 / 10.39，全部达标。
- 建议（二选一，均已计算）：① 最小改动——删除 tokens.css:192 的 `--btn-primary-text:#ffffff` 覆盖，浅色沿用 `#0e1024`（6.30 / 7.11 / 10.39）；② 若坚持白字，在 light 重定义 `--btn-primary-bg:linear-gradient(120deg,#4338ca,#7e22ce 55%,#0e7490)`（白字 7.90 / 6.98 / 5.36）。同时在 `test_ui_refactor.py` 加一条对比度护栏（读 tokens.css 解析 hex，复算 ≥4.5）。

#### H3 · 高 · 浅色主题语义色 / 强调色文字对比度不达标
- 位置：`app/static/tokens.css:142-155`（light）；消费点 `ui.css:187-204`（`.ui-badge.*`）、`admin.css:26 .status.on/.off/.bad`、`:94 .api-badge.on`、`similar.html:54 .sim-progress`、`trash.html:44 .trash-remain`、`index_html.py:67-73 .card-status.*`、`admin_web.py:125 .foot a`、`gallery_html.py:155 .card-tag`、`admin.py` 各 `.notice.error/.eyebrow`
- 证据（实算，底色 `#eef0fa`，括号内为对应 soft 底）：`--success:#059669` 3.32（3.47）；`--danger:#e11d48` 4.13（4.06）；`--warning:#b45309` 4.42（4.55）；`--info:#0284c7` 3.60（3.57）；`--accent:#6366f1` 3.93（accent-soft 3.40）。这些都是 11–13px 正文/徽标字号，不是大字。
- 问题：浅色主题下「正常/失败/警告」状态徽标、链接色、chips、强调小字对低视力用户不可辨；状态色恰好是最需要被看清的信息。
- 建议（候选值已复算，均 ≥5）：light 下 `--success:#047857`（4.83 / 5.05）、`--danger:#be123c`（5.53 / 5.43）、`--warning:#92400e`（6.24 / 6.43）、`--info:#0369a1`（5.22 / 5.17）；新增 `--accent-text:#4f46e5`（5.53）供文字/链接使用，`--accent:#6366f1` 仅用于填充/边框/图标；把 `.foot a`、`.card-status a`、`.eyebrow`、`.ui-chip`、`.filter-chip`、`.sim-progress`、`.trash-remain` 改引 `--accent-text`。

#### H4 · 高 · 频道分类页吸顶工具条被外壳吞掉（任何视口宽度）
- 位置：`app/static/admin.css:56`（规则）、`app/admin.py:537`（`<div class="toolbar">`，含「N 个分类 · N 个来源 · 全部启用 / 全部停用 / 新增分类 / 保存并应用」）；对照 `app/static/ui.css:16-19`、`app/static/admin.css:535`
- 证据：`.toolbar { position:sticky; top:8px; z-index:5; … }`；顶栏 `.ui-topbar{position:sticky;top:0;z-index:60}`（高 56px），次级页签 `.ui-subtabs{position:sticky;top:56px;z-index:50}`（≈44px）。全文件 grep 仅有 L56 与 L254（flex 方向）两处 `.toolbar` 规则，**没有任何断点把它改回 static**。
- 问题：向下滚动后工具条停在视口 8px 处，完全处于顶栏（0–56px）之下，z 5 < 50/60，被整条遮住；≤760px 时顶栏折成两行（≈100px）同样遮住。用户在长分类列表底部改完配置找不到「保存并应用」，只能滚回顶部。`.config-section{scroll-margin-top:72px}` 说明作者按旧 72px 壳层高度估算过，但 11-21 新壳层（56 + 44）后未同步。
- 建议：在 tokens.css 定义 `--shell-topbar-h:56px;--shell-subtabs-h:44px`，`.toolbar{top:calc(var(--shell-topbar-h) + var(--shell-subtabs-h) + 8px);z-index:40}`；`@media(max-width:760px){.toolbar{position:static}}`（此时 `.ui-subtabs` 已 static，顶栏变高，吸顶意义不大）；更彻底：把「保存并应用」迁到底部固定操作坞（复用 similar 页 `.sim-actionbar` 模式 + 安全区），工具条只留计数与筛选。

#### H5 · 高 · skip-link 被吸顶顶栏遮住（控制台 5 页 + 门户）
- 位置：`app/static/admin.css:20`；`app/index_html.py:30`（CSS）、`:103`（`<a class="skip-link">`）、`:104`（`<header class="ui-topbar">`）；对照 `app/gallery_html.py:32`（正确做法 `z-index:130`）
- 证据：admin.css `:20` `.skip-link { position:fixed; left:12px; top:-60px; z-index:20; … } .skip-link:focus { top:12px; }`；index `.skip-link{…top:-60px;z-index:60…}`；顶栏 `z-index:60`。
- 问题：控制台壳层（`/admin`、`/admin/categories`、`/admin/tag-rules`、`/admin/stats`、`/admin/export`、`/admin/api`、`/admin/junk`、similar、trash 共用 admin.css）skip-link 聚焦后滑到 `top:12px`，落在 0–56px 顶栏之下且 z 更低 → 不可见；门户页 z 同为 60，但 skip 在 DOM 中先于 header，同层级后者绘制在上 → 同样被盖。键盘用户按 Tab 第一下焦点「消失」。
- 建议：删除 admin.css:20 与 index_html.py:30 两份重复定义，统一在 ui.css 定义一次：`.skip-link{position:fixed;left:12px;top:-60px;z-index:var(--z-skip,130);…}.skip-link:focus{top:12px}`；gallery 的 130 并入同一变量（见 M24 层级表）。

#### H6 · 高 · `--text-weak` 对比度不达标，且用于 9–12px 小字
- 位置：`app/static/tokens.css:26`（dark `#646a94`）、`:142`（light `#8b90b4`）；消费点：`ui.css:108 .ui-footer`、`:259 .ui-help`、`:432 .ui-load-more-meta`；`admin.css:32 .cards small`（10px）、`:50 .subhead span`（11px）、`:66 .rule-count`（10px）、`:94 .api-examples-hint`（11px）、`:302 .ai-overview small`（11px）、`:325 .ai-validation-progress span`（10px）、`:341` 评估表 `small`（10px）、`:383 .hour-cell small`（**9px**）、`.errors li code`；`similar.html:57 .sim-actionbar .sim-active`（12px）；`gallery_html.py .tag-tabs-head/.grid-progress/.auto-note/.placeholder`
- 证据（实算）：dark `#646a94` on `#0e1024` = **3.60**，on 8% 白色浮起面 = 2.97；light `#8b90b4` on `#eef0fa` = **2.74**。
- 问题：三级文字色用于全站说明/计数/时间戳/页脚，字号 9–12px，AA 要求 4.5；9–10px 本身也低于可读下限。
- 建议：dark `--text-weak:#868cb8`（5.77 / 浮起面 4.75）；light 没有更浅的余量——`#6b7095` 仅 4.22——建议 light 直接 `--text-weak:#5d6284`（与 `--text-sub` 同值，放弃第三层级）并把 9/10px 全部升到 11/12px（`--fs-11` 新令牌）；`similar.html:57` 的 `--text-weak` 改 `--text-sub`。

#### H7 · 高 · 全部弹层无焦点陷阱，背景不 inert（与 §9.1 文档冲突）
- 位置：`app/static/ui-dialog.js:36-43`；`app/static/admin.js:486-521`（频道选择器）；`app/gallery_html.py:668`（灯箱）、标签弹窗 Esc 监听；`app/admin.py:1634-1660`（junk 灯箱）
- 证据：ui-dialog.js 只处理 `Escape` 与 `Enter`（L41-43），无 `Tab`；admin.js:520 `if (e.key === 'Escape') { e.stopPropagation(); closePicker(); }`；六个脚本 grep `key === 'Tab'` = 0、`inert` = 0。junk 灯箱 `show()` 只做 `box.hidden=false; document.body.style.overflow='hidden'`，不移动焦点、不记录/归还焦点。
- 问题：`aria-modal="true"` 只是声明，Tab 会跑到遮罩下的页面（地址栏之前的最后一个可聚焦元素），读屏用户可游走到背景内容；junk 灯箱打开后焦点仍留在被遮住的缩略图上。
- 建议：在 ui-dialog.js 增加通用 `window.uiTrapFocus = function(container){ container.addEventListener('keydown', e => { if (e.key !== 'Tab') return; const f = container.querySelectorAll('button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])'); if (!f.length) return; const first = f[0], last = f[f.length-1]; if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); } else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); } }); }`；各弹层打开时调用，并对 `<main>` 设 `inert`（关闭时移除）；junk 灯箱 `show()` 首行 `box.querySelector('.jl-close').focus()`，`hide()` 归还 `document.activeElement`。同时修正 PROJECT_ANALYSIS §9.1 的表述或补实现。

### 中

#### M1 · 中 · ui.css 共享组件层 27 个类零使用，全站仍是两套组件体系
- 位置：`app/static/ui.css:64,173-184,229-291,292-311,314-341,344-373,392-408,410-433,435-447,451-452`
- 证据（脚本扫描模板 + 全部 JS 的类名出现次数）：零使用的类：`ui-brand-sub, ui-card, ui-card-title, ui-card-sub, ui-check, ui-field, ui-fieldset, ui-help, ui-hover-lift, ui-input, ui-label, ui-load-more, ui-load-more-btn, ui-load-more-meta, ui-modal, ui-modal-actions, ui-modal-box, ui-modal-title, ui-progress, ui-select, ui-skeleton, ui-switch, ui-table, ui-table-wrap, ui-textarea, ui-toast, ui-toast-box`。被使用的只有外壳/按钮/badge/chip/empty/dialog。与此同时：admin.css 自有 `.field/input/select/table/.card`、similar.html:18 `.sim-card`、trash.html:19 `.trash-card`、admin_web.py:106 `.login-card`、index_html.py:56 `.card`；gallery_html.py:228 `.toast-box` 与 ui.css:344 `.ui-toast-box` 的 `bottom:84px;z-index:1100` 完全一致——明显是复制后未收敛。
- 问题：「设计系统一次实现全站复用」目标未落地；死 CSS ≈ 290 行 / 7KB 每页白下载；组件变体靠各页手写，正是 (d) 维度不一致的根源。
- 建议：二选一并在 INVENTORY.md 记录决策——A）删死块，承认 ui.css 只做外壳；B）分页迁移（推荐）：① admin.css 表单块 → `.ui-field/.ui-input/.ui-select/.ui-textarea/.ui-check`（M18 一起做）；② `.stats-card/.sim-card/.trash-card/.login-card/.card` → `.ui-card + .ui-card-title/.ui-card-sub`；③ gallery `.toast-box` → `.ui-toast-box`；④ similar/trash 加 `.ui-skeleton`（M35）；⑤ 删除 ui.css:314-341 `.ui-modal`（弹窗已统一到 ui-dialog）。每迁一页加一条「旧类不得再出现」的护栏测试。

#### M2 · 中 · 静态资源版本号三轨且已过期；静态路由无 Cache-Control
- 位置：`app/admin.py:571-574,592-593,603-604,628`；`app/gallery_html.py:21-22,382`；`app/index_html.py:18-19,172`；`app/login_html.py:13-14`；`app/admin_web.py:96-97`；`app/static/similar.html:13-15,148`；`app/static/trash.html:13-16`；`app/webapi.py:175-232`
- 证据：`ADMIN_CSS_VERSION="20261121c"`，`ADMIN_JS_VERSION="20261106a"`，`ADMIN_THEME_JS_VERSION="20261106a"`，`TOKENS_CSS_VERSION="20261121a"`；`ui.css?v=20261121a` 在 7 处硬编码无常量；similar/trash 硬编码 `admin.css?v=20261121b`（admin.css 在 `9f32cb7` 已改并升到 c）；`<script src="/ui-dialog.js">` 5 处无 `?v=`。`git log -1` 显示 admin.js / ui.css / ui-dialog.js 最后修改均为 2026-11-22（c908ca5），admin-theme.js 为 11-08 —— JS 版本常量落后 16 天。`_serve_tokens_css/_serve_admin_css/_serve_admin_js/_serve_ui_dialog_js/_serve_admin_theme_js/_serve_ui_css` 全部 `return Response(content=…)` **不带 Cache-Control / ETag**。
- 问题：版本参数是唯一失效手段却没人维护；ui-dialog.js 改动后浏览器可能沿用旧缓存（取决于启发式缓存），同类页之间 CSS 版本不一致（控制台 c vs 相似/回收站 b）。
- 建议：新增 `app/static_rev.py`：启动时按文件内容 sha256 前 8 位生成映射，`rev('ui.css') -> 'a1b2c3d4'`；`render_shell` 与各页统一 `{rev('ui.css')}`；静态路由加 `headers={'Cache-Control':'public, max-age=31536000, immutable'}`（内容 hash 变即 URL 变）。`test_ui_dialog_and_selection.py:126` 钉死了无版本的 `<script src="/ui-dialog.js"></script>`，需同步改为正则 `<script src="/ui-dialog.js(\?v=[^"]+)?"></script>`。

#### M3 · 中 · 相似审核 / 回收站页的操作反馈条吸顶在顶栏之下
- 位置：`app/static/similar.html:26`；`app/static/trash.html:28`
- 证据：`#message { position:sticky; top:8px; z-index:3; margin:0; }`，元素 `role="status"`（similar:102 / trash:91）；外壳同 H4（顶栏 60、页签 50）。
- 问题：用户在页面中部点「移入回收站 / 保留两张 / 恢复 / 彻底删除」后，`similar.js:10 message('操作已保存')` 把反馈写进 sticky 条，但该条停在视口 8px 处被顶栏遮住，视觉反馈丢失（读屏仍能听到 role=status）。
- 建议：`#message{top:calc(56px + 44px + 8px);z-index:40}`（走 H4 的壳层变量）；或统一改为底部 `.ui-toast-box` 浮层（与图库页 `toast()` 一致，M7 一并处理 safe-area）。

#### M4 · 中 · 概览「推理设备」卡主值被省略号截断
- 位置：`app/static/admin.css:32`（`.cards strong{…white-space:nowrap;overflow:hidden;text-overflow:ellipsis}` 与 `.cards{grid-template-columns:repeat(auto-fit,minmax(170px,1fr))}` :249）；`app/admin.py:339`
- 证据：`<article class="accent" data-metric="inference_backend">…<strong>{inference_text}</strong><small title="{inference_title}">{inference_sub}</small>`；`9f32cb7` 只给 `[data-metric="inference_backend"] small` 加了 `white-space:normal;-webkit-line-clamp:2`，`strong` 仍 nowrap。卡宽 170–196px，减 padding 28 与 32px 图标 + 11px 间距后文字区约 100–125px；`核显 GPU（OpenVINO）` 17px ≈ 180px → 显示为「核显 GPU（O…」。
- 建议：`.cards article[data-metric="inference_backend"] strong{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.25}`；或把 `inference_text` 缩为「核显 GPU」，把「OpenVINO」并入 small（测试钉死的 `'GPU 回退 %d 次…' % _fb` 在 small，不受影响）。

#### M5 · 中 · 移动端触控目标 <40px 清单（15 处），`.ui-btn.small` 在触屏上压过 coarse 规则
- 位置 / 证据：
  - `admin.css:2` `.nav-link,.theme-button{height:34px}`；`:469` `@media(max-width:860px){.nav-link,.theme-button{height:32px}}` → 11 个次级页签 + 退出按钮 32px
  - `admin.css:262` `.danger{min-height:36px}`；`:263` `.row-head>.danger{min-height:32px}`（删除分类）
  - `similar.html:59` `.sim-actionbar .ui-btn{min-height:36px}`（底部主操作「移入回收站 / 保留两张」）；`:42` `.choices button{min-height:38px}`
  - `trash.html:47` `.trash-item-actions button{min-height:38px}`
  - `gallery_html.py:82` `.category-tab` 32px、`:92` `.tag-tab` 30px、`:96` `.tag-toggle` 32px、`:107` `.view-toggle button{width:40px;height:28px}`、`:109` `.filter-toggle` 32px、`:113` `.sel-toggle-btn` 32px、`:145` `.fav-btn,.tag-btn` 32px、`:223` 灯箱三按钮 38px、`:48` `.theme-toggle-btn,.settings-trigger` 36px
  - `index_html.py:80` `.portal-links a{min-height:36px}`；`ui.css:170` `.ui-btn.small{min-height:32px}`（门户主题按钮 index:114 用它）
  - `admin_web.py:122` `.theme-toggle` 36×36；`login_html.py:57` `.theme-toggle-btn`
- 问题：WCAG 2.5.8 目标尺寸 ≥24px 最低、44px 推荐，任务书要求 ≥40px；上述为主操作区。`ui.css:454-455` 的 `@media(pointer:coarse){.ui-nav-link,.ui-btn,.ui-load-more-btn{min-height:40px}}` 特异性 (0,1,0) 低于 `.ui-btn.small` (0,2,0)，触屏上仍是 32px。gallery:102-103 `.tab-scroll-btn` 用 `::after{inset:-5px}` 扩热区是正确做法，可推广。
- 建议：ui.css 增加 `@media(pointer:coarse){ .ui-btn.small,.ui-chip,.category-tab,.tag-tab,.tag-toggle,.filter-toggle,.sel-toggle-btn,.fav-btn,.tag-btn,.view-toggle button,.theme-toggle-btn,.settings-trigger,.nav-link,.theme-button,.portal-links a,.sim-actionbar .ui-btn,.choices button,.trash-item-actions button{min-height:40px} .view-toggle button{min-width:40px} }` 并把 `ui.css:170` 的 `min-height:32px` 包进 `@media(pointer:fine)`；或统一改用 `::after{position:absolute;inset:-6px}` 扩热区（无布局影响，推荐用于 chip 类）。

#### M6 · 中 · 底部固定元素缺 safe-area；viewport 未开 `viewport-fit=cover`
- 位置：`gallery_html.py:166` `.sel-bar{…bottom:18px…}`、`:216` `.lightbox-bottom{…bottom:18px…}`、`:228` `.toast-box{…bottom:84px…}`、`:235` `.back-top{…bottom:84px…}`；`ui.css:347` `.ui-toast-box{bottom:84px}`；`admin.css:496-500` junk 灯箱 `.jl-close{top:18px;right:18px}`；`gallery_html.py:8`、`index_html.py:5`、`admin.py:599` viewport meta 无 `viewport-fit=cover`
- 证据：仅 `similar.html:55` `bottom:calc(16px + env(safe-area-inset-bottom))` 正确；`grep safe-area-inset` 结果：gallery 0、admin.css 0、ui.css 0、index 0、trash 0。
- 问题：iPhone 竖屏 Home 条 34px 压住图库选择栏下沿按钮、灯箱信息条；toast / 返回顶部同理；junk 灯箱关闭按钮贴刘海/圆角。
- 建议：tokens.css 定义 `--safe-b:env(safe-area-inset-bottom,0px);--safe-r:env(safe-area-inset-right,0px)`；上述 `bottom:18px` → `calc(18px + var(--safe-b))`，`84px` → `calc(84px + var(--safe-b))`，`.jl-close{right:calc(18px + var(--safe-r))}`；三处 viewport meta 加 `, viewport-fit=cover`（没有它 `env()` 恒为 0）。

#### M7 · 中 · Toast 与返回顶部 / 选择栏重叠
- 位置：`gallery_html.py:228`（toast-box 居中 `bottom:84px`，`.toast{max-width:min(420px,90vw)}`:229）、`:235`（back-top `right:22px;bottom:84px;width:42px`）、`:166`（sel-bar `bottom:18px`，≤760 换两行约 100px 高，`:37/:263` 为它留 156/216px padding）
- 问题（几何推导）：≤760px 时 toast 宽 ≈ 90vw 居中，右端到达 `right:5vw`；back-top 占 `right:22–64px` → 水平重叠，且同一 `bottom:84px` → 3 秒内 toast 盖住返回按钮（toast z 1100 > back-top 110）。选择模式下 sel-bar 顶边约在 118px 高度 > 84px → toast 落在选择栏区域内并盖住「删除 / 收藏 / 加标签」按钮（1100 > 90）。
- 建议：`body.sel-mode .toast-box{bottom:calc(156px + var(--safe-b))}`（与 `:37` 的 padding 同源变量），`@media(max-width:640px){body.sel-mode .toast-box{bottom:calc(216px + var(--safe-b))}}`（注意 `216px` 字串被测试钉死，只改 toast 不动 `.shell` 规则）；`body.sel-mode .back-top{display:none}`；toast 宽改 `min(420px,calc(100vw - 88px))` 避开右下角。

#### M8 · 中 · 字号不走令牌，9–13.5px 共 11 档，含半像素
- 位置 / 证据（`font-size:` 字面值分布）：admin.css `{13px×28, 12px×28, 11px×27, 15px×7, 10px×5, 18px×5, 16px×3, 17px×2, 12.5px×2, 24px, 27px, 9px, .8rem, .9em, 1.15rem}`；gallery `{.95rem×3, 1rem×3, .68rem×3, .9rem×3, 1.3rem×2, 1.05rem, .7em, 16px, 14px, .66rem, 1.1rem, .98rem, .8rem}`；similar `{13px×6, 13.5px×4, 12px×3, 14px×2, 17px, 12.5px, 23px}`；trash `{13px×4, 13.5px×4, 17px, 23px, 14px, 12.5px, 12px}`；login `{1.1rem, 1.4rem}`；admin_web `{1.15rem, 1.35rem, .95rem, .98rem, 1rem}`。tokens.css:68-73 只定义 `--fs-12/13/14/16/20/24`。
- 问题：三套单位（px / rem / em）并存；`.66rem`=10.56px（gallery:155 `.card-tag`）、`.68rem`=10.88px（`:138 .m-overlay`）、9px（admin.css:383）低于可读下限；12.5/13.5px 为半像素栅格对不齐；h2 24px（admin.css:18）、`similar.html:52 .sim-title` 23px、`trash.html` 23px 三个「页标题」三种字号。
- 建议：tokens 增加 `--fs-11:11px;--fs-18:18px;--fs-28:28px`；映射表：9/10→11，.66/.68/.7em→11，12.5→12，13.5/15→14，17/18→18，23/24→24，27→28；新增 `tests/test_ui_font_tokens.py`（仿 `test_ui_radius_tokens.py`）先对 gallery/index/login/similar/trash/admin_web 生效，admin.css 以白名单过渡。

#### M9 · 中 · 断点 10 套并存；ui.css 注释声称的断点不存在
- 位置 / 证据（`@media(max-width:` 去重）：admin.css `[560,600,640,660,719,720,760,800,860,900,1100]`；ui.css `[760]`；gallery `[520,640,760]`；index `[520,720]`；similar `[420,640]`；trash `[640]`。`ui.css:10` 注释「断点：1100 / 760 / 520」——文件内只有 760。
- 问题：719 与 720 仅在恰好 720px 视口有差异；600/640/660 三个「窄屏」阈值并存；图库 520 与门户 520 同值但 640/720 不同；维护者无法判断「手机档」是哪一档。
- 建议（媒体查询不能用 `var()`，只能统一数值）：收敛为三档 **640 / 760 / 1100** 并写进 tokens.css 顶部注释作为规范；归并：719→760、720→760、600→640、560→640、660→640、800/860→760、900→1100；`ui.css:10` 注释改为「640 / 760 / 1100」；加 `test_ui_breakpoints.py`：所有 `@media` 的 max-width 必须 ∈ {640,760,1100}（admin.css 给豁免期）。

#### M10 · 中 · 主题切换逻辑复制 7 份，aria 状态不一致
- 位置：`admin-theme.js:6-21`（有 `aria-pressed`）；`gallery_html.py:386`（`themeToggle.textContent=d?'☀':'🌙'`，无 aria-pressed）；`index_html.py:177`；`login_html.py` 末尾内联；`admin_web.py:143-149`；`similar.html:132`；`trash.html:108`
- 问题：同一功能 7 处实现，图标语义相反（admin-theme 深色时显示 ☀ 表示「切到浅色」，gallery 深色显示 ☀ 但 label 不同），门户/图库/登录的主题按钮无 `aria-pressed`，读屏不知道当前主题；任一处修 bug（如 `prefers-color-scheme` 变化监听）要改 7 处。
- 建议：把 admin-theme.js 升级为全站 `ui-theme.js`：初始化 `data-theme`（含 `<html>` 内联引导脚本也移进来用 `document.documentElement.dataset.theme` 同步）、切换、`aria-pressed`、`matchMedia('(prefers-color-scheme: dark)').addEventListener('change')`、同步 `<meta name=theme-color>`；所有页只留 `<script src="/ui-theme.js?v=…"></script>`；`test_ui_refactor.py` 加「`tg-theme` 写入只允许出现在 ui-theme.js」。

#### M11 · 中 · inline onclick 与全局函数/变量污染
- 位置 / 证据：admin.py 13 处 `onclick=`（`removeRow(this)`、`batchToggle(true)`、`addRow()`、`toggleShowDisabled()`、`openChannelPicker(this)`、`toggleAllJunk()`，后者 `window.toggleAllJunk = function` admin.py:1824）；gallery_html.py 6 处（测试契约，见 §2）；login_html.py 7 处（`switchTab/setMsg/…`，全局函数 `switchTab,setMsg,setQrStatus,setPhoneHint,api,getQR,startQrPolling,cancelQR,sendCode,verifyCode,cancelPhone,resetPhoneForm` + 全局 `loginId,qrTimer,loginType`）；admin.js 顶层 `const form`(L2)、`let dirty`(L15)、17 个 `function` 声明无 IIFE；junk 页内联脚本 `var grid,btn,selAll,running,progressEl,logBody,scanBtn,stopBtn,pollTimer`(admin.py:1814-1880) 全局。
- 问题：`form`/`running`/`message`/`api` 都是常见名，任何后续脚本都可能撞；无法启用 CSP；junk 页 `var running` 与 `setRunning` 闭包状态混用。
- 建议：admin.js 包 `(function(){ … window.TGAdmin={removeRow,addRow,batchToggle,toggleShowDisabled,openChannelPicker}; })()`，模板 onclick 改 `onclick="TGAdmin.removeRow(this)"`；junk/login 内联脚本外移为静态文件并包 IIFE，用 `data-action` + `document.addEventListener('click', e => e.target.closest('[data-action]'))` 委托替代 onclick；gallery 的 6 处按 §2 同步改测试。

#### M12 · 中 · 分类行 DOM 双源：Python 模板 + JS 模板字符串
- 位置：`app/admin.py:437-517`（`_build_category_rows`）与 `app/static/admin.js:71-85`（`addRow()` `row.innerHTML = \`<div class="row-head wide">…\``）
- 问题：同一行的字段（名称/目录/启用开关/来源 textarea/`<details class="rules">` 下 4 个规则字段）在两种语言里各写一遍；已出现差异（JS 版 `#00` 占位、`aria-labelledby` 由 `renumber()` L35 事后补）。改一个字段要动两处，且 `test_admin.py::test_page_renders_dashboard_and_category_rules` 只覆盖 Python 版。
- 建议：服务端输出一个空行 `<template id="category-row-tpl"><section class="category-row">…name_0/category_0/…</section></template>`，`addRow()` 改为 `host.appendChild(tpl.content.firstElementChild.cloneNode(true)); renumber(); updateRowSummary(…)`；或行完全由 JSON 客户端渲染。

#### M13 · 中 · innerHTML 拼接点 4 处（含 1 处服务端字符串直出）
- 位置 / 证据：`gallery_html.py:702` `grid.innerHTML='<p class="grid-empty">加载失败: '+m+'</p>'`（`m` 来自 `d.detail||d.msg`，同文件 `:652` 对同类消息做了 `.replace(/</g,'&lt;')`，此处漏）；`admin.js:421` `list.innerHTML = '<div class="picker-empty">没有匹配「' + q + '」的频道。</div>'`（q 为用户自己输入的搜索词，自反射）；`admin.js:462` `list.innerHTML = '…获取频道列表失败：' + String(err && err.message || err) + '…'`；`admin.py:1894` `vals[2].innerHTML = '<b>' + d.pending_count + '</b> 张待确认 · …'`（数值，低风险）。
- 说明：真正的用户内容路径（频道名 `admin.py:1710 _html.escape(rel)`、标签 `gallery:449 chip.textContent`、文件名 `similar.js:6 textContent`、相册名 `albumGrid.textContent`）均安全，无存储型 XSS 发现。
- 建议：702/421/462 改 `textContent` 或 `replaceChildren(Object.assign(document.createElement('p'),{className:'grid-empty',textContent:…}))`；1894 拆成 `<b>` 节点 + 文本节点；`test_ui_dialog_and_selection.py` 加护栏：源文件中 `innerHTML` 赋值右侧不得出现 `'+`/`+ '` 拼接（白名单静态字符串）。

#### M14 · 中 · fetch 错误处理缺口（4 处）
- 位置 / 证据：`similar.js:10` `const result=await response.json();`（无 `response.ok`；500/HTML 时抛 `Unexpected token '<'` 直显给用户）；`trash.html:228,261` 同样；`admin.py:1930` junk `poll()` `.then(function(r){return r.json();}).then(…).catch(function(){})` —— 无 ok 检查、异常静默 → 会话过期后每 4s 空转无任何提示；`login_html.py:96` QR 轮询 `…catch(e){}}),2000)` 静默、无 `document.hidden`、无次数上限。正面示范：`admin.js:284 refreshStatus`（AbortController 12s、`response.status === 401` 跳转、指数退避）、`similar.js:11`（`AbortSignal.timeout(15000)`）。
- 建议：抽 `ui-http.js`：`window.tgFetch = (url, opt={}) => { const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), opt.timeout ?? 15000); return fetch(url, {credentials:'same-origin', ...opt, signal: ctl.signal}).then(r => { if (!r.ok) throw Object.assign(new Error(r.status === 401 ? '登录已过期，请重新登录' : '请求失败（HTTP ' + r.status + '）'), {status: r.status}); return opt.raw ? r.text() : r.json(); }).finally(() => clearTimeout(t)); }`；similar/trash/junk/login 全部改用；401 时统一 `location.assign('/admin/login?expired=1')`（与 admin.js:303 口径一致）。

#### M15 · 中 · 轮询/定时器在后台标签页不暂停、无上限
- 位置 / 证据：`admin.py:1879` `pollTimer = setInterval(poll, 4000)`（junk 扫描，无 `document.hidden` 判断）；`admin.py:1631` `setInterval(refresh,15000)`（相似检测状态，仅 `if(document.hidden)return;` 短路但仍每 15s 唤醒）；`login_html.py:96` QR `setInterval(…,2000)`：`switchTab('phone')`（`:90`）不清 `qrTimer`，切页签后仍轮询到二维码过期；`admin.js:341` `setInterval(updateRefreshLabel,1000)` 每秒改 DOM 文本（页面级，可接受）。
- 建议：`ui-http.js` 附 `tgPolling(fn, ms)`：`visibilitychange` 时 clear/重启，401 停止，连续 N 次失败提示；`switchTab` 内 `clearInterval(qrTimer); qrTimer=null;`；QR 轮询加 `if(document.hidden) return;` 与 150 次上限后显示「二维码已过期，请刷新」（`setQrStatus` 已有该文案）。

#### M16 · 中 · 图库瀑布流每张图触发 3 次全量重排
- 位置：`gallery_html.py:470`（`img.onload` → `correctRatio` :556 → `queueMasonryLayout` :546 → `layoutMasonry` :533-560）；`:532 MASONRY_GAP=12`；`:553` 200ms 兜底
- 证据：`queueMasonryLayout` 每次调用 = 同步 1 次 + rAF 1 次 + `setTimeout` 200ms 1 次，每次 `layoutMasonry` 都 `getComputedStyle(grid).gridTemplateColumns`（读）后遍历**全部** `.image-card` 写 `gridRowEnd`。每页 60 张（`:389 pageSize=60`）→ 180 次全量遍历；连续加载 5 页 300 卡时每张新图 onload 仍重排 300 卡；`+70`（覆盖层高度）与 `MASONRY_GAP=12` 与 CSS `column-gap:var(--space-3)` 硬耦合。
- 建议：`queueMasonryLayout` 内合并为「本帧只排一次，200ms 兜底只在首图/resize 时触发」；`colGap` 从 `getComputedStyle(grid).columnGap` 读；长期方案：`@supports (grid-template-rows: masonry)` 下改 CSS 实现，JS 仅做回退。

#### M17 · 中 · 回收站一次性渲染全部条目
- 位置：`app/admin_web.py` `admin_trash_list`：`items = review.list_items(server.data_dir, 'trash', limit=None)`；`trash.html:196-205` `load()` → `grid.replaceChildren()` 后 append 全部 `article.trash-card`（图 `loading=lazy`，但 DOM/内存全量）
- 问题：7 天回收站可达数百至上千张；每 4s 的 decide 后 `load(true)` 全量重建。
- 建议：接口加 `limit/offset`，前端复用图库 `IntersectionObserver` + ui.css `.ui-load-more`（M1 正好启用）；或至少 `content-visibility:auto` + `contain-intrinsic-size` 给 `article.trash-card`。

#### M18 · 中 · admin.css 元素级全局规则互相覆盖
- 位置：`admin.css:44` `button { padding:10px 14px; … }` vs `:258` `button,.btn{min-height:40px;padding:0 15px;…}`；`:62` `.field,label { display:block; margin:9px 0; font-size:13px; font-weight:700; }` + `input:not([type=checkbox]),textarea,select { display:block; width:100%; min-height:42px; … }`；反向修补 `:198` `.check-label input{width:auto;margin:0}`、`:97` `.api-key-row input{flex:1;min-width:0}`、`:410` `.picker-tools .picker-search`、admin.py:1432 `<input … style="width:100%">`
- 问题：所有 `<label>` 被迫块级加粗（包括 `.junk-thumb label` 这个图片容器、`.switch-field label`、`.check-label`），所有非复选 input 强制 `width:100%;min-height:42px`，任何内联小输入都要覆盖；`button` 两段基线以后者为准，前者 `font-weight:700;transition…` 仍生效，读者需拼两行才知道最终样式。
- 建议：删除 `:44` 与 `:62` 的元素级规则，改为作用域类 `.ui-form label{…}`、`.ui-input`（M1 已定义）；admin.css 表单块一次性迁移；`test_ui_radius_tokens.py` 旁加「不得出现裸 `label{`/`input{`/`button{` 选择器」护栏。

#### M19 · 中 · 死 CSS 与「用未定义」
- 位置 / 证据（死）：`admin.css:71` `.dashboard.stale .cards article{opacity:1;…}` —— `admin.js:303` 只 `classList.remove('stale')`，全站无人 `add`（`test_admin.py:118` 还钉死「不得 add」→ 规则永远无效）；`admin.css:205-212` `#maintenance …` 6 条规则（模板 `grep id="maintenance"` = 0）；`:478-484` `.hero-actions/.hero-inner`（旧壳层，模板 `hero-` 0 处）；`.maintain-note`；`gallery_html.py:197-198` `.grid-sentinel`（JS 从未创建）；`:261` 内 `.home-link{padding:0 10px}`（无该元素）；`similar.html:36-38` `figcaption b`、`.sim-score .tag`（similar.js:6 figcaption 是纯文本）。（用未定义）：`admin.css` 对 `.section-head` 只有 `.junk-page .section-head`（:349-350）作用域规则，AI/导出/API/标签规则页 8 处 `<div class="section-head">`（admin.py:873,884,961,967,975,1373,1592,1752）无通用布局规则，只能靠内联 `style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"`（:884、:1785）把按钮放到右侧。
- 建议：删上述死块（约 45 行）；新增 `.section-head{display:flex;justify-content:space-between;align-items:flex-start;gap:var(--space-4);flex-wrap:wrap}`，删除 :884/:1785 两处内联；`.stale` 若确不再用，连同 admin.js:303 一起删。

#### M20 · 中 · 内联 style 残留（admin.py 28 行 + 其它页）
- 位置 / 证据：admin.py `[682,716,717,726,865,874,884,885,886,887,976,1185,1207,1208,1250,1333,1390,1391,1425-1428,1432,1435,1442,1455,1731,1785]`（统计柱宽、导出表 `table-layout:fixed`/右对齐、`<th style="width:18%">`×4、AI 页 `margin-top:*`/`max-width:760px`/`flex:1 1 100%`/`color:var(--text-secondary);font-size:12px`、进度条宽度）；gallery_html.py:314 两枚按钮 `style="display:none"` + JS 15 处 `.style.x=`；index_html.py:167 `style="display:none"`、`:199 style.display=''`；login_html.py:71/76/79 `margin-top`；similar.html:103、trash.html:92 tools 行；admin.js:240 `bar.innerHTML='<div class="job-bar"><i style="width:'+pct+'%">…'`。
- 问题：PROJECT_ANALYSIS §10.3 把 ai-classify 内联列为遗留，现仍全部在位；`style="display:none"` 与 `[hidden]` 两套显隐机制并存。
- 建议：`<th style="width:18%">` → `<colgroup><col style="width:18%">…`（或 `.ai-label-table th:nth-child(1){width:18%}`）；`style="display:none"` → `hidden`；进度/柱宽用 `style="--pct:37%"` + `.prog-fill{width:var(--pct)}`（数据驱动保留，但只传变量）；`margin-top` 类内联 → 工具类 `.mt-2/.mt-3/.mt-5`（ui.css 补 3 个）。

#### M21 · 中 · `!important` 27 处，旧层与「MP v3 最终层」叠加，同一选择器双定义
- 位置 / 证据：admin.css `!important` 27 处：`:286 .task-output{display:block;margin-top:22px!important}`、`:453 .action-title .actions{display:grid!important}`、`:473 …!important`、`:336 .ai-review-frame img{width:100%!important;height:100%!important}`、`:260 transform:none!important`、`:357 .junk-page [hidden]{display:none!important}`、`:79/:490` reduced-motion ×6、`:73 .sr-only` ×9。双定义：`.danger` `:46 {padding:7px 10px;font-size:12px}` vs `:262 {min-height:36px;padding:0 12px}`；`.copy-btn` `:106 {height:26px}` vs `:272 {min-height:30px}`；`.nav-link` `:2 height:34px` vs `:469 32px` vs `:255 32px`。文件自注释 `:443`「MP v3 统一控件最终层（唯一权威，覆盖历史逐轮叠加）」但其上 440 行旧层未删。
- 问题：改任何旧层规则都可能被最终层无声覆盖，`!important` 是这种叠加的补丁；ui.css 只有 1 处（`[hidden]`），说明新代码不需要这种手段。
- 建议：做一次「最终值回填」：把 443+ 行的最终声明写回原选择器、删除旧声明，直到 `!important` 归零（`[hidden]`、`.sr-only`、reduced-motion 三类交给 tokens.css 全局那份，删 admin.css:79/490）。

#### M22 · 中 · 全局规则在 3 个文件重复定义
- 位置：`:focus-visible` tokens.css:197 / admin.css:73；`.sr-only` tokens.css:206 / admin.css:73（各 9 个 `!important`）；`@media(prefers-reduced-motion)` tokens.css:226 / admin.css:79 / admin.css:490；`[hidden]{display:none!important}` ui.css:450 / admin.css:357 / login_html.py:59
- 建议：只保留 tokens.css（+ ui.css 的 `[hidden]` 一份即可），删除其余 5 处；加 `tests/test_ui_no_duplicate_globals.py` 扫描 `:focus-visible{`/`.sr-only{`/`prefers-reduced-motion`/`[hidden]{` 在 app/static 与模板中的出现次数 ≤1。

#### M23 · 中 · admin.css 硬编码颜色 4 hex + 23 rgba（含整段不走令牌的 junk 灯箱）
- 位置 / 证据：`:64` `.switch i::after{background:white}`、`rgba(0,0,0,.2)`；`:363` `.detection-actions .detection-review{color:var(--text,#e7edf9);background:var(--primary-soft,#eef0ff)}`（回退值是深色配色）；`#34415a` ×2；`:11` body 光晕 `rgba(129,140,248,.14)`、`rgba(147,51,234,.05)`、`rgba(192,132,252,.1)`、`rgba(34,211,238,.09)`、`rgba(99,102,241,.07)`、`rgba(8,145,178,.05)`（品牌色字面量，令牌改了它们不跟）；`:496-500` junk 灯箱 `rgba(5,7,12,.92)`、`rgba(255,255,255,.72/.25/.12/.26)`、`#fff`、`rgba(0,0,0,.5)`；`rgba(0,0,0,.04/.1/.35)`、`rgba(8,12,24,.55)`、`rgba(16,24,40,.04)`、`rgba(255,255,255,.22)`
- 问题：32be65b 的「五页颜色清零」只覆盖五个页面，admin.css 这 56KB 仍有 27 处字面色；`--text/#e7edf9` 回退在令牌缺失时会呈现深色文字压浅底。
- 建议：`rgba(129,140,248,.14)` → `color-mix(in srgb,var(--accent) 14%,transparent)`，其余品牌字面量同理映射到 `--accent/--chart-6/--chart-2/--info`；junk 灯箱改 `background:color-mix(in srgb,var(--bg-base) 92%,transparent)`、按钮 `background:var(--bg-raised);color:var(--text-main);border-color:var(--border-strong)`、说明文字 `var(--text-sub)`；删除所有 `var(--x,#fallback)` 的回退值。

#### M24 · 中 · z-index 无单一层级表，已出现倒挂
- 位置 / 证据：gallery：backdrop 0 / shell 1 / 卡片 hover 2 / fav 3 / popover 20 / sticky 60 / 拖框 75 / **tag-modal 80** / **sel-bar 90** / back-top 110 / lightbox 1000-1001 / toast 1100 / skip 130；admin.css：toolbar 5 / skip 20 / subtabs 50 / topbar 60 / junk-lightbox 120 / picker-overlay 1200；ui.css：topbar 60 / ui-modal 1000（死）/ toast 1100 / dialog 1200。`gallery_html.py:244 .tag-modal{z-index:80}` < `:166 .sel-bar{z-index:90}`。
- 问题：短屏（横屏 360px 高）选择模式下打开「添加标签」弹窗，底部选择栏会画在弹窗之上；H4/M3 的遮蔽本质也是层级问题；`ui-dialog.js:11` 注释写了 1200 的理由但没有任何地方列出完整层级。
- 建议：tokens.css 定义 `--z-popover:80;--z-sticky:60;--z-subtabs:50;--z-dock:90;--z-modal:1000;--z-toast:1100;--z-skip:130`，ui.css 顶部写层级注释表；`.tag-modal` → `var(--z-modal)`；所有 fixed/sticky 元素只引用变量（可加 `test_ui_zindex.py` 扫描裸 `z-index:` 数字）。

#### M25 · 中 · TG 登录页：页签无 tab 语义，状态消息无 aria-live，无 autofocus
- 位置：`login_html.py:66` `<div class="tabs"><button class="tab active" …>`（无 `role`/`aria-selected`/`aria-controls`）；`:32 .tab-content`（无 `role="tabpanel"`）；`:82 #globalMsg`、`:68 #qrStatus`、`:80 #phoneHint`（`grep role=|aria-live` = 0）；无 `autofocus`（对照 admin_web.py:133 有）
- 问题：「二维码已过期」「验证码错误」「已发送到 +86…」对读屏静默；页签切换靠 `.active` 类，读屏不知道有两个页签及哪个选中。
- 建议：`<div class="tabs" role="tablist">`，`<button role="tab" id="tab-qr" aria-selected="true" aria-controls="pane-qr">`，面板 `role="tabpanel" id="pane-qr" aria-labelledby="tab-qr" hidden`；消息容器 `role="status" aria-live="polite"`，错误用 `role="alert"`；首个输入 `autofocus`。

#### M26 · 中 · 图库灯箱 `<img alt="">` 永远为空，aria-label 静态
- 位置：`gallery_html.py:291` `<img id="lightboxImg" alt="" …>`；`:660 openLightbox` 只设 `lbImg.src`、`lbInfo.textContent`、`lbCounter.textContent`；`:287` `aria-label="图片查看"`
- 问题：读屏用户打开灯箱只听到「图片查看，对话框」，不知道是哪张、第几张、尺寸多少（这些只在 `lbInfo` 文本里，但焦点在关闭按钮上）。
- 建议：`openLightbox` 内 `lbImg.alt = (item.filename||'图片') + '，' + (item.width||'?') + '×' + (item.height||'?')`；`lb.setAttribute('aria-label', '图片查看：第 ' + (idx+1) + ' / ' + items.length + ' 张')`；`.lightbox-info` 的 `pointer-events:none`（:217）保留。

#### M27 · 中 · 主导航顺序四页两种
- 位置：`admin.py:612-615`「工具箱 / 图库 / **相似审核 / 控制台**」；`similar.html:75-86`、`trash.html:63-74` 同；`index_html.py:104-117`、`gallery_html.py:276-280`「工具箱 / 图库 / **控制台 / 相似审核**」
- 问题：同一组 4 个入口在门户/图库与管理页顺序互换，鼠标/拇指记忆失效；移动端顶栏折行后「控制台」与「相似审核」在不同行。
- 建议：统一为「工具箱 / 图库 / 相似审核 / 控制台」（审核属图库延伸，控制台最右）；把 nav 片段抽成 `render_nav(active)`（Python 侧）或 ui-theme.js 同级的 `ui-shell.js` 注入（静态页 similar/trash 也能复用），从根上消除 4 份手写。

#### M28 · 中 · 控制台次级页签 11 项、与顶栏重复、双「当前页」
- 位置：`admin.py:554-570 render_navigation`（总览/频道分类/标签规则/图库统计/导出备份/AI 分类/图库检测/API 管理/相似审核/回收站/图库画廊 + 退出）；`similar.html:89` `href="/admin/junk" aria-current="page"`（同时顶栏 :81 `/admin/similar` 也是 current）；`trash.html:77` 同理
- 问题：「图库画廊」与顶栏「图库」重复；相似/回收站页在两个导航里各有一个 `aria-current="page"`（test_admin 钉死统计页恰 2 个，是顶栏 + 页签的刻意设计，但相似/回收站页标的是「图库检测」，语义变成「你在图库检测页」）；11 项在 390px 需横滑约 3 屏，无渐隐提示可滑。
- 建议：按任务分组 `采集：总览 · 频道分类 · 标签规则 ｜ 审查：图库检测 · 相似审核 · 回收站 ｜ 数据：图库统计 · 导出备份 · API 管理 ｜ AI 分类`，用 `<select aria-label="切换控制台分区">` 或两行分组（≤760）；删 `/gallery`；相似/回收站在页签用 `.is-context`（弱高亮）而非 `aria-current`，`aria-current` 只留顶栏。

#### M29 · 中 · 操作反馈文案自相矛盾、术语不统一
- 位置 / 证据：`admin.py:1785` 垃圾图「删除选中（N）」确认文案 `'确认删除勾选的图片？此操作不可恢复。'` vs 同页 `:1760` 「确认删除后进入回收站，7 天内可恢复」、`:1757` 「检测结果需人工确认后删除，确认后移入回收站」；`:398` 「接口秘钥」vs 代码/图库「API Key」；页面「图库检测」（:1752 标题）内含「相似图检测」（:1753）「文字广告检测」（:1758）三套叫法；similar 页「候选 / 候选组 / 候选图片」三种指称
- 问题：「不可恢复」会让用户放弃本可安全执行的整理；「秘钥」非规范写法。
- 建议：junk 删除按钮改「移入回收站（N）」，确认文案「将勾选的 N 张移入回收站，7 天内可在回收站恢复」；「秘钥」→「密钥」；页面标题统一「图库检测」下设「相似图」「文字广告」两个小节；similar 页统一「候选组」。

#### M30 · 中 · AI 页硬编码「Chinese-CLIP · CPU」，与概览「推理设备：核显 GPU」矛盾
- 位置：`admin.py:1384` `<article><span>本地 CLIP</span><strong>{model_state}</strong><small>Chinese-CLIP · CPU</small></article>`；概览 `:339` `inference_text` 来自 `status.inference_backend`（bf81ff7 已上线核显 OpenVINO）
- 建议：`<small>{html.escape(backend_label)}</small>`，`backend_label` 由 `status.get('inference_backend')` 映射（ort-cpu → 'CPU · ONNX Runtime'，ov-gpu → '核显 GPU · OpenVINO'），与概览共用同一映射函数。

#### M31 · 中 · theme-color / PWA 清单仍是旧「暗金」品牌；管理页无 theme-color
- 位置：`gallery_html.py:7`、`index_html.py:6` `<meta name="theme-color" content="#0e1024">`（固定深色）；`admin.py:595-605` 无 theme-color；`webapi.py:747-748` manifest `theme_color/background_color:"#0b0d12"`；`:754` 图标 `fill="#0b0d12"` + `stroke="#f1c453"` 金色
- 问题：浅色主题下手机状态栏仍深色；安装到桌面的图标是黑底金字，与靛夜 UI 完全两个品牌；`#0b0d12` 也不是当前 `--bg-base`（`#0e1024`）。
- 建议：manifest 改 `#0e1024`，图标改靛夜渐变（`<linearGradient id="g"><stop stop-color="#818cf8"/><stop offset=".55" stop-color="#c084fc"/><stop offset="1" stop-color="#22d3ee"/></linearGradient>`）；各页 `<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0e1024">` + light 版 `#eef0fa`；M10 的 ui-theme.js 切主题时同步 `document.querySelector('meta[name=theme-color]').content`。

#### M32 · 中 · 锚点 `scroll-margin-top` 按旧壳层高度估算
- 位置：`admin.css:54` `.config-section { scroll-margin-top:72px; … }`；`#ai-validation{scroll-margin-top:18px}`（grep `scroll-margin-top` 命中 admin.css 两处）；锚点 `#categories/#public-api/#disk-cleanup/#scan/#list/#log/#ai-validation/#similar-detection`
- 问题：吸顶层总高 100px（56 + 44），72px 仍被页签遮 28px，`#ai-validation` 被遮 82px；AI 页 `history.replaceState(... '#ai-validation')`（admin.py:1536）刷新后定位直接落到被遮位置。
- 建议：统一 `scroll-margin-top:calc(var(--shell-topbar-h) + var(--shell-subtabs-h) + 12px)`（≤760 页签 static 时改 `calc(var(--shell-topbar-h) + 12px)`，顶栏两行时变量需同步 ≈100px，建议把顶栏高度也做成随断点变化的变量）。

#### M33 · 中 · f-string `{{}}` 拼内联 JS 的维护成本（已出过整页 500）
- 位置：`admin.py:1460-1570`（AI 页 `bindAiValidation`，约 110 行 `{{ }}` 转义）、`:1631`、`:1634-1660`、`:1814-1960`（junk 页约 150 行）；`onclick="return uiConfirmClick(event,'…',{danger:true})"` 处须写 `{{danger:true}}`（`:1391/:1442` 等）
- 证据：`tests/test_admin_page_routes.py:3-6` 记录 2026-11-22 「弹窗替换在 f-string 模板里残留 `{danger:true}` 被当格式化字段（NameError: danger），容器内 267 测试全绿却漏掉整页 500」。
- 建议（分三步）：① 先把两段内联脚本外移为 `app/static/admin-ai.js`、`admin-junk.js`（走 M2 的版本机制），模板只留 `<script src>`——同时解决 M11 全局函数；② `admin.py` 的 14 个 `render_*` 迁到 Jinja2（FastAPI `Jinja2Templates`，`autoescape=True` 根治 M34 的漏转义，`{% include "shell.html" %}` 根治 M27/M10 重复），`render_shell` 变成真正的模板；③ gallery/index/login 最后迁——它们的测试直接读 `GALLERY_HTML` 常量做 `.count()/.split()`（§2），迁前先把测试改为「渲染后断言」。若暂不引入模板引擎，至少加一条测试：渲染结果中不得出现 `{danger`/`{enabled`/`{csrf` 等未求值占位（正则 `\{[a-z_]+(:|\})`）。

#### M34 · 中 · 未转义插值（配置来源，低风险但同类）
- 位置：`admin.py:406` `value="{pub_key}"`（`pub_key` 来自 config，未 `html.escape`）；`:1185` `value="{model_path}"`；`:1350` `str(label)`（`<b>` 标签名）、`:1356` `str(x.get('recommendation_text') or '')`、`:1315` `aria-label="标签 ' + str(x.get("label") or "")`
- 问题：与同文件大量 `_html.escape(..., quote=True)` 并存，属遗漏；配置含 `"`/`<` 即破版/自 XSS。
- 建议：全部 `_html.escape(str(x), quote=True)`；迁 Jinja2 后由 autoescape 兜底。

#### M35 · 中 · 加载态/骨架缺口（ui.css 骨架组件零使用）
- 位置：`similar.js:11 load()` 首屏 `#candidates/#trash` 空白直到 fetch 返回（无占位）；`login_html.py:68-69` `#qrImage` 空 div 直到 `innerHTML` 注入；`trash.html:88` 仅文字「正在加载…」；`ui.css:392-408 .ui-skeleton` 定义未用；对照正面：AI 页 `is-loading + aria-busy`（admin.py:1483）、admin 仪表盘 `.refresh-button.loading/.failed`（admin.css:26）
- 建议：similar 首屏渲染 4 个 `.sim-card` 骨架（`.ui-skeleton` 两行），fetch 完成后替换；QR 容器给 200×200 `.ui-skeleton` 占位；trash 用 6 张骨架卡替代文字。

#### M36 · 中 · 表单无字段级错误语义
- 位置：`admin.py:633 render_notice`（顶部一次性 `.notice`）；全站 `grep aria-invalid|aria-describedby` 在模板中 = 0；`input … required`（如 `:406`）只靠浏览器默认气泡
- 问题：服务端校验失败（如分类目录非法、来源重复）只在页顶显示一条通知，字段本身无标记，读屏用户提交后不知道哪个字段错了。
- 建议：校验失败重渲染时给字段加 `aria-invalid="true"` + `aria-describedby="err-<field>"`，字段下方 `<small class="ui-help" role="alert" id="err-<field>">`；客户端 `setCustomValidity` 触发同样结构。

### 低

#### L1 · 低 · API 密钥 `pattern` 多一层转义，允许反斜杠
- 位置：`admin.py:406` 源码 `pattern="[A-Za-z0-9_\\\\-]{{4,64}}"` → 渲染为 `pattern="[A-Za-z0-9_\\-]{4,64}"`
- 问题：字符类里 `\\` 是字面反斜杠，与提示「仅字母 / 数字 / 下划线 / 短横线」不一致。
- 建议：源码改 `pattern="[A-Za-z0-9_-]{{4,64}}"`。

#### L2 · 低 · 门户状态文字呈斜体
- 位置：`index_html.py:142/147/152` `<i></i><em></em>`；`:67 .card-status` 未重置 `em`
- 建议：`.card-status em{font-style:normal}` 或改 `<span>`。

#### L3 · 低 · 死变量 / 死参数 / 空 class
- 位置：`login_html.py:89,95,97,98,101` `loginType=` 赋值 5 处从未读取；`admin.py:585-589` `render_shell(heading, subtitle)` 自述「保留兼容」但无调用方使用其值（模板不渲染）；`admin.py:311` `failure_class=""` 时输出 `<article class="">`
- 建议：删 `loginType`；`render_shell` 去掉两个参数并更新 14 处调用（或至少在文档标注）；`class=""` 改条件拼接。

#### L4 · 低 · ≤760px 隐藏 `.gallery-search` 内全部按钮，清除按钮一并消失
- 位置：`gallery_html.py:261` `.gallery-search button{display:none}`；容器内含 `#gallerySearchButton`（:366）与 `#gallerySearchClear.gallery-search-clear`（:367， specificity (0,1,0) 低于 `.gallery-search button` (0,1,1)）
- 问题：手机上无法用输入框右侧的 × 清空搜索（只能靠 active-filter chips 的 ×）。
- 建议：改为 `#gallerySearchButton{display:none}`，`.gallery-search-clear{display:inline-flex}`（id 选择器仅改 CSS，不动 HTML，测试仍过）。

#### L5 · 低 · 相似页键盘当前组无可见高亮，进度无 aria-live
- 位置：`similar.js:13-25`（`1/2/s/←/→` 作用于 `hoverCard`）；CSS 无 `.sim-item.is-active`/`:focus-within`；`similar.html:101 #sim-progress` 无 `aria-live`
- 建议：`setHover` 加 `card.classList.add('is-active')`（其余移除），`.sim-item.is-active{outline:2px solid var(--accent);outline-offset:2px}`；`#sim-progress` 加 `aria-live="polite"`。

#### L6 · 低 · `similar.js` reload 无 busy 守卫，可并发竞争
- 位置：`similar.js:42` `el('reload').onclick=load`；`load()`（:11）每次 `replaceChildren()`，无 AbortController 存句柄、不禁用按钮（对照 trash.html:196 `load(force)` 有 `busy`）
- 建议：`load` 内 `if(loading) return; loading=true; reload.disabled=true; … finally{loading=false; reload.disabled=false}`。

#### L7 · 低 · 垃圾图删除日志首屏 30 行、轮询后全量
- 位置：`admin.py:1707` `log_lines[:30]`（首屏）；`:1908` `refreshList` 用 `d.log` 全量 `innerHTML`
- 建议：接口统一截断并返回 `truncated:true`，前端显示「仅显示最近 30 条」。

#### L8 · 低 · 两层 `backdrop-filter` 叠加，未处理 `prefers-reduced-transparency`
- 位置：`ui.css:16-26 .ui-topbar{backdrop-filter:blur(18px)}`、`admin.css:535 .ui-subtabs{backdrop-filter:blur(18px)}`、`gallery_html.py:244 .tag-modal{backdrop-filter:blur(3px)}`
- 建议：`@media(prefers-reduced-transparency:reduce){.ui-topbar,.ui-subtabs,.tag-modal,.ui-dialog-mask{backdrop-filter:none;-webkit-backdrop-filter:none}}`；页签层改实底 `background:var(--bg-base)`（它下面是顶栏阴影而非内容，模糊收益低）。

#### L9 · 低 · 输入框 16px 防缩放只在 ≤600px 生效
- 位置：`admin.css:488` `@media(max-width:600px){ … input,textarea,select{font-size:16px} }`；基线 `:62` 13px；图库 `:72 .gallery-search input` 与 `:261` 36px 高但字号未到 16
- 问题：601–760px（iPhone 横屏 / 大屏手机）聚焦仍触发 iOS 自动放大。
- 建议：规则放宽到 `@media(max-width:760px)`，或全站 `input,select,textarea{font-size:max(16px,1rem)}`。

#### L10 · 低 · `trash.html` 把 `ui-dialog.js` 放在 `<head>` 且无 `defer`
- 位置：`trash.html:16` `<script src="/ui-dialog.js"></script>`（其它页在 body 末尾：similar:148、gallery:382、index:172、admin.py:592）
- 建议：移到 `</body>` 前；测试 `test_ui_dialog_and_selection.py:126` 断言的是精确字串，移动位置不影响。

#### L11 · 低 · 门户 `/api/status` 无超时；会话卡用内联 display 显隐
- 位置：`index_html.py:206` `fetch('/api/status',{credentials…})` 无 AbortController（`/api/health` :187 有 catch 但也无超时）；`:167 style="display:none"`、`:199 sessionEl.style.display=''`
- 建议：接入 M14 的 `tgFetch`；显隐改 `hidden` 属性。

#### L12 · 低 · 控制台登录页无 `<main>` 地标；主题按钮 36px
- 位置：`admin_web.py:129` `<div class="login-card ui-auth-shell">`（`grep <main` = 0）；`:122 .theme-toggle{width:36px;height:36px}`
- 建议：`<main class="login-card ui-auth-shell">`；按钮 ≥40（并入 M5 的 coarse 规则）。

#### L13 · 低 · 版本徽章挤压移动端顶栏
- 位置：`admin.py:618` `<span class="ui-badge accent" title="构建版本">{release_version}</span>`，值形如 `release-20261121T004630`（25 字符，`ui.css:187 .ui-badge{white-space:nowrap}`）；≤719 仅隐藏了主题文字（admin.css:531）
- 建议：`@media(max-width:760px){.ui-topbar-tools .ui-badge{display:none}}` 或只显示短 hash（`release[-7:]`）。

#### L14 · 低 · 无 GZip 中间件，首访 CSS 81KB + JS 29KB 原样传输
- 位置：`main.py`/`webapi.py` `grep GZipMiddleware` = False；admin.css 56,256 B、ui.css 18,072 B、tokens.css 6,971 B、admin.js 29,479 B
- 建议：`app.add_middleware(GZipMiddleware, minimum_size=1024)`（NAS 内网影响小，外网/反代未压缩时明显）；长期合并 tokens+ui 为一个文件。

#### L15 · 低 · 模板输出大量空行
- 位置：`admin.py:125-378 _render_dashboard` 等每个元素间一个空行（11-06 空行规范化的副产物）
- 建议：`render_shell` 返回前 `re.sub(r'\n\s*\n+', '\n', html)`（注意 `<pre>` 无使用），或迁 Jinja2 时用 `trim_blocks/lstrip_blocks`。

#### L16 · 低 · 令牌别名双命名在新旧文件混用
- 位置：tokens.css:94-129 维护 24 个别名；admin.css 443+ 行（「最终层」）仍用 `--line/--muted/--surface`，ui.css 用 `--border/--text-sub/--bg-panel`
- 建议：INVENTORY 加规则「新代码只许用新名」，加 lint：`--muted|--faint|--line|--surface|--soft` 在 ui.css/gallery/index/login/similar/trash 中出现即失败（admin.css 豁免）。

#### L17 · 低 · admin.css 文件头缩进混排、单行 600+ 字符
- 位置：`admin.css:1-8` 4 空格缩进（从 f-string 抽出遗留），其后 0 缩进；`:32` 一行包含 `.cards article>i / >div / strong / small / inference small` 五条规则
- 建议：格式化（Prettier/css-beautify）一次，规则一条一行；不影响测试（测试只用 `split('.gallery-frame{')` 等针对 gallery 的方式）。

#### L18 · 低 · Service Worker 无 fetch 事件，PWA 名存实亡
- 位置：`webapi.py:737` 解码后仅 `install(skipWaiting)` + `activate` 清理 `tg-gallery*` 缓存，无 `fetch`；仅 gallery 注册（gallery_html.py:19）
- 建议：要么删除 manifest/sw 注册（减少一面），要么补离线壳（缓存 tokens/ui.css + 空态页）并在 activate 里按版本前缀清理。

#### L19 · 低 · 统一弹窗 `aria-label` 固定为「确认对话框」
- 位置：`ui-dialog.js:24` `aria-label="确认对话框"`，`uiAlert` 模式亦如此；文本 `<p>` 无 `id` 可被 `aria-describedby` 引用
- 建议：`open()` 内 `card.setAttribute('aria-label', mode==='prompt'?'输入对话框':opts.danger?'危险操作确认':'确认对话框')`，`textEl.id='ui-dialog-text'`，`aria-describedby="ui-dialog-text"`。

#### L20 · 低 · 内容宽度上限三套，无令牌
- 位置：`gallery_html.py:36 .shell{width:min(2400px,…)}`；`admin.css:22 main{max-width:1280px}`、`:438 .page-main{max-width:1280px}`；`index_html.py:34 .ui-portal{max-width:1120px}`
- 问题：三处数值本身合理（图库宽、控制台中、门户窄），但没有命名与注释，后人不知能否改。
- 建议：tokens.css `--w-wide:2400px;--w-content:1280px;--w-portal:1120px` + 注释用途，三处改引变量。

## 4. 待证项（未在浏览器验证、建议实测）

| 项 | 为什么待证 | 建议查法 |
|---|---|---|
| H4 / M3 遮蔽 | 由 `position:sticky` + z-index 推导，未实测渲染 | 1280×800 与 390×844 打开 `/admin/categories` 滚动 600px，截图看工具条是否可见 |
| M5 触控目标尺寸 | 规则推导；`.ui-btn.small` 与 coarse 规则的特异性结论确定，但未量实际渲染盒 | DevTools「Rendering → paint flashing」或在 coarse 模拟下量 `getBoundingClientRect()` |
| M7 重叠 | 几何推导（toast 宽度取 90vw 上限） | 390px 视口选择模式触发一次 toast，截图 |
| H2/H3 对比度 | 按令牌 hex 计算；渐变按钮上文字实际落在渐变哪一段取决于文字宽度（按钮越宽越靠青色端） | axe-core / Lighthouse 跑浅色主题；或用 DevTools 取按钮文字处像素复算 |
| M16 重排成本 | 代码路径推导（每图 3 次全量遍历），未做 Performance 录制 | Performance 面板录制「加载更多」×3，看 Layout/Recalc Style 次数与长任务 |
| M17 回收站数量 | `limit=None` 确定；实际条目数取决于使用习惯 | 查生产 `data/trash` 条目数与 `/admin/trash/list` 响应体积 |

## 5. 建议的下一步（按投入产出排序）

1. **一天内可完成、零风险**：H1（4 行 HTML）、H2（删 1 行令牌覆盖）、H3（改 5 个 light 令牌 + 新增 `--accent-text`）、L1、L2、L4、L10、M4（1 条 CSS）、M19 死块删除。每项补一条测试（H1 结构断言、H2/H3 对比度护栏）。
2. **壳层高度变量化**：tokens.css 加 `--shell-topbar-h/--shell-subtabs-h/--safe-b/--z-*`，一次性修 H4、H5、M3、M6、M7、M24、M32（都是同一根因：11-21 新壳层后旧的 72px/8px 偏移没同步）。
3. **焦点陷阱与弹层统一**：ui-dialog.js 加 `uiTrapFocus`，接入频道选择器/灯箱/标签弹窗/junk 灯箱；同时修正 §9.1 文档。
4. **静态资源版本与缓存**：`static_rev.py` + Cache-Control + 同步 `test_ui_dialog_and_selection.py:126`（M2）。
5. **组件层落地**：按 M1 的 B 方案逐页迁移，先 admin.css 表单（顺带 M18/M21/M22），再卡片类；每页一条护栏。
6. **模板引擎**：先外移内联脚本（M11/M33 第①步），再迁 admin.py 到 Jinja2（M34 自动解决），gallery/index/login 最后（需先改测试读常量的方式）。
7. **字号/断点两套 lint**：`test_ui_font_tokens.py`、`test_ui_breakpoints.py`，先对新文件生效，admin.css 设过渡期白名单。

## 附录 A · 对比度实算表（WCAG 2.x 相对亮度公式；正文阈值 4.5:1）

| 组合 | 前景 | 背景 | 比值 | 判定 |
|---|---|---|---|---|
| dark `--text-main` | #f1f2f8 | #0e1024 | 16.81 | 过 |
| dark `--text-sub` | #9aa0c3 | #0e1024 | 7.32 | 过 |
| dark `--text-weak` | #646a94 | #0e1024 | **3.60** | 不过 |
| dark `--text-weak` on 浮起面(8% 白) | #646a94 | ≈#22244a | **2.97** | 不过 |
| dark `--accent` | #818cf8 | #0e1024 | 6.30 | 过 |
| dark `--success/--warning/--danger/--info` | #34d399/#fbbf24/#fb7185/#38bdf8 | #0e1024 | 9.77/11.25/6.98/8.77 | 过 |
| dark 主按钮文字 | #0e1024 | #818cf8 / #c084fc / #22d3ee | 6.30 / 7.11 / 10.39 | 过 |
| light `--text-main` | #1c1e3a | #eef0fa | 14.26 | 过 |
| light `--text-sub` | #5d6284 | #eef0fa | 5.21 | 过 |
| light `--text-weak` | #8b90b4 | #eef0fa | **2.74** | 不过 |
| light `--accent` | #6366f1 | #eef0fa | **3.93** | 不过 |
| light `--success` | #059669 | #eef0fa / #e6faf2 | **3.32** / **3.47** | 不过 |
| light `--warning` | #b45309 | #eef0fa / #fef3d9 | **4.42** / 4.55 | 不过（soft 底勉强过） |
| light `--danger` | #e11d48 | #eef0fa / #ffe9ee | **4.13** / **4.06** | 不过 |
| light `--info` | #0284c7 | #eef0fa / #e0f2fe | **3.60** / **3.57** | 不过 |
| light 主按钮文字（当前） | #ffffff | #818cf8 / #c084fc / #22d3ee | **2.98** / 6.98 / **1.81** | 不过 |
| light 主按钮文字（方案①） | #0e1024 | 同渐变 | 6.30 / 7.11 / 10.39 | 过 |
| light 主按钮文字（方案②） | #ffffff | #4338ca / #7e22ce / #0e7490 | 7.90 / 6.98 / 5.36 | 过 |
| 候选 dark `--text-weak` | #868cb8 | #0e1024 / 浮起面 | 5.77 / 4.75 | 过 |
| 候选 light `--text-weak` | #5d6284 | #eef0fa | 5.21 | 过（与 sub 同值） |
| 候选 light `--accent-text` | #4f46e5 | #eef0fa | 5.53 | 过 |
| 候选 light 语义色 | #047857 / #be123c / #92400e / #0369a1 | #eef0fa | 4.83 / 5.53 / 6.24 / 5.22 | 过 |

## 附录 B · 量化审计原始数据

- 类名使用率扫描范围：9 个模板源 + admin.js/similar.js/ui-dialog.js/admin-theme.js；正则 `(?<![\w-])className(?![\w-])`。
- 死 CSS：ui.css 27 类（见 M1）；admin.css 3 类（`hero-actions, hero-inner, maintain-note`）+ `#maintenance` 6 条 + `.stale` 1 条；gallery `.grid-sentinel/.home-link`；similar `figcaption b/.sim-score .tag`。
- `!important`：admin.css 27、tokens.css 12（`.sr-only` 9 + reduced-motion 3）、ui.css 1、login_html.py 1、其余 0。
- 硬编码色：admin.css hex 4（`#34415a #e7edf9 #eef0ff #fff`）+ rgba 23；gallery/index 各 1（`theme-color` meta 的 `#0e1024`）；其余页 0。
- 内联 `style="…"`：admin.py 28 行、gallery 3、login 3、index 1、similar 1、trash 1；JS `.style.x=`：gallery 15、admin.js 2、index 1。
- inline `onclick=`：admin.py 13、login 7、gallery 6（契约）、admin.js 2。
- 媒体断点：admin.css 11 档、ui.css 1、gallery 3、index 2、similar 2、trash 1。
- 焦点陷阱线索：6 个脚本 `key === 'Tab'` 0 处、`inert` 0 处。
- safe-area：similar.html 1 处，其余文件 0 处。
- 版本常量：`ADMIN_CSS_VERSION=20261121c`、`ADMIN_JS_VERSION=20261106a`、`ADMIN_THEME_JS_VERSION=20261106a`、`TOKENS_CSS_VERSION=20261121a`；`ui.css?v=20261121a` 硬编码 7 处；`admin.css?v=20261121b` 硬编码 2 处；`ui-dialog.js` 无版本 5 处；文件最后修改：admin.js/ui.css/ui-dialog.js/similar.html/trash.html 2026-11-22，admin-theme.js 2026-11-08。
- 测试：47 项通过（§0）。

---

## 附：实施期复核更正与新发现（2026-11-25 · 批次 3 补余项）

- **L1 的「建议」是错的，已按相反方向实施。** 报告建议把 `pattern` 改成 `[A-Za-z0-9_-]{4,64}`（去掉转义）。浏览器实测：HTML `pattern` 由 Chrome 按 **`v`（unicodeSets）标志**编译，字符类内的裸 `-` 是**语法错误**——Chrome 直接放弃该字段的格式校验，密钥哪怕填 `ab!` 也能提交（探测时表现为「Inspected target navigated or closed」：页面真的提交了）。原写法 `[A-Za-z0-9_\-]` 在 `v` 下合法且只放行短横线。**实际改法是保留转义并钉死渲染结果只允许一个反斜杠**，护栏见 `tests/test_ui_markup_details.py::ApiKeyPatternTests`（禁两种错写法）。报告里「多一层转义」的判定来自按 `u`/`a` 标志的心算，未过浏览器。
- **新发现 F-1 · 控制台登录错误横幅从未显示（原报告 63 条之外）**：`admin_web.py` 页内脚本用 `__ERROR__` 哨兵判断是否加 `show`，而该占位符本身在渲染时已被替换成真实消息，条件恒假 → 告警条一直是 `display:none`，凭证输错后页面「静默失败」。修法：`_login_page(message)` 由服务端写 `show` 与两个字段的 `aria-invalid`/`aria-describedby`，删掉页内比对脚本。护栏 `tests/test_ui_field_errors.py::LoginPageFieldTests`。
- **新发现 F-2 · 字段级错误的红边/红字被 admin.css 吃掉**：`admin.css` 在 `ui.css` 之后加载，`.api-key-row input`、`.field>small` 与原 `.ui-field-error` 同为 0-1-1 特异性 → 服务端写了 `aria-invalid` 也看不见。修法：两条规则各多带一个选择器（`.ui-help.ui-field-error`、`input[aria-invalid="true"]:not([type="checkbox"])`），并把「checkbox 不得描红边」钉进护栏。
- **测量口径提醒**：`transition: border-color .15s ease` 之下，同步取 `getComputedStyle` 拿到的是过渡前的值——浏览器复核字段级错误必须等 ~250ms 再测，否则会误判「红边没生效」。

## 附：实施期复核更正与新发现（2026-11-26 · 批次 4 组件与模板收敛）

- **M21 的「27 处」是历史累计，实施基线只有 16 处。** `git show HEAD:app/static/admin.css | grep -c "!important"` = **16**（批次 2/3 已顺带删掉 11 处）。结论不变（声明级已归零），但复算时不要拿 27 对表。
- **M18 的建议（迁移到 `.ui-input/.ui-field`）未采纳，改走作用域。** 报告建议删元素级规则、改用 ui.css 的类。实施复核：控制台有 24 个 `<form>`、81 个控件、45 个 `<label>`，逐个挂类既要改一遍，又把「新增控件天然继承」换成「忘记挂类即失焦」；且 `.ui-input` 的 `padding:0 var(--space-4)` + `--fs-14` 与控制台基线 `padding:10px 11px` + 继承 13px **不等值**，属设计变更。实际改法是容器锚点 `:where(form,.ui-form) input:not([type=checkbox])`，裸元素选择器计数 0。理由与「组件词汇表有意保留」记在 [INVENTORY.md](../../INVENTORY.md) §3。
- **M1 的「27 个零使用」里有 13 个不是死代码。** 收敛后仍有 13 个 `ui-*` 类零引用，其中 `.ui-input/.ui-select/.ui-textarea/.ui-field/.ui-label/.ui-check/.ui-fieldset/.ui-switch/.ui-card-title/.ui-card-sub/.ui-table/.ui-table-wrap/.ui-hover-lift` 是**留给非表单容器与后续页面改版的词汇表**，删掉等于把设计系统退回「每页自绘」。真正的死块只有 `.ui-modal*`/`.ui-brand-sub`（已删）。复算口径与匹配正则写在 INVENTORY.md §1。
- **M34 的「全部 `_html.escape(str(x), quote=True)`」不够，且漏了两处。** ①`onclick="return uiConfirmClick(event,'…',{danger:true})"` 里的文案是 **JS 字符串字面量**：浏览器先解码 HTML 实体再交给 JS 解析，标签名里的 `'` 会截断字符串、`}` 会破坏 f-string——单层 escape 无效。实施加 `_js_attr()`（`html.escape(json.dumps(text, ensure_ascii=False), quote=True)` 两层），并把它钉成「`uiConfirmClick` 的文案槽位只允许 `_js_attr`/数字」。②位置清单漏了 `pub_key` 的**四条 `data-copy` 属性**（不止 `value="{pub_key}"`）与 junk 页 `src="{thumb}"`——后者喂载荷后解析器真的凭空多出 `<img src=x onerror=alert(1)>`。③反向新发现 F-3：**escape 会过量**。`model_path` 在赋值处 escape 一次、插值处又一次，路径里的 `&` 显示成字面 `&amp;`；原 `test_ai_classify_page` 测不出，因为它断言「某个 `value` 携带载荷」而标签名输入框先满足了。→ 转义类问题必须**逐插值点**断言，且载荷要含 `&` 才能测出双转义。护栏 `tests/test_ui_admin_escape.py`（16 项，含双转义反证与棘轮自证）。
- **L14 的建议方向成立，但「不用改排除表」这条前提在候选镜像里不成立（2026-11-26 发布前复核推翻本条修订）。** 本条原文写的是 Starlette 1.6 的行为：`exclude_content_types=DEFAULT_EXCLUDED_CONTENT_TYPES` 已覆盖 image/webp·jpeg·png·avif·gif、video/*、audio/*、font/woff2、text/event-stream。而 `requirements.txt` pin `fastapi==0.115.12`，其 `Requires-Dist: starlette<0.47.0,>=0.40.0` → 镜像实装 0.46.1；该版 `middleware/gzip.py` 里 `DEFAULT_EXCLUDED_CONTENT_TYPES = ("text/event-stream",)`，`__init__(self, app, minimum_size=500, compresslevel=9)` 没有排除表参数，判定是 `content-type.startswith(tuple)`。直接挂中间件会让 1 核 NAS 去 gzip 已压缩的图片流。批次 4 曾按 1.6 的结论挂上中间件，复核后**撤回**（IMPROVEMENT_PLAN §16），重做需要先升 pin 或自写 content-type 白名单，并且必须在镜像内测 `image/jpeg` 无 `content-encoding`。另 `minimum_size` 默认 500 这点仍成立。
- **L18 的「要么删除、要么补离线壳」是假两难。** 真实结论是三态：保留 SW 注册 + 不补离线壳 + 把脚本从 `webapi.py` 的 base64 内嵌挪到 `app/static/sw.js`。离线壳在这里没有正收益——图片与 API 全在登录后且路径带一次性签名，缓存外壳只会造成「壳是旧的、图拿不到」。附带约束：SW 的注册 URL 固定、不能用内容 hash 做版本，所以它的 `Cache-Control` 必须与其它静态资产的 `immutable` **相反**（`no-cache`），否则改了不生效。
- **L17 的「不影响测试」判断不成立。** 报告称「测试只用 `split('.gallery-frame{')` 等针对 gallery 的方式」——实施复核时本仓已有 5 个护栏直接正则扫描 `admin.css` 源（`test_ui_no_important` / `test_ui_dead_css` / `test_ui_control_scoping` / `test_ui_admin_css_tokens` / `test_ui_breakpoints`），它们匹配的是**声明与注释的字面形态**（如「剥掉注释后不得出现 `!important`」「裸 `label{` 计数为 0」），一次 Prettier 重排会同时改它们的匹配面。且仓库没有 CSS 格式化器与 CI 门禁，格式化完下一轮就会再烂回去。→ 当时计划 L17 与 stylelint 一起随批次 7 落地；批次 7 未引入 stylelint，L17 保持未做（本批次唯一未按期完成的条目）。
- **量化更正：admin.css 治理后是变长的。** 539 行 → 615 行。M19 删掉的死块被 M18 的作用域前缀、M20 的 `nth-child` 列宽、M23 的 `color-mix` 展开与「为什么这样写」的注释盖过。这条主线的收益是**可预测性**（改一处不再被远处 `!important` 无声覆盖），不是减体积——报告若被当成「治理 = 文件变小」来验收会误判。
- **测量口径提醒（批次 4 新增）**：静态预览夹具必须用渲染器真正读的键。junk 页读 `rel`，夹具写成 `path` 时 `alt`/`<code>` 双双为空，看起来像 M34 的回归，实际是夹具字段名不对。转义本身应以进程内断言为准（`render_junk_page(..., pending_items=[{"rel": 'a"b/2026<图>.jpg', ...}])` → `alt="a&quot;b/2026&lt;图&gt;.jpg"`），浏览器只用来验「良性数据下渲染不变」。
- **弹窗「关闭」不能以 DOM 判定**：`ui-dialog.js` 与灯箱用 `hidden` 属性而非移除节点，所以 `document.querySelector('.ui-dialog-card') !== null` 永远为真。取消后的正确信号是遮罩的 `hidden`（实测 `maskHiddenAfterCancel: true`），而 `closedAfterCancel: false` 是预期值。
