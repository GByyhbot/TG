# UI 重构盘点（第 0 步）

- 基线：本地 HEAD `5e211af`（提示词基线 `f7a2c45` 之上多一笔非 UI 的 CPU 配额提交，五页与 static 资产无差异），测试基线 230 全过。
- 结论先行：五界面定位与提示词有一处偏差（§3 相似审核实际不在 similar_review.py）；现行主题事实与提示词前提有一处冲突（§6-D1，需确认）。

## 1. 每页盘点

### 1.1 门户 `app/index_html.py`（259 行）
- 结构：单常量 `INDEX_HTML`（普通字符串，无 f-string）。`<style>` 约 119 行（L19-137），内联 `<script>` 主题引导（L9-17）+ 主脚本（L202-257）。
- 功能清单：跳转链接 `.skip-link`；侧栏壳（`aside.sidebar` → `side-brand`/`side-nav` 9 链接/`side-foot` 主题钮 `#themeToggle`）；Hero 标题；概览统计条 `#overview`（4 项：`ov-total/ov-today/ov-ch/ov-tg`，各 `-v` 数值位）+ 访客视图 `#overview-guest`；3 张入口卡（`/gallery`、`/tg/login`、`/admin`，状态位 `st-gallery/st-tg/st-admin`）；状态行 `#status-web`、`#status-session`。
- 数据接口（全部已有）：`/api/health`、`/api/tg/session/info`、`/api/status`。
- 硬编码颜色：约 12 处 rgba/linear-gradient（卡片图标渐变 `#6e9aff/#3b6ed4`、`#85ddb0/#3a9d6b`、状态点光晕 rgba(61,220,132,.55) 等）。
- 引用资产：仅 `/tokens.css?v=20261109a`（版本号硬编码在页内）。主题切换按钮自写 JS（不加载 admin-theme.js）。

### 1.2 图库 `app/gallery_html.py`（699 行，重点页）
- 结构：单常量 `GALLERY_HTML`。`<style>` 约 225 行（L22-247，含响应式 2 段）；`<script>` 约 348 行（L348-696）。
- 功能清单（交互全集）：PWA（manifest/sw.js/icon）；随机背景（`#pageBackdrop` + 设置弹层 `#backgroundSettings`：`#backgroundCategory/#bgRefresh/#randomBackground/#bgPauseToggle/#bgAutoNote/#bgMessage`，15-30s 自动切换）；认证徽章 `#authBadge`；分类条 `#categoryBar`（`#catScrollL/#categoryTabs/#catScrollR/#filterToggle/#filterBadge/#viewToggle(#viewGridBtn/#viewAlbumBtn)/#tagToggle`）；筛选面板 `#filterPanel`（频道/宽高/比例/日期 8 控件 + `#filterApply/#filterReset`）；活动筛选 chips `#activeFilters`；标签条 `#tagBar`（`#tagScrollL/#tagTabs/#tagScrollR`）；网格 `#imageGrid`（JS 动态建卡：`image-card.loading/faved/img-error`、悬浮层 `m-overlay`、收藏钮 `fav-btn`、标签钮 `tag-btn`、`card-tag`）；相册视图 `#albumGrid`；加载更多 `#gridFooter/#loadMoreBtn/#gridProgress`（IntersectionObserver rootMargin 700px + 点击双通道）；选择模式 `#selBar`（`selToggle/selCount/selActions/selDelete/selFav/selUnfav/selDelTag/selTag/selCancel` + 框选拖拽）；标签弹窗 `tag-modal`（JS 构建）；灯箱 `#lightbox`（`closeLightbox()/navLightbox()/toggleAutoplay()/toggleFullscreen()/toggleLightboxFav()` 导出至 window，键盘 Esc/←/→/F/空格）；Toast `#toastBox`；返回顶部 `#backTop`；瀑布流 grid-row-span 布局（`queueMasonryLayout`）。
- 全局导出（DOM 契约）：`openLightbox/closeLightbox/navLightbox/toggleAutoplay/toggleFullscreen/toggleLightboxFav`；`window.makeCaret` 亦被引用。
- 硬编码颜色：约 30 处（灯箱 rgba(5,6,10,.95)、m-overlay 渐变、`#c3c8f5`/rgba(129,140,248,.4) 标签 chip、fav-btn rgba(8,9,13,.5)、toast 三色等）。
- 引用资产：`/tokens.css?v=20261109a`（硬编码版本号）。主题钮自写 JS。

### 1.3 控制台 `app/admin.py`（2487 行）+ `app/admin_web.py`（1387 行）
- admin.py 结构：`render_shell`（L567-597，统一外壳：tokens.css + admin.css + hero 品牌头 + `render_navigation` 9 链接 + 登出表单 + `#theme-toggle`）；页面渲染函数：`_render_dashboard`（统计卡 12 张 `data-metric`、快捷操作 8 按钮、最近错误/处理记录/频道健康/后台任务 4 面板、`#refresh-status` 15s 轮询）、`render_stats_page`（原生 SVG 柱图/趋势图）、`_render_categories_section`+`_build_category_rows`（双列卡片 + 分类独立规则 details + 频道选择弹窗）、`render_api_page`（密钥 + 复制示例）、`render_export_page`（CSV/JSON 卡 + 分类表）、`render_tag_rules_page`（13 字段规则行）、`render_ai_classify_page`（三页签概览/标签/验证 + 校准曲线 SVG + 键盘 1/2/S + AJAX 片段刷新）、`render_junk_page`（相似图检测 + 磁盘清理 + OCR 全库扫描 + 疑似垃圾图网格 + 删除日志 + 4s 轮询 + `junk-lightbox`）、`render_ai_validation_section`（可独立返回 fragment）。版本号常量：`ADMIN_CSS_VERSION="20261121a"`、`ADMIN_JS_VERSION`、`ADMIN_THEME_JS_VERSION`、`TOKENS_CSS_VERSION="20261109a"`（L553-556）。
- admin_web.py 结构：控制台登录页 `LOGIN_HTML` 常量（L89-153，用户名/密码表单 + `#theme-toggle` + `#error`）+ 全部 FastAPI 路由（登录/登出/CSRF/API/页面端点）。
- 内联 style：admin.py 模板内散落 style 属性约 15 处（export 表格 `style="table-layout:fixed"`、AI 表格 `style="width:18%"`、按钮 `style="margin-top:8px"`、`flex` 布局属性等）；admin.css 已有 `.ai-f-*` 类承接部分。
- 硬编码颜色：admin.css 约 40 处（body 氛围光、卡片语义配色 data-metric、junk-lightbox、picker-overlay、switch 轨道 `#b8c0cf`、校准曲线 SVG `#9EACEA/#52C41A/#8BC8EA/#F4B393` 等）。
- 引用资产：tokens.css + admin.css + admin.js（概览/分类页）+ admin-theme.js（全部管理页）；similar 页另引 similar.js。

### 1.4 登录
- TG 账号登录 `app/login_html.py`（109 行，常量 `LOGIN_HTML`）：壁纸背景 `/api/wallpaper`（后端已有接口，图片资源非外部）；扫码/手机号双 Tab（inline `onclick` 全局函数 `switchTab/getQR/cancelQR/sendCode/verifyCode/cancelPhone` 必须保留函数名）；字段 `#phoneInput/#codeInput/#passwordInput`；提示 `#globalMsg/#qrStatus/#phoneHint/#statusHint`；`#themeToggle` 自写 JS。`<style>` 约 55 行，硬编码颜色约 8 处。
- 控制台登录 `app/admin_web.py` L89-153：卡片式表单 + `#theme-toggle`；`<style>` 约 53 行，硬编码颜色约 4 处。**注意**：`__ERROR__` 占位符被后端 `LOGIN_HTML.replace("__ERROR__", safe)` 使用（admin_web.py L207），不可改名。

### 1.5 相似审核 —— 位置纠正
- 提示词所述「similar_review.py 内的审核界面」**不存在**：`app/similar_review.py`（164 行）是纯后端（candidates/trash/decide/maintain），无任何模板。
- 实际 UI：`app/static/similar.html`（120 行）+ `app/static/similar.js`（24 行），由 `/admin/similar` 提供（admin_web 路由返回静态文件），资源走 `/admin/similar.js`。
- 功能：候选对比（`figure.pair` 左右双图 + pHash/dHash 得分 + `choices` 动作：移入回收站/保留两张 + 勾选批量 `#bulk`）、回收站（恢复按钮）、键盘快捷键 **已存在**：`1=recycle 2=keep s=批量回收`（similar.js L13-19）；`#message` 状态条；登出表单 CSRF 补丁。DOM：`article.sim-item[data-id]` 由 JS 构建，`data-id` 被删除逻辑依赖。
- 硬编码颜色：similar.html 约 3 处；JS 生成的内联样式 1 处（无封面占位）。

## 2. 全站 DOM 契约清单（测试断言 / JS 跨页依赖）

| 契约 | 出处 | 约束 |
| --- | --- | --- |
| `gallerySearch/gallerySearchButton/gallerySearchClear` 各出现恰 1 次 | tests/test_gallery_html.py L9 | id 不可改名/重复 |
| `function applySearch()`、`gallerySearch.addEventListener('input'`、`gallerySearch.value='';applySearch()` | test_gallery_html L12-14 | JS 文本保留 |
| `id="catScrollL" type="button"`、`aria-label="向左滚动分类" hidden`、`id="categoryTabs" hidden` | test_gallery_html L17-19 | 属性顺序/hidden 保留 |
| `tabs.hidden=false;catScrollL.hidden=false;catScrollR.hidden=false` | test_gallery_html L20 | JS 语句保留 |
| `.gallery-frame{` 规则存在且 **不含 max-height/overflow-y**；`.image-card{`、`object-fit:cover` 在 GALLERY_HTML | test_gallery_html L23-27 | **这三条 CSS 规则必须留在 gallery_html.py 页内**，不可迁往 ui.css |
| `id="theme-toggle"` 出现在 render_page 页面 | tests/test_admin.py L150 | 控制台主题钮 id 保留 |
| `href="/admin/stats" aria-current="page"` | test_admin L32 | render_navigation 的 active 写法保留 |
| `id="refresh-status"`、`data-metric="memory"`、`id="category-search"`、`有未保存修改`、`恢复配置备份`、`value="1080"`、`7 张`、`1 个来源` | test_admin L143-149 | 面板结构与文案保留 |
| `<script src="/admin.js?v=…">` 正则 | test_admin L150 | admin.js 版本参数机制保留 |
| admin.js 含 `fetch('/api/status'`、`credentials:'same-origin'`、`response.status === 401` | test_admin L153-155 | admin.js 轮询逻辑三段文本保留 |
| `render_ai_queue` 输出「已暂停/待处理 N/原图缺失 N」且错误转义 | test_admin L19-26 | 文案与转义行为保留 |
| `__ERROR__` / `__ERROR_CLASS__` / `__CRED_ATTRS__` 占位符 | admin_web.py `_login_page()` | 控制台登录页错误位保留；`show` 与凭证字段的 `aria-invalid`/`aria-describedby` **由服务端写死**（页内哨兵比对已删——哨兵自身被替换，条件恒假导致横幅一直 `display:none`） |
| `pattern="[A-Za-z0-9_\\-]{4,64}"`（渲染后恰好一个反斜杠） | admin.py `_render_api_panel` + tests/test_ui_markup_details.py | 短横线必须转义：Chrome 按 `v` 标志编译 `pattern`，未转义的 `-` 使整条规则失效、格式校验被静默放弃 |
| `.ui-help.ui-field-error` / `input[aria-invalid="true"]:not([type="checkbox"])` | ui.css + tests/test_ui_field_errors.py | 选择器必须各多带一个类/属性：admin.css 后加载，同特异性会吃掉红边与红字；checkbox 不得被描红边 |
| `/admin/trash/list?offset=&limit=`（`limit` 上限 200、`limit=None` 仍全量） | admin_web.py + similar_review.list_items + tests/test_trash_paging.py | 负 LIMIT 在 SQLite 等价「不限」，不可透传；`total/total_bytes` 按全表算，翻页不变；旧的 purge 护栏依赖 `limit=None` 全量契约 |
| `queueMasonryLayout(urgent)` + `layoutMasonry()` 每帧一次 | gallery_html.py + tests/test_gallery_masonry.py + tests/gallery_masonry.cjs | 列间距只从 CSS `columnGap` 取（桌面 `--space-3`／移动 `--space-2`），JS 不得写死 12px；`.ui-skeleton` 首屏占位必须在 `finally` 里 `dropSkeletons()` |
| `closeLightbox()/navLightbox()/toggleAutoplay()/toggleFullscreen()/toggleLightboxFav()/openLightbox` 导出 | gallery_html L686 + inline onclick L253-262 | 函数名与挂载方式保留 |
| `switchTab/getQR/cancelQR/sendCode/verifyCode/cancelPhone` 被 inline onclick 引用 | login_html L74-88 | 函数名保留 |
| `article.sim-item[data-id]`、`#candidates/#trash/#reload/#bulk/#message` | similar.js 删除/加载逻辑 | 结构与 id 保留 |
| `/api/status` 轮询 15s（admin.js L257 refreshInterval）、任务进度 4s（admin.py junk 页 L1846） | 提示词红线 1 | 节奏不可改 |
| `C11 缓存头`：缩略图 `private, max-age=3600`、非 200 `no-store` | tests/test_gallery_http.py | 后端零变化天然满足 |

### 2.1 UI 护栏文件（批次 2-4 新增，单跑实测项数）

| 文件 | 覆盖条目 | 实测 |
| --- | --- | --- |
| tests/test_ui_breakpoints.py / test_ui_zindex.py / test_ui_font_tokens.py | M9/M24/M8 | 批次 2 |
| tests/test_ui_theme.py / test_ui_brand.py | M10/M31 | 批次 2 |
| tests/test_ui_copy_consistency.py | M29/M30/M4 | 批次 3 |
| tests/test_ui_lightbox_and_login.py | M26/M25 | 批次 3 |
| tests/test_ui_nav_current.py / test_ui_focus_trap.py | M28/H7/M27 | 批次 3 |
| tests/test_ui_innerhtml_guard.py | M13 | 批次 3 |
| tests/test_ui_http_wiring.py | M14/M15/L11 | 批次 3 |
| tests/test_ui_markup_details.py | L1/L2/L9/L10/L12 | 10 项 |
| tests/test_ui_skeleton.py | M35 | 17 项 |
| tests/test_junk_log_limit.py | L7 | 9 项 |
| tests/test_ui_field_errors.py | M36 | 17 项 |
| tests/test_gallery_masonry.py + tests/gallery_masonry.cjs | M16 | 11 项 + Node 调度计数 |
| tests/test_trash_paging.py | M17 | 12 项 |
| tests/test_ui_no_important.py | M21 | 12 项 |
| tests/test_ui_control_scoping.py | M18 | 16 项 |
| tests/test_ui_no_duplicate_globals.py | M22 | 5 项 |
| tests/test_ui_dead_css.py | M19 | 8 项 |
| tests/test_ui_admin_css_tokens.py | M23 | 8 项 |
| tests/test_ui_component_adoption.py | M1 | 16 项 |
| tests/test_ui_inline_style.py | M20 | 12 项 |
| tests/test_ui_admin_js_scope.py | M11/M12/M33① | 13 项 |
| tests/test_ui_admin_escape.py | M34 | 16 项 |
| tests/test_web_service_worker.py | L18 + sw.js 外移 | 9 项 |
| tests/test_release_readiness.py | L14 撤回 + 镜像依赖边界 | 6 项 |

批次 4 的直接护栏到 2026-11-26 发布前复核后为 **11 个模块 121 项全绿**（`tests/test_web_gzip.py` 的 9 项随 L14 撤回删除，换进 `test_release_readiness` 的 6 项，理由见 IMPROVEMENT_PLAN §16）；另有 `tests/test_admin_page_routes.py` 追加两条页级冒烟
（逐页无内联脚本体、页脚本按 `?v=[0-9a-f]{8}` 引用且路由可取到 `immutable` 的 JS）。

### 2.2 快照后失效的行（实施期复核，保留原文不改写历史）

本文件是批次 0 的盘点快照（基线 HEAD `5e211af`、测试 230 项）。以下数字/描述到 2026-11-26 已不成立，读 §1/§3/§4 时按此更正，详细记录见 IMPROVEMENT_PLAN.md §11-§16 与根目录 [INVENTORY.md](../../INVENTORY.md)：

- **§1.3「admin.py 模板内散落 style 属性约 15 处」→ 3 处**，且三处都是数据投递（`--pct`/`--barh`）；全仓模板合计也是这 3 处，`style="display:none"` 已清零。
- **§1.3「admin.css 硬编码颜色约 40 处」→ 0 处**（hex 与 rgba 字面色全部映射令牌或 `color-mix`，`var(--x,#fallback)` 的回退值删除）。
- **§3「五种实现、两套 id」→ 一份 `ui-theme.js`**（两套按钮 id 由它兼容，页面不再自行 `dataset.theme=`/`matchMedia`/绑按钮，护栏 `test_ui_theme_single.py`）；`admin-theme.js` 已删，AI 子页签逻辑独立成 `admin-tabs.js`。
- **§3「均为 `?v=20261109a` 硬编码」→ 内容 hash**（`static_rev._ASSETS` 单一名单，路由与版本化同表生成）；唯一例外是 `/sw.js`，注册 URL 固定所以用 `no-cache`。
- **§3 tokens 清单「现行 151 行」→ 已扩**：`--fs-*` 字号标尺、`--z-*` 层级表、`--space-*` 间距、`--dur-*`/`--ease-*` 动效、`--info` 语义色、`--shadow-1/2/3` 三级阴影、`--w-wide/content/portal`、`--safe-b/r`、`--accent-text` 均已落地——「缺失（暗金 2.0 需补）」一节的五项到批次 4 全部补齐。
- **§3 品牌前提已变**：`--bg-base:#0e1024` + 靛→紫→青 `--grad`，manifest `theme_color` 与 PWA 图标同步改版（M31），「暗金」措辞仅存于本快照。
- **§4 组件不一致的三例**（卡片/toast/弹层）已收敛到 `.ui-card`/`.ui-toast`/`.ui-dialog-*`；断点 11 档 → 640/760/1100 三档；裸 `z-index` 数字与字号字面量已令牌化。
- **§2.1 的 L14 传输压缩（`GZipMiddleware`）到发布前复核已撤回**：镜像 starlette 0.46.x 的排除表只有 `text/event-stream`，本机 starlette 1.6 的长排除表不能当依据；批次 7 已重做为自写 content-type 白名单中间件，当前仍不挂 Starlette `GZipMiddleware`，但 `web_app` 会压缩文本等白名单类型、图片不压缩（IMPROVEMENT_PLAN §16、§27）。
- **§5 D3 推理设备状态卡数据源已过时**：当前 `/api/status` 另暴露 `inference_models`，按模型展示实时后端与冷却剩余时间；CLIP 可走 GPU 或 CPU，GPU 故障按模型隔离冷却 600 秒，`320n.onnx` 固定走 onnxruntime CPU，OCR 固定为 CPU 子进程。不能再把 CLIP 与 NudeNet 规定为“同 backend 或未知”（IMPROVEMENT_PLAN §27、§31）。

## 3. 现有主题机制

- 引导：五页均有同款内联引导脚本（`localStorage['tg-theme']` → `documentElement.dataset.theme`，缺省跟随 `prefers-color-scheme`，dark 默认）。
- 切换：admin 系页面 `#theme-toggle` + `.theme-icon/.theme-label` 由 `admin-theme.js` 接管（还负责 `.ai-tabs` 三页签切换）；门户/图库/TG 登录页各自内联自写切换（id 为 `#themeToggle`），控制台登录页内联自写（`#theme-toggle`）——**五种实现、两套 id**。
- 已接入 tokens.css：五页全部（均为 `?v=20261109a` 硬编码，admin.py 走常量）。
- admin.css 依赖 tokens 的双名体系（admin 系 `--primary/--surface/--soft/--hero/--card-color/--border-color/--text-secondary/--btn-primary-bg/--btn-primary-text/--fill-track/--img-bg/--shadow/--shadow-soft/--ctrl-radius` 与前台系 `--accent/--panel/--bg/--radius` 同值双名）。
- tokens.css 变量清单（现行 151 行）：背景 `--bg/--bg2/--surface/--soft/--panel/--hero`；线 `--line/--fill-track/--img-bg`；文字 `--text/--muted/--faint/--text-secondary`；强调 `--grad/--primary/--primary-dark/--primary-soft/--accent/--accent-strong/--btn-primary-bg/--btn-primary-text`；语义 `--danger(-soft)/--success(-soft)/--warning(-soft)`；阴影 `--shadow-card/--shadow-float/--shadow/--shadow-soft`；圆角 `--radius-card/--radius-ctrl/--radius-pill/--radius/--ctrl-radius`；图表 `--chart-1..6`；浅色主题同名覆盖于 `[data-theme="light"]`；共享原语 `:focus-visible/::selection/滚动条/.sr-only/.grad-text`。
- 缺失（暗金 2.0 需补）：动效时长/缓动令牌、间距标尺令牌、字号标尺令牌、info 语义色、三级阴影细分命名。

## 4. 现有问题清单

- 内联样式散落：门户卡图标渐变与状态点光晕（约 12 处 rgba）、图库灯箱/悬浮层/Toast 全套硬编码（约 30 处）、TG 登录页背景渐变（8 处）、admin.py 模板 style 属性（约 15 处，如 export 表格列宽、AI 表格列宽）、similar.html 顶部 h2 style、JS 生成内联样式（图库相册无封面占位、AI hourly 柱高）。
- 组件写法不一致（各 3 例）：
  - 按钮：①主题切换五页五写法（`#themeToggle` 门户/图库/TG登录 + `#theme-toggle` admin 系，尺寸 34/36/40px 不等）；②主按钮三体系（图库 `.filter-actions .primary` / admin `.btn.primary` / TG 登录 `.btn-primary`）；③相似页用 `:nth-of-type(1/2)` 区分主次按钮，语义类名缺失。
  - 表格：①admin 通用 `th,td` 无斑马纹无吸顶；②AI 标签表用内联 style 定列宽（`style="width:18%"`）；③导出页表格内联 `table-layout:fixed` + 列宽；④删除日志表 `.output-table` 自带滚动容器。四种写法互不复用。
  - 表单：①admin `.field>span+small`（标签+帮助位）与图库 `.field label`、TG 登录裸 `label` 三种结构；②输入框高度 42/44/38px 混用；③开关只有 admin `.switch-field` 一处实现，其余页用裸 checkbox。
- 响应式断点混乱：admin.css 719/860/900/720/600/560 六种，图库 640/760/420，门户 720/860/560/420 —— 与提示词要求的 1100/760/520 不一致，需统一。
- 触控高度：admin.css 已统一 40px，图库分类/标签 chip 30-32px 低于要求（需 ≥40px 按 §3.5）。
- 静态版本号双轨：admin.py 常量 vs 页内硬编码 `?v=20261109a`，tokens.css 改版必须同步递增 4 处硬编码。

## 5. 设计与实现约束确认（重构前须对齐的事实）

- **D1 主题事实**：提示词称现行主题「精致暗金」，实际 `tokens.css` 是「靛夜」（靛蓝→紫→青渐变玻璃，深靛底 `#0e1024`）；「暗金」仅剩残留（admin.css body 光晕 rgba(212,160,23)、登录浅色背景、webapi.py:177 过时 docstring）。按「暗金 2.0 = 保留现行暗金品牌识别」执行会把全站由靛蓝改为金色系；按「保留现行品牌」执行则维持靛蓝、仅做现代化收敛。**两者视觉结果差异巨大，需机主拍板**（本盘点按提示词字面 = 暗金 2.0 金色系为默认预案）。
- **D2 外壳导航映射**：提示词统一外壳主导航为「工具箱/图库/控制台/相似审核」四项，但门户现有 9 入口、控制台现有 8 子页导航均为在用功能入口（红线 2 功能 1:1）。预案：顶栏主导航 = 提示词四项；门户的收藏/未标注/统计/登录/导出等入口保留在门户内容区入口卡与次级链接；控制台 8 个子页入口保留为控制台页内的次级页签行；similar 页保留其现有导航。**需机主确认**。
- **D3 推理设备状态卡数据源**：`/api/status` 已有 `inference_backend`（ov-gpu/ort-cpu/None）与 `ai_classify` 队列的 `backend` 字段；**NudeNet 与 OCR 无独立设备字段**（OCR 固定 CPU 子进程是设计事实）→ 卡片按「CLIP/NudeNet：同 backend 或未知；OCR：CPU（设计固定）」如实展示，不新造字段。
- **D4 门户实时统计 chips**：门户已有 `/api/status` 拉取的 4 项统计（登录态）+ `/api/health`（访客），第 2 步 Hero chips 直接复用，无需跳过。
- **D5 webapi.py 唯一改动**：新增 `@web_app.get('/ui.css')` 路由，写法逐字复刻 `_serve_admin_css`（webapi.py L185-192）；`webapi.py:177` 过时的「精致暗金」docstring 依红线 1 不改（回执注明残留）。
- **D6 CSS 体量**：admin.css 现有 54.9KB；ui.css 预算 ≤ +40KB，第 7 步从 admin.css/各页 `<style>` 删除被 ui.css 取代的规则（净增量目标 ≤ 20KB）。`test_gallery_html` 钉死的三条图库 CSS 规则（`.gallery-frame{`、`.image-card{`、`object-fit:cover`）保留在页内。
- **D7 f-string 转义**：admin.py 模板为 f-string，其中内联 `<script>` 的 JS 花括号全部 `{{ }}` 转义——重构 admin 模板时必须保持转义风格；四个纯字符串页面（index/gallery/login/similar.html）无此问题。

## 6. 分步执行计划（对应提示词第 1-7 步，每步一提交）

1. 设计系统：重写 tokens.css（暗金 2.0 令牌 + 缺失标尺）→ 新增 ui.css（外壳/按钮/卡片/chip/表单/表格/弹窗/Toast/空态/骨架/分页/进度条）→ webapi.py 新增 `/ui.css` 路由 → 五页 `<link>` 接入（版本号递增）。测试全绿。
2. 门户；3. 图库；4. 控制台；5. 登录×2；6. 相似审核（similar.html/similar.js + 审核页键盘 ←/→ 扩展，保留 1/2/s）。每步全量测试 ≥230。
7. 收尾：硬编码颜色清零（tokens.css 定义处除外）+ 护栏测试 + 全量测试终值入回执。
