# TG 前端重构调研与设计方案（Vue 3 + Vite + TypeScript）

> 状态：**调研与设计稿，未写任何实现代码，未改动任何现有前端文件。**
> 日期：2026-12-20 · 工作区：`D:\yang\Desktop\TG` · 分支 `main`（工作树干净，HEAD `261d724`）
> 适用范围：把现有「Python 拼 HTML + 原生 JS/CSS」前端做**功能等价重写**；后端 Python 业务逻辑不动。
> 动效部分遵循仓库内 skill：`.zwork/skills/ui-motion-skill-main/skills/ui-motion/`（SKILL.md + references/）。

---

## 0. 结论摘要

| 维度 | 现状（实测） | 结论 |
|---|---|---|
| 页面入口 | 13 条页面路由（门户 / 图库 / TG 登录 / 控制台登录 / 控制台 9 页），其中相似审核、回收站是「静态 HTML + 请求期注入」 | 全部保留原 URL，用 vue-router history 模式接管 |
| 前端代码量 | `app/static/` 23 个文件 7,204 行（admin.css 3,386 行最大）；Python 渲染侧 `views/` 1,645 行 + `admin_web.py` 1,455 行 + `gallery_html.py` 139 + `index_html.py` 89 + `login_html.py` 41 + `ui_nav.py` 108 | 重写规模 ≈ 15 个界面 + 1 套共享外壳，属中大型改造，必须分批 |
| 后端接口 | 三类：① 已是 JSON 可直接复用；② 返回 HTML 片段（AI 验证区）；③ 表单 POST + 303 重定向 | ①②保留/改造，③必须补 JSON 端点（约 14 个，见 §2.6） |
| CSP | `script-src 'self'`（无 unsafe-inline）、`style-src 'self' 'unsafe-inline'` | Vite 外链 chunk 天然合规；**必须禁止内联脚本与运行时模板编译**，并加产物扫描护栏 |
| 视觉冻结 | `tokens.css`（295 行）是全站唯一令牌源，已有动效令牌 `--dur-fast/--dur-slow/--ease-out/--ease-inout` 与全局 `prefers-reduced-motion` 规则 | **CSS 原样复用、class 名不变**，是视觉零风险的关键；动效只做「令牌追加」，不改现有值 |
| 守卫测试 | 102 个测试文件中 **46 个**直接耦合服务端 HTML 或 `app/static/` 资产；核心 5 文件 71 条用例 | 必须同批演进；其中 4 类会「假绿」（继续绿但不再守任何东西），最危险 |
| 部署 | 单阶段 `python:3.12-slim` 镜像、`read_only: true`、非 root `1000:1000`、`cap_drop: ALL` | Vite 产物必须**构建期进镜像**（运行期根文件系统只读），走多阶段构建 |
| 隐私红线 | 任何验证不得对真实数据开浏览器 | 验证方式＝stub 数据 + 渲染函数/组件单测 + 产物静态扫描，**不引入真机浏览器回归** |

**一句话方案**：服务端保留「认证门禁 + 安全头 + 缓存语义」，但不再拼业务 HTML，只返回一份 SPA 壳；业务数据全部走 JSON；CSS 与 class 名原样沿用（视觉不动）；Vite 产物以多阶段构建进镜像；动效按 skill 清单在用户确认后叠加。

### 0.1 调研修正：与常见假设不符的四处（实现前必须知道）

| 常见假设 | 代码实际情况 | 证据 |
|---|---|---|
| `app/main.py` 是 FastAPI 应用 | **不是**。`main.py`（3,665 行）是 Telegram 采集器主程序，零 `@app.get/post`、零 `add_middleware`、零 `mount(`、零 `include_router`、零 CSP 字符串；它只调 `mount_admin_router()`（`main.py:3366`）和 `start_webapi()`（`main.py:3382`） | 全文件 grep 均 0 命中 |
| FastAPI app 实例 | 是 `web_app`，定义在 `app/webapi.py:128-134`；管理台是运行时 `include_router` 进去的 `APIRouter`（`admin_web.py:125` `build_admin_router`）。**路由注册顺序**：模块导入期注册 webapi 全部路由 + `/images` mount → 运行期追加 admin 路由 | `webapi.py:128-134`、`:1555`、`:1660-1664` |
| `app/auth.py` 是 Web 认证 | **不是**。它是 `python -m app.auth` 的 Telethon 交互登录 CLI（读 `TG_AUTH_PHONE/CODE/2FA`），与 HTTP 认证无关 | `app/auth.py:17-72` |
| 静态资源用 StaticFiles 挂 `app/static` | **不是**。`app/static` 由 **19 条独立 `@web_app.get('/xxx.css'|'/xxx.js')` 路由**逐个读文件返回；全仓唯一 `StaticFiles` 是图库原图 `/images` | `webapi.py:203-298`、`:193-200`、`:1546-1561` |

另外两条会直接影响实现：

- **两套互不相同的写保护**（Vue 必须分开实现）：admin 路由走 `_check_csrf`（**只读表单字段 `csrf`**，`_handle_post` 用 `parse_qs` 解析，**发 JSON body 会解析出空 form → CSRF 必失败**，`admin_web.py:206-210`、`:378-382`）；图库写接口走 `_check_write_auth`（**无 token**，要求 会话 Cookie + 同源 Origin + `X-Requested-With: XMLHttpRequest`，`webapi.py:370-380`）。
- **`ui-http.js` 的 `X-CSRF-Token` 头是死代码**：`ui-http.js:50` 会写这个头，但后端 Python 侧全仓 0 处读取；所有现有 JS 都是把 token 塞进 `URLSearchParams` 的 `csrf` 字段（`similar.js:10`、`trash.js:138`、`admin-junk.js:157`、`admin-ai.js:61`）。Vue 侧不要重蹈覆辙。

---

## 1. 前端现状清单

### 1.1 页面与路由全表

| # | 页面 | 路由 | 渲染入口（文件:行） | 未登录行为 |
|---|---|---|---|---|
| 1 | 门户（工具箱） | `GET /` | `webapi.py:1634-1636` → `index_html.INDEX_HTML`（`index_html.py:1-82`） | 公开 |
| 2 | 图库 | `GET /gallery` | `webapi.py:1626-1628` → `gallery_html.GALLERY_HTML`（`gallery_html.py:1-132`） | 页面公开，数据接口需鉴权 |
| 3 | TG 登录 | `GET /tg/login` | `webapi.py:1630-1632` → `login_html.LOGIN_HTML`（`login_html.py:1-37`） | 公开 |
| 4 | 控制台登录 | `GET /admin/login` | `admin_web.py:340-348`（模板常量 `admin_web.py:88-122`） | 已登录则 `303 → /admin` |
| 5 | 运行概览 | `GET /admin` | `admin_web.py:607-646` → `views/dashboard.py:266-283` | **返回登录页 HTML，status 200** |
| 6 | 图库统计 | `GET /admin/stats` | `admin_web.py:500-513` → `views/tools.py:95-137` | 同上 |
| 7 | 分类配置 | `GET /admin/categories` | `admin_web.py:471-498` → `views/categories.py:148-167` | 同上 |
| 8 | AI 分类 | `GET /admin/ai-classify` | `admin_web.py:748-796` → `views/ai.py:163-519` | 同上 |
| 9 | 图库检测 | `GET /admin/junk` | `admin_web.py:1052-1115` → `views/tools.py:244-433` | 同上 |
| 10 | 相似审核 | `GET /admin/similar` | `admin_web.py:1234-1249`（读 `static/similar.html` + 请求期注入） | 同上 |
| 11 | 回收站 | `GET /admin/trash` | `admin_web.py:1346-1356`（读 `static/trash.html` + 请求期注入） | 同上 |
| 12 | API 管理 | `GET /admin/api` | `admin_web.py:586-605` → `views/tools.py:140-160` | 同上 |
| 13 | 数据导出 | `GET /admin/export` | `admin_web.py:515-532` → `views/tools.py:163-213` | 同上 |

控制台 9 页与侧边栏 1:1（`ui_nav.py:60-65` `ADMIN_NAV_GROUPS`，4 个分组：运行与数据 / 采集与智能 / 审核与清理 / 系统与开放）。

> **关键坑（必须写进设计约束）**：`_auth_or_login`（`admin_web.py:168-174`）对未登录的**页面**请求返回登录页 HTML 且 **status = 200**，不是 302/401。SPA 不能用「200 = 已登录」判断登录态；`tests/test_admin_asgi_stack.py:298-311` 钉死了这一语义（200 + 登录锚点 + 无会话 Cookie + 无 Location + `Cache-Control: private, no-store`）。

### 1.2 入口 HTML 生成点与骨架

| 页面 | HTML 源 | 版本化 / 注入时机 |
|---|---|---|
| 门户 / 图库 / TG 登录 | `index_html.py` / `gallery_html.py` / `login_html.py` 模块常量 | **模块导入时**执行 `static_rev.apply()` + `inject_static_nav()` |
| 控制台登录 | `admin_web.py:88-122` 常量 | 导入时 `static_rev.apply()` |
| 相似审核 / 回收站 | `app/static/similar.html`、`trash.html` | **每次请求**：`static_rev.apply()` → `inject_static_nav()` → `inject_admin_subnav(..., csrf)` |
| 控制台 9 页 | `views/shell.py:114-149` `render_shell()` | 每次请求 f-string 拼装 |

控制台外壳骨架（`views/shell.py:114-149`，Vue 侧需 1:1 复刻其结构与 class）：

```
<!doctype html><html lang="zh-CN"><head>
  meta charset / viewport(viewport-fit=cover) / title
  <link rel="icon" href="/icon.svg">
  <meta name="theme-color" media="(prefers-color-scheme: dark)"  content="#0e1024">
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="#eef0fa">
  <script src="/ui-theme.js?v=…"></script>      ← head 内同步执行，防首帧闪色
  <link rel="stylesheet" href="/tokens.css?v=…"> <link href="/ui.css?v=…"> <link href="/admin.css?v=…">
</head><body>
  <a href="#main-content" class="skip-link">跳到主要内容</a>
  <header class="ui-topbar">… brand … {render_nav(active)} … 版本徽章 + #theme-toggle …</header>
  <div class="ui-admin-layout"> {render_navigation(active, csrf)} <main id="main-content" class="{main_class}">{body}</main></div>
  <script src="/ui-dialog.js?v=…"> <script src="/ui-http.js?v=…"> [admin.js] <script src="/admin-tabs.js?v=…"> {extra_scripts}
</body></html>
```

`main_class` 取值：`main`（概览/分类/API）、`stats-main`、`page-main`、`page-main junk-page`。
`#main-content` 是 `ui-dialog.js` 焦点陷阱的 inert 目标（`ui-dialog.js:25`）——**弹层必须挂在 `<main>` 之外**（`gallery_html.py:126-127` 有明确注释）。

### 1.3 服务端注入 HTML 的数据（＝必须改成 API 的部分）

现状**没有任何 JSON 注入**（无 `<script type="application/json">`、无 `window.__DATA__`），数据全部以「已渲染 DOM 文本 / 表单 value / data-* 属性 / 隐藏字段」形式注入：

| 页面 | 注入内容 | 位置 | Vue 化后的处理 |
|---|---|---|---|
| 运行概览 | 状态快照全字段、最近错误/处理记录/频道健康/后台任务、备份下拉、CSRF、任务 label | `views/dashboard.py:49-263` | 复用 `GET /api/status`（`admin.js:130-303` 已靠它就地刷新），需核对字段覆盖全部 DOM ID 契约 |
| 分类配置 | 每行 12 类字段（`name_{i}` / `rule_*_{i}`）、图片数 `counts`、行数 `count`、`<template id="category-row-tpl">` 新增行模板 | `views/categories.py:13-167` | **必须新增 JSON 端点**；字段名带下标的契约由 `admin.py:21-108 parse_channel_form` 解析，改 JSON 时需加适配层 |
| AI 分类 | 配置、标签行、队列状态、24h 指标、小时柱（`style="--barh:…px"`）、人工验证片段、待复核样本、逐标签指标表 + **服务端生成的校准曲线 SVG** | `views/ai.py:18-519` | **必须新增 JSON 端点**；SVG 改前端绘制（数据点由 API 给） |
| 图库检测 | 进度块 `data-running`、疑似卡片列表（含 `name="ids"`、缩略图、boxes/ratio/texts/reason）、删除日志、清理配置、相似检测状态 | `views/tools.py:216-433` | 大部分已有 JSON（`/admin/junk/list`），需补清理配置与日志 |
| API 管理 | 密钥写进 `<input value>` 与 4 个 `data-copy` | `views/tools.py:38-86` | 新增 JSON 端点（注意密钥下发口径） |
| 数据导出 | 分类清单表（分类/图片数/占用） | `views/tools.py:172-205` | 新增 JSON 端点；CSV/JSON 下载沿用现有路由 |

概览页 DOM ID 契约（`admin.js` 就地刷新依赖）：`system-status`、`uptime`、`refresh-status`、`refresh-label`、`last-image`、`recent-errors`、`recent-events`、`channel-health`、`background-jobs`、`[data-metric=…]`。

### 1.4 静态资产、加载顺序与全局契约

| 页面 | CSS（顺序） | JS（顺序） |
|---|---|---|
| `/` | tokens → ui → portal.css | ui-theme(head) → ui-dialog → ui-http → portal.js |
| `/gallery` | tokens → ui → gallery.css | ui-theme(head) → ui-dialog → gallery.js |
| `/tg/login` | tokens → ui → auth.css | ui-theme(head) → ui-http(head) → tg-login.js |
| `/admin/login` | tokens → ui → auth.css | ui-theme(head) |
| `/admin`、`/categories`、`/api`、`/export` | tokens → ui → admin.css | ui-dialog → ui-http → admin.js → admin-tabs |
| `/admin/stats` | 同上 | … + admin-stats.js |
| `/admin/ai-classify` | 同上 | ui-dialog → ui-http → admin-tabs → admin-ai.js（**不加载 admin.js**） |
| `/admin/junk` | 同上 | ui-dialog → ui-http → admin-tabs → admin-junk.js（**不加载 admin.js**） |
| `/admin/similar`、`/admin/trash` | tokens → ui → admin.css → review.css | ui-dialog → ui-http → `/admin/similar.js` 或 `/trash.js` |

资产服务方式（`webapi.py:193-200` `_serve_static` + `webapi.py:203-298` 的 **19 条** `@web_app.get` 路由）：**根路径单文件路由**（`/tokens.css`、`/admin.js` …），不是 StaticFiles 挂载；响应头 `Cache-Control: public, max-age=31536000, immutable`；URL 版本由 `app/static_rev.py` 按内容 sha256 前 8 位生成 `?v=`（名单 19 项，`static_rev.py:24-44`，**不含 `similar.js` 与 `sw.js`**）。

两个必须知道的语义细节：

- `_serve_static` 在**文件缺失时返回 200 + 空 body**（不是 404，`webapi.py:199`）。dist 的资产服务**不要复用这个语义**（否则前端会拿到 200 空 JS，排查成本极高）。
- `/admin/similar.js` 走 `_secured` → `Cache-Control: no-store`（`admin_web.py:1229-1232`），且**故意不纳入版本化**；`/sw.js` 走 `no-cache` + `Service-Worker-Allowed: /`（`webapi.py:969-985`）。这两条是「固定 URL」例外，不能套用 Vite 的文件名 hash 方案。

`window` 全局契约（跨文件依赖，Vue 化后自然消失，但迁移期需注意）：
`ui-dialog.js` → `uiTrapFocus / uiAlert / uiConfirm / uiPrompt / uiConfirmSubmit / uiConfirmClick`；`ui-http.js` → `tgFetch / tgPolling / tgBindGpuRetry`；`gallery.js` → 6 个灯箱函数（`openLightbox` 等）。

**内联事件处理器：全仓 0 处**（CSP `script-src 'self'` 硬要求），全部走 `data-*` + 事件委托（`data-tg-admin-action` / `data-ui-confirm` / `data-copy` / `data-gpu-retry` / `data-library-action` / `data-metric` / `data-gallery-action` / `data-auth-tab` 等）。

### 1.5 后端接口盘点（三类）

**① 已是 JSON、可直接复用**

`/api/health`、`/api/status`、`/api/tags`、`/api/categories`、`/api/stats/analytics`、`/api/image`、`/api/random`、`/api/wallpaper`、`/api/gallery`（+ `/media` `/groups` `/meta` `/favorite` `/tags` `/delete`）、`/api/tg/login/{qr,qr/status,phone,verify,cancel}`、`/api/tg/session/info`、`/admin/csrf`、`/admin/junk/list`、`/admin/junk/{scan,stop,delete,complete}`（带 `X-Requested-With: fetch` 时返回 JSON，否则 303）、`/admin/similar/list`、`/admin/similar/decide`、`/admin/trash/list`、`/admin/library/action`、`/admin/gpu/retry`、`/admin/api/account-channels`。

**② 返回 HTML 片段（Vue 化必须替换）**

`GET /admin/ai-classify/validation/fragment`、`POST /admin/ai-classify/review`、`POST /admin/ai-classify/validation/generate`、`POST /admin/ai-classify/validation/reset`（带 `X-TG-Fragment: ai-validation` 时返回片段，否则 303）、`POST /admin/ai-classify/test`（返回整页 HTML）。

**③ 表单 POST + 303 重定向（Vue 化必须换成 JSON）**

`POST /admin/save`、`/action` + `/admin/action`、`/admin/tasks/cancel`、`/restore` + `/admin/restore`、`/api-key` + `/admin/api-key`、`/admin/ai-classify/save`、`/admin/ai-label/delete`、`/admin/ai-classify/validation/{evaluate,apply-thresholds}`、`/admin/cleanup`、`/admin/cleanup/run`、`/admin/login`、`/admin/logout`。

**④ 二进制**：`/admin/export/csv`、`/admin/export/json`、`/admin/similar/image/{id}`、`/images/*`、`/thumbs/*`。

### 1.6 鉴权、CSRF、CSP、缓存、签名图片

| 项 | 现状（证据） | Vue 侧必须照抄 |
|---|---|---|
| 会话 | Cookie `tg_admin_session`（`common.py:166`）或 Basic Auth（`admin.py:226-236`）；`HttpOnly` + `SameSite=lax` + `Path=/` + `Max-Age=604800` | `credentials: 'same-origin'`；401 → 跳登录（`admin.js` 用 `location.assign('/admin/login?expired=1')`） |
| 管理端写操作（`_check_csrf`） | CSRF token **只从 `application/x-www-form-urlencoded` 表单字段 `csrf` 读取**（`admin_web.py:206-210`），token = HMAC(csrf_seed, `"csrf|"+credential`)，绑定会话、重新登录即轮换、进程重启即失效；`GET /admin/csrf` 返回 `{csrf}` | 必须 `Content-Type: application/x-www-form-urlencoded` + body 带 `csrf`。**发 JSON body 会让 `parse_qs` 解析出空 form → CSRF 必失败**；`X-CSRF-Token` 头后端根本不读（守卫测试钉住「只发头不算 CSRF」） |
| 图库写操作（`_check_write_auth`） | **无 CSRF token**，要求三件套：有效会话 Cookie（API Key 无效，403「API Key 仅限读取」）+ 同源 `Origin` + `X-Requested-With: XMLHttpRequest`（`webapi.py:370-380`） | 用 `application/json` body + 该头；这是与 admin 完全不同的一套，**不要混用** |
| 鉴权口径差异 | `/api/categories` **仅认 API Key**（Cookie 不认）；`/api/gallery/media` **仅认 header/Cookie**（`key` 传空）；`/api/tg/*` 全部需管理员会话（否则 403）；`/api/random` 默认 302、`format=json` 才返 JSON；`/api/wallpaper` 302 且**无鉴权**（IP 限流 30/min）；`/api/image` 分类不存在时返回 **HTTP 200 + `{"code":404}`** | 前端错误处理不能只看 HTTP 状态码，`/api/image` 这类要读 body 里的 `code` |
| 状态快照缓存 | `GET /api/status` 有 **60s TTL 缓存**（`admin.py:581-606`），前端 15s 轮询不会放大开销 | 轮询间隔可保持现状，不要为「实时性」缩短 |
| 请求体上限 | admin POST body 上限 `MAX_BODY_BYTES = 128 KB`（`admin.py:16`），登录 16 KB（`admin_web.py:353`），超限 413 | 批量操作（如分类保存、批量删除）注意分片 |
| 校验错误格式 | `RequestValidationError` 已被改写为 **400 + `{"detail": "loc: msg"}`**（`webapi.py:146-153`），不是 FastAPI 默认 422 数组 | 错误文案统一从 `detail` 读 |
| CSP（管理页） | `default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; form-action 'self'; frame-ancestors 'none'`（`admin_web.py:56-59`） | 见 §2.8 |
| CSP（公开页） | 另加 `img-src 'self' data: blob:`（`webapi.py:1641-1649`） | 门户/图库可继续用 data:/blob: 图 |
| 缓存 | 中间件 `protect_media`（`webapi.py:443-484`）：`/admin*`、`/api/`、`/images/` 兜底 `private, no-store`，但放过 `/admin*.css|.js` 版本化资源；`/thumbs/` 200 时 `private, max-age=3600` | 新增 `/assets/*` 路径**不匹配任何前缀** → 可安全下发 `immutable` |
| 图片签名 | `/images/`、`/thumbs/` 需会话 / API Key / HMAC 签名（`webapi.py:385-405`），**签名 15 分钟过期**；`gallery.js:81-114 recoverImage()` 指数退避重试并调 `/api/gallery/media` 刷新 | SPA 长时间停留必须保留等价恢复链 |
| Service Worker | `app/static/sw.js`（18 行）**不缓存任何东西**，只负责清理历史 `tg-gallery*` 缓存；仅在 `/gallery` 注册；服务端固定 URL + `no-cache` + `Service-Worker-Allowed: /`（`webapi.py:969-985`） | **不得改路径、不得内容 hash 版本化**（护栏 `test_frontend_csp_and_assets.py:92-96`），否则老设备上的旧 SW 永远不会被替换 |

### 1.7 导航与主题（靛夜 2.0 冻结项）

- 顶栏主导航 3 项：`("/", "🧰 工具箱")`、`("/gallery", "🖼 图库")`、`("/admin", "⚙ 控制台")`（`ui_nav.py:21-48`）；**当前页 = 最长前缀命中**（`current_nav`，`ui_nav.py:28-38`），`/admin/similar` 与 `/admin/trash` 都归「控制台」；登录页不给任何 `aria-current`。
- 控制台分组侧边栏（`ui_nav.py:60-108`）：Python 渲染页用 `nav-link active` + `aria-current="page"`；静态页（相似/回收站）用 `nav-link is-context` 弱高亮，**`aria-current` 归顶栏**（「顶栏唯一当前页」约定）。
- 侧边栏内含登出表单 `<form method="post" action="/admin/logout">` + `csrf` 隐藏字段。
- 主题唯一来源 `ui-theme.js`：读 `localStorage['tg-theme']` → 否则 `matchMedia('(prefers-color-scheme: light)')` → 写 `documentElement.dataset.theme`，**在 `<head>` 内同步执行防闪白**；按钮兼容 `#theme-toggle` / `#themeToggle`。护栏 `tests/test_ui_theme_single.py`（`tg-theme` 只允许出现在这一个文件）。
- 设计令牌 `app/static/tokens.css`（295 行）：深色默认 + `[data-theme="light"]` 同名重定义；圆角 8/12/16/999、间距 4 的倍数、字号 `--fs-11…--fs-28`、z-index 全站单一权威表 `--z-*`、壳层几何 `--shell-topbar-h: 56px` / `--sidebar-w: 224px` / 内容宽 `--w-wide 2400` `--w-content 1280` `--w-portal 1120`、断点只有 640 / 760 / 1100 三档。
- 已有动效令牌：`--dur-fast: 150ms`、`--dur-slow: 250ms`、`--ease-out: cubic-bezier(.22,.61,.36,1)`、`--ease-inout: cubic-bezier(.4,0,.2,1)`；`tokens.css:288-295` 已有全局 `prefers-reduced-motion` 规则（`animation-duration: .01ms !important` 等）。

### 1.8 部署形态

- `Dockerfile`：单阶段 `python:3.12-slim`，`COPY app /app/app`，`chmod -R a+rX,u+w /app/app`，`USER 1000:1000`，`CMD ["python","-m","app.main"]`。
- `docker-compose.yml`：`read_only: true`、`cap_drop: ALL`、`user: "1000:1000"`、`mem_limit: 1g`、`cpus: 1`、`tmpfs: /tmp:size=160m`、健康检查 `python -m app.healthcheck`、端口 `8090`（web）/ `8091`（botproxy）。
- `.dockerignore` 已排除 `.zwork/`、`tests/`、`docs/`、`.github/`；**未排除 `frontend/`**（新增目录默认进构建上下文）；`tests/test_build_context_ignore.py` 钉住「Dockerfile 的每个 COPY 源必须可达」+「凭据条目必须同时在两份清单里」。

---

## 2. Vue 3 + Vite + TypeScript 工程架构

### 2.1 技术选型与版本（2026-12-20 实测 npm）

| 包 | 实测最新版本 | 说明 |
|---|---|---|
| vue | 3.5.48 | SFC 预编译，**必须用 runtime-only 构建**（避免 `new Function` 触发 CSP） |
| vite | 8.4.4 | engines `^20.19.0 \|\| >=22.12.0`；本机 Node **v22.13.0** ✅（环境声明的 v24 与 shell 实测不一致，以实测为准） |
| @vitejs/plugin-vue | 6.1.2 | peer `vite ^5\|\|^6\|\|^7\|\|^8` ✅ |
| vue-router | 5.7.6 | 官方迁移指南明确：**对 v4 用户无破坏性变更**（仅 IIFE 构建不再内置 `@vue/devtools-api`） |
| pinia | 4.1.1 | peer `vue ^3.5.11`、`typescript >=5.6.0` |
| typescript | 7.1.2 | ⚠️ TS 7 为原生化大版本，`vue-tsc` 兼容性需实现期验证；**建议先 pin `typescript@~5.9`** |
| vue-tsc | 3.4.3 | 类型检查 |
| vitest | 5.1.2 | 单测；配 `@vue/test-utils` + `happy-dom`/`jsdom` |

> 版本风险（决策项 D1）：`vue-router 5` / `pinia 4` / `typescript 7` 均为较新大版本。若实现期发现生态不兼容，回退到 `vue-router@4` / `pinia@3` / `typescript@5.9`，架构不受影响。

### 2.2 目录结构（建议）

```
frontend/                      # 独立前端工程，仓库根新增
├─ index.html                  # Vite 入口；head 内保留 ui-theme.js → tokens.css 顺序
├─ vite.config.ts              # base: '/'，build.outDir: 'dist'，dev.proxy → FastAPI
├─ tsconfig.json / env.d.ts
├─ src/
│  ├─ main.ts                  # createApp + router + (可选) pinia
│  ├─ App.vue                  # 壳层：skip-link / ui-topbar / ui-admin-layout / main#main-content
│  ├─ router/
│  │  ├─ index.ts              # 路由表 = 唯一导航来源（对应 ui_nav.py 的两份定义）
│  │  └─ guards.ts             # 登录态守卫（不依赖 200 判定）
│  ├─ api/                     # http 客户端 + 按域分模块的端点封装
│  │  ├─ http.ts               # 照抄 ui-http.js 语义：超时/401/错误中文化/轮询治理
│  │  ├─ csrf.ts               # GET /admin/csrf → 表单字段 csrf
│  │  └─ {gallery,admin,ai,junk,similar,trash,tg}.ts
│  ├─ stores/                  # 仅在确需跨页共享时使用（见 §2.4）
│  ├─ components/
│  │  ├─ shell/                # UiTopbar / UiNav / UiSidebar / UiAdminLayout / ThemeToggle
│  │  ├─ ui/                   # Dialog(替代 ui-dialog.js) / Toast / Skeleton / FieldError / Switch
│  │  └─ domain/               # GalleryGrid / Lightbox / JunkCard / SimilarCompare / TrashList …
│  ├─ pages/                   # 13 个页面组件，与路由 1:1
│  ├─ styles/
│  │  ├─ tokens.css            # ← 原样搬运 app/static/tokens.css（唯一令牌源）
│  │  ├─ ui.css                # ← 原样搬运
│  │  └─ {admin,gallery,portal,auth,review}.css   # ← 原样搬运
│  ├─ composables/             # usePolling / useSignedMedia / useLightbox / useSelection …
│  └─ types/                   # 与后端 JSON 对应的 TS 类型
└─ tests/                      # vitest：组件单测 + 路由表单测 + 产物扫描
```

**CSS 策略（视觉冻结的关键决策）**：第一阶段**原样搬运** `tokens.css / ui.css / admin.css / gallery.css / portal.css / auth.css / review.css`，Vue 模板沿用现有 class 名，**不引入 scoped CSS / CSS Modules / 原子类**。理由：
1. 视觉零风险（只换实现不改观感）；
2. `tests/_css.py` 的 `rules_of()` 走「选择器字符串精确相等」匹配，scoped 属性选择器（`.foo[data-v-xxx]`）会让全部 CSS 守卫断言返回空；
3. 死 CSS / 令牌 / z-index / 圆角 / 字号 / 断点 / `!important` 守卫可继续在**源码 CSS** 上跑。

后续如需组件化样式，作为独立批次（见 §3 批次 5），且必须同步迁移守卫。

### 2.3 路由设计

- **history 模式**，URL 与现状完全一致：`/`、`/gallery`、`/tg/login`、`/admin/login`、`/admin`、`/admin/stats`、`/admin/categories`、`/admin/ai-classify`、`/admin/junk`、`/admin/similar`、`/admin/trash`、`/admin/api`、`/admin/export`。
- 路由表即导航唯一来源：`NAV_ITEMS`（顶栏 3 项）与 `ADMIN_NAV_GROUPS`（侧栏 4 组 9 项）迁移为 `src/router/nav.ts` 常量，并保留「最长前缀命中」「顶栏唯一 `aria-current`」「静态页侧栏用 `is-context` 弱高亮」三条语义。
- 登录页与控制台共用同一份 bundle，按服务端注入的认证态分支（见 §2.6 门禁方案）。
- `scrollBehavior`：切换页面回顶部；图库/回收站保留自身滚动与无限加载位置。
- 404：新增 NotFound 视图，**不得改变现有 404 语义**（现有未匹配路径由 FastAPI 返回 JSON/HTML 404）。

### 2.4 状态管理：Pinia 是否必要

**结论：第一批不引入 Pinia。** 理由：现有前端是「页面级脚本 + 少量全局工具」，跨页共享状态只有主题（`localStorage`）与 API Key（`sessionStorage`）；`tgFetch / tgPolling` 语义用 composable 即可表达。

引入 Pinia 的触发条件（后续批次按需）：
- 图库筛选/选择状态需要跨「图库 ↔ 灯箱 ↔ 相似审核」共享；
- 控制台外壳需要全局 Toast / 弹窗队列 / 任务进度；
- 需要跨路由缓存（如概览快照、分类列表）避免重复请求。

若引入，只建 3–4 个 store（`auth`、`toast`、`gallery`、`jobs`），避免把页面局部状态全塞进全局。

### 2.5 组件拆分（与现有 DOM 契约对齐）

| 层 | 组件 | 对应现状 |
|---|---|---|
| 壳层 | `UiTopbar` / `UiNav` / `UiSidebar` / `UiAdminLayout` / `SkipLink` / `ThemeToggle` | `views/shell.py:114-149`、`ui_nav.py` |
| 基础 UI | `UiDialog`（确认/危险/输入）、`UiToast`、`UiSkeleton`、`UiFieldError`、`UiSwitch`、`UiButton` | `ui-dialog.js`、`ui.css`、`views/shell.py` 的 `field()` / `check_field()` / `render_notice()` |
| 领域 | `GalleryGrid`（瀑布流）/ `Lightbox` / `SelectionDock` / `JunkCard` / `SimilarCompare` / `TrashList` / `StatsCharts` / `AiValidationPanel` | `gallery.js`、`admin-junk.js`、`similar.js`、`trash.js`、`admin-stats.js`、`admin-ai.js` |
| 页面 | 13 个 page 组件 | 13 条页面路由 |

保留的硬结构：`#main-content` 作为 `<main>` 锚点与 inert 目标；弹层用 `<Teleport to="body">` 挂在 main 之外；z-index 一律引用 `--z-*` 令牌。

### 2.6 与 FastAPI 的集成方案

**（A）页面路由：服务端只返回 SPA 壳，保留认证门禁**

推荐**双壳方案**（决策项 D2）：
- 未登录请求页面路由 → 服务端仍返回 **200 + 登录壳**（极小 HTML：安全头一致、`<div id="app" data-auth="anonymous">`、同一份 JS/CSS），**不下发会话 Cookie、不含任何业务数据**；
- 已登录 → 返回应用壳（`data-auth="session"` + 版本号等少量引导信息）。

好处：保留 `_auth_or_login` 的既有语义与安全属性（守卫测试只需把登录锚点从 `name="password"` / `action="/admin/login"` 换成壳锚点），避免未登录用户下载控制台 bundle。

**（B）新增 JSON 端点清单（约 14 个，均为新增，不改业务层）**

| 页面 | 新增端点（建议） | 替代的现状 |
|---|---|---|
| 概览 | **无需新增读接口**：`GET /api/status` 字段已覆盖概览页全部数据（`healthy / database_ok / library_writable / telegram_connected / uptime / monitored_channels / today_* / total_images / total_size / disk_free* / memory* / database_size / database_backups / last_image / background_jobs / category_rows / recent_errors / recent_events / channel_health / similar_scan / ai_classify / inference_* / quota`）。只需补 `GET /admin/api/backups` | `views/dashboard.py` 注入 |
| 分类配置 | `GET /admin/api/channels`、`POST /admin/api/channels`、`GET /admin/api/backups`、`POST /admin/api/restore` | `POST /admin/save`（303）、`/restore`（303）、服务端行模板 |
| AI 分类 | `GET /admin/api/ai-classify`（配置+队列+验证集+指标+redis+推理后端+校准曲线数据点）、`POST /admin/api/ai-classify/save`、`POST /admin/api/ai-classify/test`、`POST /admin/api/ai-label/delete`、`GET/POST /admin/api/ai-validation/*`（generate/review/reset/evaluate/apply-thresholds） | HTML 片段 + 303 |
| 图库检测 | `GET /admin/api/cleanup`、`POST /admin/api/cleanup`、`POST /admin/api/cleanup/run` | 清理配置表单 + 303 |
| API 管理 | `GET /admin/api/public-key`、`POST /admin/api/public-key` | `/api-key`（303） |
| 数据导出 | `GET /admin/api/export/summary`（分类清单 + 总数） | 分类清单表注入 |
| 概览动作 | `POST /admin/api/action`（白名单 `common.ADMIN_ACTIONS` 21 项）、`POST /admin/api/tasks/cancel` | `/action`、`/admin/tasks/cancel`（303） |
| 构建版本号 | `GET /api/version` | `render_shell` 内联 `build_info()['release']` |
| 登录/登出 | **建议保留现有表单 POST + 303**（SPA 用 `fetch` 跟随重定向或 `location` 跳转） | 不改后端，保留 429 锁定与 Cookie 语义 |

**实现方式建议：走「双模」而不是新造路径。** 现有 admin POST 已经用 header 分流：`X-Requested-With: fetch` → 返回 JSON 而非 303（junk 四个端点，`admin_web.py:1138/1157/1176/1215`）、`X-TG-Fragment: ai-validation` → 返回 HTML 片段（`:229-230`）。建议把 `X-Requested-With: fetch`（或 `Accept: application/json`）提升为**全局 JSON 分流开关**，让同一批端点按 header 返回 JSON——这样 `test_admin_asgi_stack.py` 等护栏改动最小，也不用维护两套 URL。

**注意**：AI 分类的 5 个验证端点目前返回 HTML 片段，前端 `admin-ai.js` 是「局部替换 `#ai-validation`」。改 JSON 后前端要自己渲染该区域（含进度、待复核样本、逐标签指标），这是全案改造面最大的一块。

**（C）JSON 写接口的统一约定**

- 认证：Cookie（`credentials: 'same-origin'`）；
- CSRF：body 带 `csrf` 字段（`application/x-www-form-urlencoded`），**不要只发 `X-CSRF-Token` 头**；
- 响应：`{ ok: boolean, message?: string, error?: string, ... }`，HTTP 语义码保持现状（400/401/403/429）；
- 错误中文化沿用 `ui-http.js` 的做法（尽量取 JSON `detail`/`error`，否则给中文兜底）。

**（D）分类表单契约**

`admin.py:21-108 parse_channel_form` 依赖 `name_{i}` / `rule_*_{i}` / `count` 隐藏字段。建议：前端发 JSON 数组，**在路由层加一个 JSON → 现有表单结构的适配函数**，不动 `admin.py` 业务层（避免牵连 `tests/test_admin.py` 的解析用例）。

**（E）静态与 SPA fallback**

- Vite 产物挂 `/assets/*`（`web_app.mount("/assets", StaticFiles(directory=dist/assets))` 或等价的显式路由），响应头 `public, max-age=31536000, immutable`（Vite 文件名自带 hash，不需要 `?v=`）。
- `dist/index.html` 由新增的页面路由返回，**必须带与现状一致的安全头**（管理页 `SECURITY_HEADERS`、公开页 `_PUBLIC_PAGE_HEADERS`）。
- **不要用通配 catch-all 吞掉 API**：SPA fallback 只对「已注册的页面路由」生效，未知路径保持现有 404。
- 保留 `static_rev` 对 `tokens.css / ui.css / *.css` 的 `?v=` 版本化（壳 HTML 仍走 `static_rev.apply()`），Vite 产物用文件名 hash，两套版本化机制并存即可。

### 2.7 构建产物部署（Docker）

```dockerfile
# 阶段 1：前端构建（新增）
FROM node:22-slim AS fe
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build            # 产出 /fe/dist

# 阶段 2：现有 Python 镜像
FROM python:3.12-slim
...（现有层不变）...
COPY app /app/app
COPY --from=fe /fe/dist /app/dist                 # 新增：放在 app 包**之外**
RUN chmod -R a+rX,u+w /app/app /app/dist /app/requirements.txt   # 现有 chmod 口径 + dist
USER 1000:1000
CMD ["python", "-m", "app.main"]
```

**dist 放 `/app/dist`（不是 `/app/app/dist`、更不是 `app/static/dist`）**：`tests/test_ui_inline_style.py` 会扫描 `app/` 下所有 `.py/.html/.js` 的 `style="..."` 属性（`MARKUP_SUFFIXES`，`test_ui_inline_style.py:40`），dist 落在 `app/` 内会被误伤；放包外可彻底规避。代价是必须把 `/app/dist` 补进 `Dockerfile:61` 的 `chmod` 命令（否则非 root 读不到）。

要点与风险：

- **必须构建期进镜像**：运行期 `read_only: true` + 只有 4 个 volume（`./config`、`./data`、图库目录、token 文件），没有前端位置可写；
- **`.dockerignore` 只能加 `frontend/node_modules/`**：`frontend/` 与 `frontend/dist` 都**不能**加——`tests/test_build_context_ignore.py::BuildContextTests::test_dockerfile_sources_are_reachable_through_the_ignore_list` 会解析 Dockerfile 的 COPY/ADD 源并断言不被排除（`COPY --from=fe /fe/dist …` 的源是 `/fe/dist`，不受影响；但若将来改成 `COPY frontend/dist …` 且被 ignore，就会红）；
- `.gitignore` 需新增 `frontend/node_modules/`、`frontend/dist/`（dist 由构建机产出，不入库）；注意现有 `.gitignore` 没有任何会吞掉 `frontend/` 的规则；
- **发布链路必须同步（阻塞项）**：`release.py:38-45` 的 `collect()` 目前只上传 `app/`、`tests/`、`ROOT_FILES`（`Dockerfile`/`requirements.txt`/`release.sh`/`release.py`/`config.example.yaml`/`docker-compose.yml`/`.dockerignore`/`.gitignore`）与 `docs/*.md`——**必须把 `frontend/`（源码 + lockfile）加进上传清单**，否则远端 `docker build` 找不到 Node 构建源；`release.sh:158-161` 的源码同步只 `cp -a "$STAGE/app/."`，需补一条 `frontend/` 同步；`app/build_info.json` 的 sha256 清单目前不覆盖 frontend，建议纳入以补齐供应链可追溯；
- `release.sh:40-44` 的 smoke 会 curl `/`、`/admin/login`、`/gallery`、`/healthz` 并要求 200——SPA 接管后这四条必须仍然 200；`/healthz` 的路径与状态码语义**绝对不能动**（`app/healthcheck.py` 与 compose healthcheck 硬依赖）；
- 候选镜像门禁仍跑 `python -m unittest discover -s tests -q`（`release.sh:90-93`，`--read-only --memory 768m`），前端单测另加 `npm test` 步骤；`tests/test_ci_collection_floor.py` 的 `MIN_COLLECTED = 950` 在大批删除守卫后需同批下调；
- `protect_media` 中间件不匹配 `/assets/*`，缓存头不会被覆盖；`/admin*` 页面壳仍会被兜底成 `private, no-store`（符合预期）；
- `http_compress`（`app/http_compress.py`）按 content-type 白名单压缩（`text/css`、`application/javascript` 在列），`/assets/*.js|css` 会自动 gzip，无需改动；
- **不要动** `main.py` 的收尾段（`tests/test_graceful_shutdown.py:252-294` AST 钉住顺序与 `admin_server` 属性存在性，2026-12-04 就因 `admin_server.stop` AttributeError 导致整段收尾被跳过）与 `docker-compose.yml` 的 `stop_grace_period`。

### 2.8 CSP 兼容做法

| 约束 | 做法 |
|---|---|
| `script-src 'self'`（无 inline） | Vite 产物是外链 `<script type="module" crossorigin src="/assets/…">`，合规。**禁止**：内联 `<script>`、`on*=` 属性、`vite-plugin-singlefile`、任何 `eval`/`new Function` |
| 运行时模板编译 | 必须用 `@vitejs/plugin-vue` 预编译 SFC，**不得使用运行时模板编译器**（`vue/dist/vue.esm-bundler` 的 full build 含 `new Function`） |
| modulepreload polyfill | **必须关掉**：Vite 默认 `build.modulePreload.polyfill: true` 会往 HTML 注入一段**内联 `<script>`**，直接被 `script-src 'self'` 拦掉，页面会白屏。设 `build.modulePreload.polyfill = false` |
| 管理台没有 `img-src` / `font-src` | 两处 CSP 都未声明 → 回落 `default-src 'self'`，即**管理台不允许 `data:` / `blob:` 图片与 `data:` 字体**（公开页才有 `img-src 'self' data: blob:`）。因此必须 `build.assetsInlineLimit = 0`，禁掉小资源内联为 data URI |
| `style-src 'self' 'unsafe-inline'` | Vue 运行时 `:style` 绑定可用；为守住「无 inline style」精神，**优先用 CSS 自定义属性**（`:style="{ '--barh': px }"`）——现状 Python/JS 已在用该写法（`views/ai.py` 的 `style="--barh:…px"`、`admin.js` 的 `setProperty('--pct')`），且 `test_ui_inline_style.py` 对自定义属性有豁免 |
| 无 `<style>` 块 | SFC 样式编译为独立 CSS 文件，不产生 `<style>` |
| `connect-src` 缺省 → `default-src 'self'` | 生产同源无问题；**开发期**用 Vite dev server（自带 HTML，无 FastAPI CSP 头）+ `server.proxy` 代理 `/api`、`/admin`、`/images`、`/thumbs`，不要用跨域直连（HMR 的 `ws://` 也会被 `connect-src 'self'` 拦） |
| `frame-ancestors 'none'` / `form-action 'self'` | 保持；Vue Router history 模式不受影响 |
| 产物护栏 | 新增「dist 静态扫描」测试：禁止无 `src` 的 `<script>`、`on*=`、`<style>`、内联 `style=`（自定义属性除外），作为 CSP 回归护栏 |

**必做的 Vite 配置**：

```ts
// frontend/vite.config.ts
export default defineConfig({
  base: '/',
  build: {
    modulePreload: { polyfill: false },   // ★ 否则注入内联 <script>，被 script-src 'self' 拦
    assetsInlineLimit: 0,                 // ★ 否则小资源变 data:，管理台 CSP 无 img-src/font-src data:
    cssCodeSplit: true,                   // SFC 样式提外部 .css，不走运行时注入
    target: 'es2020',
    sourcemap: false,
    rollupOptions: { output: {
      entryFileNames: 'assets/[name]-[hash].js',
      chunkFileNames: 'assets/[name]-[hash].js',
      assetFileNames: 'assets/[name]-[hash].[ext]',
    } },
  },
  server: { hmr: { overlay: false } },
})
```

**SPA fallback 不要用通配 catch-all**：`@web_app.get("/{full_path:path}")` 必须注册在所有现有路由之后，且会抢占 `/images`、`/thumbs`、`/api/*`、`/admin/*`、`/sw.js`、`/manifest.webmanifest`、`/icon.svg` 与 19 条静态资产路由。**建议改为「已注册页面路由的白名单 fallback」**，未知路径保持现有 404 语义。

### 2.9 无障碍、焦点、主题

- 焦点陷阱：`ui-dialog.js` 现有实现是「`#main-content` inert + 焦点循环」；Vue 侧用 `<Teleport>` + `inert` + 焦点归还（现状灯箱已有焦点归还）。
- `aria-current` 唯一性：顶栏唯一当前页；侧栏静态页用 `is-context`。
- 表单：`label` 不用 placeholder；错误用「动作 + 颜色 + 文字」三重提示；`aria-invalid` + `aria-describedby`（现状 `views/shell.py:161-188` 已有该结构）。
- 主题：`ui-theme.js` 逻辑迁为 `src/composables/useTheme.ts`，但**必须在 `<head>` 内同步执行**（防闪白）→ 建议保留一个极小的外链脚本 `/ui-theme.js`（或由 Vite 产出独立 entry 并在 head 内同步加载）。

---

## 3. 分批迁移与测试策略

### 3.1 批次划分（每批可独立发布、可回滚）

| 批次 | 范围 | 依赖 | 产出 |
|---|---|---|---|
| **0. 底座** | 建 `frontend/` 工程、Vitest/Stylelint/ESLint、搬运 `tokens.css` 等 CSS、http 客户端；**不改任何现有文件** | 无 | 前端工程 + 单测框架；现有 `tests/` 全绿作基线 |
| **1. 门户 + 图库**（公开页，风险最低） | `/`、`/gallery` 两个页面 Vue 化；图库全部走已有 JSON | 批次 0 | 公开页迁移；`sw.js` 保留原路径 |
| **2. 控制台外壳 + 概览 + 统计** | 壳层组件、`/admin`、`/admin/stats`；新增 `/api/admin/backups` | 批次 1 | 控制台骨架与鉴权门禁方案落地 |
| **3. 分类配置 + API 管理 + 数据导出** | 表单类页面（最需要 JSON 化的部分）+ 适配层 | 批次 2 | 写操作 JSON 化 |
| **4. 图库检测 + 相似审核 + 回收站** | 已有 JSON 为主；补清理配置 | 批次 2 | 审核链路迁移 |
| **5. AI 分类**（最重） | HTML 片段 → JSON；校准曲线 SVG 改前端绘制 | 批次 2 | 最后一块硬骨头 |
| **6. 收尾** | 登录页统一、动效叠加、CSS 组件化（可选）、旧 `app/static/*` 下线、文档同步 | 全部 | 旧资产删除 + `docs/ARCHITECTURE.md` 更新 |

> 建议顺序理由：公开页无鉴权、无守卫包袱；AI 分类的「HTML 片段局部替换 + 服务端 SVG」改造面最大，放最后。

### 3.2 每批的验证方式（隐私红线：不碰真实数据、不开真机浏览器）

1. **stub 数据渲染**：Vue 组件单测（Vitest + `@vue/test-utils` + `happy-dom`）用固定 fixture 渲染；后端侧沿用现有做法——直调渲染函数/端点 + stub server（`tests/test_admin_page_routes.py` 的 `_StubServer` 模式）。
2. **守卫测试同批演进**（见 §3.3），**不允许「先删测试再改代码」跨批遗留**。
3. **产物静态扫描**：`dist/index.html` 与 chunk 的 CSP 合规扫描、manifest 完整性（每个 entry 200 + `immutable`）。
4. **真实 HTTP 冒烟**：沿用 `tests/test_admin_asgi_stack.py` 的 uvicorn 线程 + urllib 口径（**不要引入 httpx**，镜像门禁会 ModuleNotFoundError）。
5. **不做的验证**：不开浏览器对真实数据截图；视觉回归靠「CSS 原样搬运 + class 名不变」保证，而非截图比对。

### 3.3 守卫测试演进总表

**核心 5 文件（71 条用例）**

| 文件 | 用例 | 现状断言 | SPA 后 | 建议演进 |
|---|---|---|---|---|
| `test_admin_page_routes.py` | 5 | 9 条页面路由 200 + body 含 `ui-dialog.js` / `ui-theme.js?v=` 顺序 / `data-ui-danger` / 无内联 script / 页脚脚本版本化 | 4 条红、1 条**假绿** | ①改写为「9 个前端路由均返回 200 + `text/html`」；②降级为 dist 静态检查（head 顺序、双 theme-color、favicon）；③删除（迁前端单测）；④降级为产物扫描；⑤改写为 manifest 检查 |
| `test_admin_asgi_stack.py` | 21 | Cookie 属性、429 锁定、303/Location、CSRF 拒绝、CSP 头、线程池卸载（**后端行为**）+ HTML 锚点（`name="password"` / `name="csrf"` / `trash.js?v=`） | 部分红 | **全部保留**，HTML 锚点换成状态码/头/JSON；CSRF token 改从 `GET /admin/csrf` 取；CSP 头断言原样保留；body 扫描移交产物检查 |
| `test_ui_nav_current.py` | 11 | 导航唯一来源、顺序、`aria-current` 唯一、`.is-context` 只定义一次 | 9/11 红 | 拆：导航意图 → 前端路由表单测；`current_nav` 逻辑 → TS 等价单测；`.is-context` 样式 → Stylelint/产物检查 |
| `test_ui_redesign_layout.py` | 24 | 布局结构、灯箱手势与加载顺序、门户 Bento、review.css 基线、**标签配对（HTMLParser）** | 23/24 红，TagBalance **假绿** | `test_excluded_model_keeps_gpu_summary` 原样保留；TagBalance 删除（Vue 编译期保证）；其余迁前端单测或删除 |
| `test_frontend_csp_and_assets.py` | 10 | 无内联 script/`on*=`/`<style>`、资产 `?v=` 版本化、`_ASSETS` 可达且 immutable、公开页与登录页 CSP 头 | 3 条红、3 条假绿、2 条 CSP 头不受影响 | CSP 头断言**原样保留**；内联三查降级为 dist 扫描；资产版本化改写为 Vite manifest 检查；`sw.js` 例外检查保留 |

**次要受影响（33 个）与额外牵连（8 个）**：按断言意图分流——

| 意图 | 代表测试 | 去向 |
|---|---|---|
| 后端安全契约（CSP 头 / Cookie / CSRF / 401 / 403 / 429） | `test_admin_asgi_stack`、`test_frontend_csp_and_assets:182-250`、`test_admin_cookie_flags` | **原样保留**，只换锚点 |
| 设计令牌单一来源（颜色/字号/圆角/z-index/对比度） | `test_ui_contrast_tokens`（WCAG 复算，**建议原样保留**，只改路径）、`test_ui_font_tokens`、`test_ui_radius_tokens`、`test_ui_zindex`、`test_ui_admin_css_tokens` | 保留在源码 CSS 上跑（因 CSS 原样搬运）；可选叠加 Stylelint 白名单规则 |
| 单一来源 / 无重复 | `test_ui_nav_current`、`test_ui_no_duplicate_globals`、`test_ui_no_important` | 迁前端（路由表单测 + Stylelint） |
| XSS 转义 | `test_ui_admin_escape`（15 条） | 迁前端单测（Vue 插值默认转义，只需测 `v-html` 白名单点） |
| DOM 结构 / 无障碍 | `test_ui_focus_trap`、`test_ui_lightbox_and_login`、`test_ui_skeleton`、`test_ui_field_errors`、`test_ui_control_scoping` | 迁 Vitest 组件单测 |
| 布局 / 视觉规格 | `test_ui_redesign_layout`、`test_gallery_masonry`、`test_ui_markup_details` | 删除（改由 CSS 原样搬运 + 人工评审保证） |
| JS 行为（innerHTML / 裸 fetch / IIFE / 全局泄漏） | `test_ui_innerhtml_guard`、`test_ui_http_wiring`、`test_ui_admin_js_scope`、`test_ui_no_duplicate_globals` | 删除（TS strict + ESLint + 打包已覆盖） |
| 路由存在性 | `test_admin_page_routes:156-168` | 改写为 SPA fallback 冒烟 |
| 静态资产服务 | `test_frontend_csp_and_assets:79-145`、`test_http_compress:377-409`、`test_web_service_worker` | 改写为 manifest 完整性（200 + immutable + gzip） |

**必须一并核对的其它守卫**（本次调研新确认）：

| 测试 | 断言 | 影响 |
|---|---|---|
| `tests/test_ui_inline_style.py` | 扫 `app/` 下 `.py/.html/.js` 的 `style="..."`，只允许 `--custom-prop` 形式 | 🔴 dist 必须放 `app/` **之外**（`/app/dist`），否则产物被误伤 |
| `tests/test_admin_cookie_flags.py` | `set_cookie` 必须传 `secure`/`httponly`/`samesite`，且 `secure` 引用 `COOKIE_SECURE` | 🟡 别动登录实现 |
| `tests/test_csrf_session_bound.py` | CSRF token 必须绑定会话 | 🟡 别退回进程级常量 |
| `tests/test_release_readiness.py` | 「上传清单 → validate 挂载 → 镜像可见」链 | 🟡 `release.py` 加 `frontend/` 后需同步 |
| `tests/test_build_context_ignore.py` | Dockerfile COPY 源不被 `.dockerignore` 排除 | 🟡 见 §2.7 |
| `tests/test_graceful_shutdown.py` | `main.py` 收尾顺序 + `admin_server` 属性存在性 + `stop_grace_period` | 🟡 **不要动 `main.py` 清理段** |
| `tests/test_web_service_worker.py` | `/sw.js` 字节与磁盘一致、`no-cache` + `Service-Worker-Allowed: /`、无 fetch 监听、清 `tg-gallery*` | 🟡 保留 `app/static/sw.js` 与 `webapi.py:969-985` |
| `tests/test_http_compress.py` | 压缩白名单与响应头 | 🟡 `/assets/*.js|css` 走同一中间件，确认未被排除 |

**三条容易踩的连锁**：

- `tests/test_ci_collection_floor.py` 的 `MIN_COLLECTED = 950`；本次全量实测 **1116 条（1111 passed + 5 skipped）**，余量约 166 条。批量删除 46 个耦合守卫文件会吃掉这段余量，**必须同批下调**；
- `tests/test_single_source_and_dead_code.py` 的 `MainExecRatchetTests.CEILING` 统计 `tests/*.py` 里的 `exec(ast.Module…)` 站点，删测试文件时需同步核对；
- `tests/test_frontend_csp_and_assets.py` 的 `page_sources()` **硬编码 6 个 HTML 源**（`:37-49`），Vue 接管后这 6 个源不存在，三条内联检查会「无源可扫」而**假绿**——必须改成扫 `dist/` 或显式豁免，不能留着不管。

### 3.4 风险清单

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | **守卫测试假绿**（TagBalance / 无内联三查继续绿但不再守任何东西） | 安全护栏静默失效 | 批次 1 之前先把这批「假绿」测试改源或删除，并在文档记录 |
| R2 | 未登录页面返回 200 的语义被误用为「已登录」 | 未登录用户看到控制台骨架 / 越权 | 双壳方案 + 登录态一律以 `/api/status` 401 或服务端注入的 `data-auth` 为准 |
| R3 | 图片签名 15 分钟过期 | 图库长时间停留后图片 403 | 保留 `recoverImage` 等价链（`/api/gallery/media` 刷新 + 指数退避） |
| R4 | Service Worker 路径变更 | 老设备旧 SW 永不替换、遗留缓存 | 固定 `/sw.js`、不加内容 hash、保留 `activate` 清理逻辑 |
| R5 | `protect_media` 缓存覆盖 | 新资产被兜底成 no-store，永久缓存失效 | 资产走 `/assets/*`（不匹配任何前缀），页面壳仍走 `/admin*`（no-store，符合预期） |
| R6 | scoped CSS 打爆 `_css.py` 的精确选择器匹配 | 全部 CSS 守卫返回空 → 大面积假绿 | 第一阶段禁止 scoped CSS / CSS Modules |
| R7 | 只读根文件系统 + 非 root | dist 无法运行期写入 / 权限拒绝 | 多阶段构建 + `chmod -R a+rX` |
| R8 | 新增依赖（node/npm）进入发布链路 | 候选镜像门禁、CI 时间与体积 | 前端单测独立 job；镜像构建阶段才需要 node |
| R9 | 视觉漂移 | 违反「视觉冻结」硬约束 | CSS 原样搬运 + class 名不变 + 动效只加不改；动效清单先经用户确认 |
| R10 | 分类表单字段名契约 | `parse_channel_form` 解析失败 | JSON → 现有表单结构的适配层，不动业务层 |
| R11 | `?v=` 与文件名 hash 两套版本化并存 | 缓存失效混乱 | 壳 HTML 继续走 `static_rev.apply()`；Vite 产物只靠文件名 hash；产物扫描测试覆盖 |
| R12 | TS 7 / vue-router 5 / pinia 4 生态兼容 | 构建或类型检查失败 | 先 pin 保守版本（TS 5.9），验证后再升级 |

---

## 4. 动效清单（待用户确认）

> 依据 skill：`SKILL.md` 场景判断表 + `references/motions.md`（295 条总索引）+ 各分类库正文 + `references/foundations.md` 通用规则 + `references/anti-cheap.md` 自检清单。
> **本节为「待确认项」：按 SKILL.md 要求，动效清单需用户确认后才写代码。**

### 4.1 动效令牌扩展（追加，不改现有值）

现有 `tokens.css` 已有：`--dur-fast: 150ms`、`--dur-slow: 250ms`、`--ease-out: cubic-bezier(.22,.61,.36,1)`、`--ease-inout: cubic-bezier(.4,0,.2,1)`，以及全局 `prefers-reduced-motion` 规则（`tokens.css:288-295`）。

需**追加**（不动现有值，避免视觉/交互漂移）：

| 新令牌 | 建议值 | 依据 |
|---|---|---|
| `--dur-panel` | `400ms` | foundations：中等面板 300–450ms |
| `--dur-page` | `550ms` | foundations：整页转场 450–600ms |
| `--ease-in` | `cubic-bezier(.4,0,1,1)` | foundations：退场 ease-in |
| `--spring` | `cubic-bezier(.34,1.56,.64,1)` | foundations：轻微回弹（超调 ≤8%） |
| `--stagger` | `40ms` | foundations：一组元素间隔 30–60ms |

差异说明：foundations 的进场曲线是 `cubic-bezier(0,0,.2,1)`，与现有 `--ease-out`（`.22,.61,.36,1`）不同；**以现有令牌为准**（视觉冻结优先），新动效复用 `--ease-out`。

**⚠️ 已知冲突（决策项 D3）**：`tokens.css` 的 reduced-motion 规则把动画时长压到 `.01ms`（等同关闭），比 skill 要求的「150ms 以内淡入淡出」更严格。默认**保持现状**（更保守、不改既有行为）。

### 4.2 逐界面动效清单（73 行）

> 每行格式：**目标界面/元素 → 选中的动效条目（编号 · 名称）→ 关键参数 → 为什么**。
> 「级别」列：✅ 必做（不改观感或属性能修正）／🟡 推荐（改手感，需确认）／⚪ 可选（新增元素或大改，需单独确认）／⛔ 不采纳（附理由，见 §4.3）。
> 参数一律引用 §4.1 的令牌；**禁止新增色值、字号、圆角、z-index、断点与 `!important`**（守卫测试会红）。

#### 4.2.0 现状动效基线（视觉冻结：默认保留，不升级参数）

| 元素 | 现状 | 位置 |
|---|---|---|
| 图片卡加载占位 | `shimmer 1.5s infinite`（background-position 循环） | `gallery.css:117-119` |
| 通用骨架 | `ui-shimmer 1.5s infinite`（translateX 100%） | `ui.css:391-393` |
| Toast | 进场 `ui-pop-in` 150ms（translateY 8px + scale .98），退场 opacity 300ms，停留 3000ms | `ui.css:329-358`、`gallery.js:25` |
| 弹窗 | 遮罩 fade 150ms + 卡片 pop 160ms（**无缩放回弹、无背景模糊 8px**） | `ui.css:475-477` |
| 灯箱 | `lbIn` 150ms **仅 opacity**；触摸滑动切图；键盘 ←/→/Esc/空格/F | `gallery.css:187-191`、`gallery.js:332-340` |
| 登录错误 | `ui-shake` 250ms ±5px | `auth.css:11`、`:45`、`:72` |
| 进度条 | `transition: width .4s ease`（**违反「只动 transform/opacity」**） | `admin.css:1300`、`:1397` |
| 任务条纹 / 加载转圈 | `job-stripes .6s linear infinite` / `spin .8s linear infinite`（循环纹理，skill 允许 linear） | `admin.css:1402`、`:159-165` |
| 高亮闪烁 | `flashHighlight 1.6s ease` | `admin.css:818-820` |
| 图库页面背景 | `page-backdrop` opacity 700ms + scale 1.035（正好在 700ms 上限） | `gallery.css:5` |
| 按钮/表单/标签 | `transition: background/border-color/transform var(--dur-fast) var(--ease-out)` | 各 css |

#### 4.2.1 采纳清单

**A. 全站通用**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| A1 | 全站按钮与可点击元素 | foundations §6 反馈（无编号） | 按下 scale 0.97 / 60ms，松开 150ms；hover 1.02 / 200ms | 现状只有颜色过渡、**无按下态**，触屏点击无反馈；这是 skill 的最低要求 | ✅ |
| A2 | 顶栏 3 项 + 侧栏 9 项的当前项 | foundations 双向曲线（无编号） | 颜色/背景 200ms `--ease-inout`，**无位移** | 11 水滴导航明确禁用「电脑网页顶部导航、Tab 超过 5 个」；侧栏是列表不是 Tab | ✅ |
| A3 | Toast（`#toastBox` / `.ui-toast`） | 57 顶部消息横幅（**只取规则，不改位置**） | 保留进场 150ms / 退场 300ms / 停留 3000ms；补「连续多条原地滚动更新、不叠一堆」 | 现状已有 Toast；57 的价值是「不压暗页面、可暂停、不叠横幅」，位置改为顶部会动布局 | 🟡 |
| A4 | 统一弹窗 `.ui-dialog-*`（确认/危险/输入） | **96 确认对话框** | 遮罩淡入 200ms + 背景 blur 8px；卡片 scale 0.8→1，`cubic-bezier(.34,1.56,.64,1)`，260ms；关闭 scale 0.9 + 淡出 + 模糊解除 | 现状 150/160ms 且**无缩放无模糊**，正是 96 列出的坑（「display 啪一下出现」）；危险操作确认需要分量 | 🟡 |
| A5 | 收藏星（`.fav-btn` / `.lightbox-fav`） | **219 星标收藏** | 缩到 0.74 倍、旋转 -24°、填充 0.24s 渐变、spring 回弹；取消反向 + 三条星芒 0.34s 放大到 1.35 倍淡出 | 现状只有 opacity 过渡；收藏是全站最高频的「轻反馈」动作 | 🟡 |
| A6 | 复制按钮（API 管理页 `data-copy`） | **40 复制变勾** | 图标切换 250ms、对勾描边 300ms、对勾 0.6→1 弹入、宽度 200ms、停留 2s 自动换回；真写剪贴板，失败给错误态 | 现状复制后**无任何反馈**；40 的要点是「反馈在按钮本身、不弹提示框」 | 🟡 |
| A7 | 进度条 `.job-bar` / `.hbar-fill` / `.junk-progress` | foundations 性能规则（无编号） | `transition: width .4s ease` → `transform: scaleX()` + `transform-origin: left`，时长不变 | 现状动 `width` 触发重排；改 transform 视觉等效、纯性能修正 | ✅ |
| A8 | 任务条纹 / 加载转圈 | 保留现状 | `job-stripes .6s linear`、`spin .8s linear` | 循环纹理类允许 linear（foundations 明确豁免）；视觉冻结 | ✅ |
| A9 | 断网提示（**新增元素**） | **56 断网提示** | 横幅滑入 300ms；恢复变绿 250ms；停约 1s 后 300ms 收起；已加载内容保留、未加载图保持灰占位 | 控制台是长驻页面，断网常见且现状**完全没有提示**；不用报警红 | ⚪ |

**B. 门户 `/`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| B1 | Bento 卡片（首屏以下） | **32 依次浮现** | 露出 15% 触发、位移 40px、淡入 300ms ease-out、上浮 500ms 弹簧、同行间隔 70ms、播完 `unobserve`；**首屏直接显示** | 门户是入口页，卡片需要层次；32 明确「首屏内容直接显示、不重播」 | ⚪ |
| B2 | 会话状态徽章 | foundations 淡入（无编号） | 200ms 淡入 | **不采纳 95 统计数字入场**：95 明确禁用「值为 0 或很小、用户反复进出的页面」，门户徽章正是这种值 | ⛔→✅ |

**C. 图库 `/gallery`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| C1 | 图片卡加载占位 | **15 骨架屏扫光** | 周期 1.5s（现状已合规）、峰值白色透明度 ≤0.12、**一页只有一道共用光带**（`background-attachment: fixed` 或统一屏幕坐标） | 现状每块各自闪；15 要求「共用一道光」，收敛后更克制且省性能 | 🟡 |
| C2 | 图片到位 | **16 模糊到清晰** | 占位 blur(20px) + scale 1.15；原图 opacity 0→1 300ms；blur 20→0 与 scale 1.04→1 500ms `cubic-bezier(.2,.7,.3,1)`；图片框用 `aspect-ratio` 提前占位 | 图库是全站图片最密集处，现状「loading → 直接显示」无过渡；16 保证加载前后布局一像素不跳 | 🟡 |
| C3 | 加载更多（IntersectionObserver + `#loadMoreBtn`） | **17 加载更多** | 预加载距离约 1 屏；状态区固定 64px；新卡片从下方 24px 滑入、450ms `cubic-bezier(.2,.75,.25,1)`、每张错开 50ms；末页「没有更多了」、失败「点击重试」 | 现状新卡片直接插入；⚠️ `#loadMoreBtn` 的 `id` 被守卫测试钉死（必须唯一存在），动效不能改 DOM 契约 | 🟡 |
| C4 | 灯箱打开 | **69 点开放大**（FLIP） | 展开 450–550ms ease-in-out；遮罩 0→0.9 同步；圆角从小图圆角插值到 0；下拖时遮罩随距离变浅，短拖回全屏、长拖回原格并保留网格滚动位置 | 现状只有 150ms opacity，图片「凭空出现在屏幕中间」正是 69 的坑。⚠️ 会触及 `test_ui_redesign_layout` 的灯箱断言 | ⚪ |
| C5 | 灯箱切图 | **72 多图左右滑** | 跟手 1:1；翻页阈值 25–35% 屏宽；翻页/弹回 300–400ms ease-out | 现状已有 touch 滑动切图（`gallery.js:332`），只补参数与回弹 | ⚪ |
| C6 | 灯箱下滑关闭 | **71 下滑关闭** | 跟手 1:1；关闭阈值 35–45% 屏高；弹回 350–450ms 弹簧；关闭后淡出 250ms | 71 的禁用条件是「图片下方有纵向可滚动内容」——灯箱是全屏固定层，不触发 | ⚪ |
| C7 | 选择模式底部操作栏 `.sel-bar` | **216 长按多选**（**仅触屏**） | 长按 0.4s、行浮起 1.02、勾选圈 30px 相邻错开 0.02s、勾选弹入 0.30s、底部栏 96px / 0.46s 缓出 | 桌面端现状走顶栏「选择」按钮（保持不变）；216 只补触屏长按入口。⚠️ 216 禁用「行本身带左滑删除/拖拽排序」，图库卡片两者都没有 | ⚪ |
| C8 | 批量删除后的列表补位 | **217 批量塌陷** | 错开 0.07s、单行 0.42s ease-in-out、内容左滑 16px、操作栏下滑 92px、删除按钮先压到 0.91 | ⚠️ **不采纳 26 碎沙删除**（明确禁用「批量删除几十条、删除后需立刻可操作」）。⚠️ 217 禁用「删除后要换一整套内容」，需先确认瀑布流重排策略 | 🟡 |
| C9 | 删除后的撤销 | **59 撤销提示条**（**新增元素**） | 行收起 280ms、提示条弹入 300ms 带轻微回弹、倒计时线 4000ms、恢复展开 300ms、提示条收起 200ms | 图库删除走回收站（`_recycle_gallery_images`），**可恢复**，59 的「不可撤销就别给撤销按钮」不触发 | ⚪ |
| C10 | 筛选/排序切换后的重排 | **76 结果排序切换** | 位置过渡 450–600ms ease-in-out、移动中抬起 1.02 + 阴影加深、到位 150ms 落回；排序文字 150ms 淡入淡出 | 单页 `page_size` 默认 30 条，低于 76 的 50 条上限；瀑布流重排需 FLIP。**首屏加载与翻页不走此动效** | 🟡 |
| C11 | 筛选面板 | **75 筛选面板滑出**（**仅 ≤760px**） | 滑入 350–450ms `cubic-bezier(.34,1.3,.64,1)`、背景压暗 300ms、滑块跟手 1:1、松手吸附 200ms | 75 明确禁用「电脑端大屏（侧边栏常驻）」→ 桌面端只做 200ms 展开/收起，触屏才滑出 | 🟡 |
| C12 | 搜索结果区 | **55 搜索结果加载**（**只取结果区部分**） | 结果区先出同形状骨架、骨架淡出 300ms + 结果每条错开 50ms / 单条 300ms | ⚠️ **不采纳自动搜索**：现状是回车触发（`gallery.js:21`），加 300ms 防抖自动搜会改变交互语义 | 🟡 |
| C13 | 空状态 `.grid-empty` | foundations 淡入（无编号） | 300ms 淡入 | **不采纳 63 空状态引导**：63 明确禁用「搜索无结果、加载失败」，图库空态正是筛选无结果（已有「清除筛选」按钮） | ⛔→✅ |
| C14 | 标签编辑弹窗 `.tag-modal` | **96 确认对话框**（参数复用） | 遮罩 200ms + blur、卡片 scale 0.8→1 弹性 260ms、关闭 0.9 + 淡出 | 现状是 `display:none → .open` 硬切（`gallery.css:231`），正是 96 的坑 | 🟡 |
| C15 | 回到顶部 `.back-top` | **257 再点回顶** | 越过一屏出现；回顶约 520ms（按实际偏移计算，不用定时器模拟）；出现/消失 150ms 淡入淡出 | 257 的禁用条件是「重按当前项已绑定刷新」，`.back-top` 是独立按钮，无冲突 | ⚪ |
| C16 | 图片加载失败重试 | 保留现状 `recoverImage` | 指数退避 + `/api/gallery/media` 刷新签名 URL | **不采纳 53 加载失败重试**：53 明确禁用「局部小组件失败（只在组件里显示小重试图标）」。现状重试链还是「签名 15 分钟过期」的关键恢复路径，不能动 | ⛔ |
| C17 | 分类/标签横向标签栏 | 保留现状 | 150ms 颜色过渡 | **不采纳 14 毛毛虫标签**：14 禁用「标签超过 5 个或文字很长」，图库分类 tab 数量不定且可能很多 | ⛔ |

**D. TG 登录 `/tg/login`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| D1 | 二维码占位 `.qr-skeleton`（200×200） | **15 骨架屏扫光** | 周期 1.5s、峰值 0.12、一道共用光 | 现状是空框（`auth.css:34`），等待二维码时画面完全静止 | 🟡 |
| D2 | 登录方式切换 `.tab`（二维码 / 手机号） | **82 登录方式切换** | 整体 300ms ease-in-out、横移 40–60px、高度用 FLIP 或 `grid-template-rows`、旧内容前 60% 淡出 / 新内容后 65% 淡入、**共用字段不清空** | 82 禁用「只有一种登录方式」，此处恰有两种；现状是硬切 | 🟡 |
| D3 | 登录错误提示 | **23 输错摇头**（**保留现状参数**） | 现状 `ui-shake` 250ms ±5px（`auth.css:11`）；只补「动作 + 颜色 + 文字」三重提示、`role="alert"`、`aria-invalid` | skill 23 的参数是 400ms、±10/±6/±3 递减；**视觉冻结优先，不升级幅度与时长** | ✅ |
| D4 | 两步验证密码显示 | **83 密码小眼睛** | 眨眼 250ms、每字符翻转 160ms、间隔 40ms、等宽字体避免宽度跳动、`aria-label` + `aria-pressed` | 83 禁用「密码超过 20 位」，2FA 密码通常不长 | ⚪ |
| D5 | 提交登录按钮 | **04 提交按钮三连变**（**只取前半段**） | 按下后禁用 + 按钮内转圈；**不做**收缩成圆/变绿画勾/恢复三连变 | 04 禁用「多步流程的下一步」——TG 登录是 QR→等待→成功的多步流程，三连变会与流程状态打架 | 🟡 |

**E. 控制台登录 `/admin/login`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| E1 | 登录卡片 | foundations 进场（无编号） | 300ms 淡入 + 上移 8px | **不采纳 126 卡片变整页 / 反面清单第 81 条**：那条要求「登录弹窗从触发它的按钮位置长出来」，而控制台登录是独立页面、没有触发按钮 | ⛔→✅ |
| E2 | 错误提示 `.error.show` | **23**（保留现状） | 同 D3 | 同 D3 | ✅ |
| E3 | 429 锁定倒计时 | foundations 数字翻动（无编号） | 整位翻动 220ms（不做连续滚动） | **不采纳 92 金额平滑滚动**：92 明确禁用「需要用户立刻读准的数字（验证码、单号）」，倒计时属同类 | ⛔→✅ |

**F. 控制台外壳 + 运行概览 `/admin`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| F1 | 控制台 9 页之间的切换 | foundations 整页转场（无编号） | 450ms 淡入 + 8px 上移（`--dur-page`），方向一致 | **不采纳 128 返回视差**：128 明确禁用「平级切换」，控制台 9 页正是平级 | ⛔→✅ |
| F2 | 概览指标卡 `[data-metric]`（15s 轮询刷新） | **92 金额平滑滚动** | 0.8–1.2s easeOutCubic、取整后格式化、滚动中保持千分位 | 92 禁用「值变化很小且频繁（如实时股价）」——概览 15s 一次，不属此列；现状是 `textContent` 直接赋值（92 的坑） | 🟡 |
| F3 | 后台任务进度 `.job-progress` | **148 进度环填充**（条形用 A7 的 scaleX） | `stroke-dasharray` 从旧值插值到新值（**不能先清零**）、0.62s `cubic-bezier(.42,0,.58,1)`、数字滚动 + 4px 模糊淡入、完成时 1→1.08→1 约 300ms | 现状 `transition: width .4s ease`；完成无反馈（反面清单第 86 条） | ✅ |
| F4 | 最近错误 / 事件 / 频道健康列表 | foundations 淡入（无编号） | 新条目 300ms 淡入 | **不采纳 32 依次浮现**：32 明确禁用「需要立刻看清的内容（表格、搜索结果）」，错误列表属此列 | ⛔→✅ |
| F5 | GPU 重试按钮 `data-gpu-retry` | **04 提交按钮三连变** | 收缩 300ms ease-in-out → 变绿描边画勾 350ms → 停留约 1s 恢复；失败按 23 节奏、幅度递减、约 400ms | 单次动作 + 等结果 + 结果有去向，符合 04 的适用条件 | 🟡 |
| F6 | 频道选择器 `.picker-*` | **97 下拉操作菜单**（**仅短列表**） | 展开 180ms、scale 0.85→1 + 淡入、`transform-origin` 右上角、菜单项间隔 8ms 淡入 + 上移 6px | 97 禁用「操作项超过 7、8 条」——频道可能很多，超出时改 220ms 淡入 + 滚动 | 🟡 |

**G. 图库统计 `/admin/stats`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| G1 | 分类横向条 `.hbar-fill` | **28 柱子长出来** | 刻度淡入 300ms、单根 450–550ms（`scaleY`，origin 底部）、错开 80ms、超调 6%、数字与柱子同步滚动；**只播一次**，刷新走 31 | ⚠️ 28 禁用「柱子超过 20 根、实时刷新的监控图、报表打印/导出截图」→ 分类数 >20 时改「整体一起长 + 遮罩扫开」 | 🟡 |
| G2 | 趋势迷你线 `.spark-line` / `.spark-dot` | foundations 淡入（无编号） | 500ms 淡入 | **不采纳 29 折线画出来**：29 明确禁用「迷你走势线」，`.spark-*` 正是迷你走势线 | ⛔→✅ |
| G3 | 周期切换（周/月） | **31 切换变形** | 同一 key 对应同一根柱子、过渡 500ms 弹簧回弹约 5%、错开 25ms、刻度与 KPI 数字 500–600ms ease-out | 31 的价值是「不清空重画」；⚠️ 31 禁用「前后两组数据完全不相关、上百根柱子」 | 🟡 |
| G4 | 统计数字 | **92 金额平滑滚动** | 同 F2 | 统计页数字是结果值，需要「先快后慢、精确停在目标值」 | 🟡 |
| G5 | 空图表 `.chart-empty` | foundations 淡入（无编号） | 300ms 淡入 | **不采纳 63**：空图表是「暂无数据」，不是「去添加第一条」 | ⛔→✅ |

**H. 分类配置 `/admin/categories`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| H1 | 新增分类行（`<template id="category-row-tpl">`） | **221 行内插入** | 撑开 0.54s 带轻回弹、行高 70px、光标 1.5px / 3Hz 闪、勾选框 0.55→1 弹入、下方按钮同步让位、行底色转淡成功色 | 221 禁用「一次加很多条（批量导入）」，此处是逐条加。⚠️ 必须保留 `name_{i}` / `rule_*_{i}` / `count` 字段名契约（`admin.py:21-108 parse_channel_form`） | 🟡 |
| H2 | 删除分类行 | **217 批量塌陷**（单行） | 单行 0.42s ease-in-out、内容左滑 16px、下方行平滑上移补位 | **不采纳 08 左滑删除**：08 明确禁用「电脑网页为主（改 hover 删除图标）」，控制台是桌面端 | 🟡 |
| H3 | 保存按钮 | **04 提交按钮三连变** | 同 F5；失败时出错的输入框同步标红 | 保存是多字段表单，失败必须就地标红（不能只弹提示） | 🟡 |
| H4 | 必填校验 | **21 实时打勾**（**只取 blur 校验**） | blur 立即校验；对勾描边 350ms、边框变色 200ms、错误提示从上方 6px 滑下 + 淡入 220ms、收起 180ms；`aria-invalid` + `aria-describedby` + `aria-live="polite"` | 21 禁用「无对错的自由文本」——分类名/规则是自由文本，因此**不做实时打勾，只做 blur 必填校验** | 🟡 |
| H5 | 恢复备份 | **96 确认对话框** | 同 A4 | 恢复配置是危险操作，必须二次确认（现状是表单直接提交） | ✅ |

**I. AI 分类 `/admin/ai-classify`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| I1 | 三页签 `.ai-tabs`（overview / labels / validation） | **14 毛毛虫标签** | 吸附弹簧约 350ms、过冲 ≤8%；毛毛虫前沿在前 60% 进度走完、后沿从 37% 进度开始追；标签文字颜色随进度渐变；点标签路径与手滑一致 | 3 个页签、文字短、内容同页已渲染（不重新加载）——14 的三个禁用条件（>5 个、文字很长、切换要重新加载）都不触发 | 🟡 |
| I2 | 人工验证进度 `#ai-validation` | **86 环形进度 + 数字滚动** | SVG `stroke-dashoffset` 过渡、真实进度跟随数据；完成时 1→1.08→1 约 300ms + 勾选图标 250ms 回弹 | 86 禁用「进度频繁反复升降、需同时展示多个分类占比」——验证集生成是单调进度，成立。⚠️ 现状是 HTML 片段替换，依赖 §2.6 的 JSON 化 | 🟡 |
| I3 | 复核样本卡片 | foundations 淡入（无编号） | 300ms 淡入 | **不采纳 32**：复核要立刻看清 | ⛔→✅ |
| I4 | 校准曲线（现状服务端 SVG） | **29 折线画出来** | 画线约 1.2s ease-out、填充 clip-path 跟笔尖、终点呼吸圆点周期 1.4s（放大 ≤1.25）、按住吸附拖动看数、气泡 120ms | 改前端绘制后才可加；⚠️ 29 禁用「数据点少于 5 个」→ 点数不足时改 500ms 淡入 | ⚪ |
| I5 | 逐标签指标表 `.ai-label-table` | 不加动效 | — | 表格要立刻看清（32 明确禁用）；避免为炫而动 | ✅ |
| I6 | 标签删除 | **96** + **217** | 同 A4 / H2 | 删除标签不可撤销，需确认 + 平滑补位 | 🟡 |

**J. 图库检测 `/admin/junk`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| J1 | 扫描进度 `.junk-progress` | **148 进度环填充**（条形用 A7） | 同 F3；完成时一次性弹性反馈 | 现状 `transition: width .4s ease` 且完成无反馈 | ✅ |
| J2 | 疑似卡片（**仅新加载批次**） | **32 依次浮现** | 露出 15%、位移 40px、淡入 300ms、同行间隔 70ms、播完 `unobserve`；**首屏直接显示** | 32 禁用「需要立刻看清的内容」→ 只对「下一批新加载」播，且不重播 | 🟡 |
| J3 | 批量删除后补位 | **217 批量塌陷** | 错开 0.07s、单行 0.42s、操作栏下滑 92px | ⚠️ **不采纳 26 碎沙**（禁用批量几十条） | 🟡 |
| J4 | 删除日志 | 不加动效 | — | 日志要立刻看清 | ✅ |
| J5 | 扫描 / 停止按钮 | **04**（只取「禁用 + 按钮内转圈」） | 同 D5 | 扫描是长任务、停止是即时操作，都不适合三连变 | 🟡 |

**K. 相似审核 `/admin/similar`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| K1 | 并排对比图 | foundations 交叉淡入（无编号） | 300ms 交叉淡入 | **不采纳 72 多图左右滑**：72 明确禁用「需要同时对比查看（网格平铺）」，相似审核正是并排对比 | ⛔→✅ |
| K2 | 决策按钮（保留 / 回收 / 恢复 / 彻底删除） | **04** + **96** | 彻底删除（`purge` / `purge-all`）必须走 96 确认；其余用按钮内反馈 | 彻底删除不可撤销，现状靠前端 `uiConfirm`；危险操作需要分量 | ✅ |
| K3 | 决策后卡片移除 | **217 批量塌陷** | 同 J3 | 保持「不留空洞」 | 🟡 |
| K4 | 列表加载 | **15 骨架屏扫光** | 骨架与真实内容同形同位、共用一道光、1.5s、峰值 0.12 | 现状加载时是 `.grid-empty` 文案，结构未知时不该用骨架——需先确认列表结构稳定 | 🟡 |

**L. 回收站 `/admin/trash`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| L1 | 列表加载（`limit` / `offset` / `has_more`） | **17 加载更多**（**保留分页器**） | 状态区固定 64px、新卡片从下方 24px 滑入 450ms、错开 50ms | ⚠️ 17 禁用「要精确定位/跳页/看总数的场景（用分页器）」——回收站有 `total` / `total_bytes`，用户会看总数，**必须保留分页器**，只加过渡 | 🟡 |
| L2 | 彻底删除 / 全部清空 | **96 确认对话框**（+ **244 滑动确认** 可选） | 96 同 A4；244：滑块 52 / 轨道 64、吸附阈值约末端 3%（8px）、松手回弹 0.34s 带过冲、锁死后轨道变实心 + 箭头换勾 + 扩散涟漪 | 244 禁用「可撤销的操作、高频重复操作」——彻底删除不可撤销，成立。⚠️ **不采纳 06 长按确认**：06 禁用「批量操作」，清空全部属批量 | ✅（96）／⚪（244） |
| L3 | 恢复操作 | 不加撤销条 | — | 恢复本身就是撤销删除，再给撤销条会绕晕用户；59 也禁用「已生效的操作」 | ⛔ |

**M. API 管理 `/admin/api` + 数据导出 `/admin/export`**

| # | 目标界面 / 元素 | 条目 | 关键参数 | 为什么 | 级别 |
|---|---|---|---|---|---|
| M1 | 复制密钥 `data-copy` | **40 复制变勾** | 同 A6 | 密钥复制是高频且需要确认的动作 | 🟡 |
| M2 | 导出按钮（CSV / JSON 下载） | **42 顶部进度条** | 冲到 30% 约 250ms、之后指数减速逼近 90%、冲线 200ms、淡出 300ms；等待时原页面保留不动 | 42 禁用「加载 <300ms、能预知版面结构的首次加载」——导出耗时不定且不预知结果形态，成立 | ⚪ |
| M3 | 导出清单表 `.export-table` | 不加动效 | — | 表格要立刻看清 | ✅ |

#### 4.2.2 与硬约束的冲突点（确认前必须知道）

1. **C4 灯箱 FLIP** 会触及 `tests/test_ui_redesign_layout.py` 的灯箱手势与加载顺序断言，必须同批改测试。
2. **A4 / C14 弹窗升级**会把现状 150/160ms 改成 200/260ms + 缩放回弹 + 背景模糊——属**交互手感**变化，不是静态视觉变化，但仍是「观感」的一部分，需明确确认。
3. **所有新增动效 CSS 只能用现有令牌**：不得新增色值（`test_ui_admin_css_tokens`）、字号（`test_ui_font_tokens`）、圆角（`test_ui_radius_tokens`）、z-index（`test_ui_zindex`）、断点（`test_ui_breakpoints`，只有 640/760/1100）、`!important`（`test_ui_no_important`）。
4. **`prefers-reduced-motion`**：`tokens.css:288-295` 已全局把动画压到 `.01ms`（等同关闭），比 skill 要求的「150ms 以内淡入淡出」更严格 → 默认保持现状（决策 D3）。
5. **A7 进度条改 `scaleX`** 需确认不破坏 `.job-bar` / `.hbar-fill` 的圆角与溢出裁剪（`transform` 不改变布局盒，圆角可能被拉伸）。
6. **新增元素**（A9 断网横幅、C9 撤销条、L2 滑动确认、M2 顶部进度条）会改变界面构成，需单独确认，不属于「只换实现不改观感」。

### 4.3 明确不采纳的条目（防止后续误加）

| 条目 | 不采纳理由（均为条目自带的禁用条件或与硬约束冲突） |
|---|---|
| 11 水滴导航 | 禁用「电脑网页顶部导航、Tab 超过 5 个」 |
| 128 返回视差 | 禁用「平级切换」——控制台 9 页平级 |
| 13 吸顶大标题 / 135 封面视差 / 186 毛玻璃浮层 | 控制台无头图、无大封面；13 另禁用「需频繁上下翻找的表格/表单」 |
| 26 碎沙删除 | 禁用「批量删除几十条、删除后列表需立刻可操作」 |
| 08 左滑删除 | 禁用「电脑网页为主」 |
| 98 长按上下文菜单 / 68 长按浮起 | 禁用「桌面端」 |
| 07 下拉刷新 | 禁用「电脑网页为主的界面、内容很少变化」 |
| 29 折线画出来（用于 `.spark-*`） | 禁用「迷你走势线、数据点少于 5 个」 |
| 63 空状态引导 | 禁用「搜索无结果、加载失败」 |
| 53 加载失败重试 | 禁用「局部小组件失败」；且现状重试链是签名过期的关键恢复路径 |
| 55 搜索结果加载（自动搜索部分） | 会把「回车触发」改成「防抖自动搜」，改变交互语义 |
| 95 统计数字入场 | 禁用「值为 0 或很小、用户反复进出的页面」 |
| 32 依次浮现（表格/错误列表/复核样本/日志） | 禁用「需要立刻看清的内容」 |
| 92 金额平滑滚动（用于倒计时） | 禁用「需要用户立刻读准的数字」 |
| 167 主题切换（圆形扩散） | 与 `ui-theme.js` 在 `<head>` 同步执行防闪白的机制冲突；且视觉冻结优先 |
| 206 空状态形变 | 禁用「错误页或网络失败页」；每段 0.85–1.05s 的慢节奏不适合工具型界面 |
| 15 骨架屏（用于 <300ms 的加载） | 禁用「加载 <300ms」 |
| 42 顶部进度条（用于首屏） | 禁用「能预知版面结构的首次加载」 |
| 72 多图左右滑（用于相似审核） | 禁用「需要同时对比查看」 |
| 06 长按确认（用于清空全部） | 禁用「批量操作」 |

### 4.4 anti-cheap 自检（验收时逐条过）

完整清单见 `references/anti-cheap.md`（87 条勾选项 + 26 条反面条目）。与本项目直接相关的检查项与判定：

| 检查项 | 本项目判定 |
|---|---|
| 没有 linear 曲线、没有硬切 | 🟡 现状有 3 处硬切（`.tag-modal`、弹窗无缩放、灯箱仅 opacity）；循环纹理（`spin`/`job-stripes`/`shimmer`）的 linear 属允许 |
| 一组元素依次出现、不同时蹦出 | 🟡 现状列表/卡片全部同时出现 → 靠 C3 / J2 / B1 补 |
| 打开与关闭路径一致 | 🟡 现状弹窗/灯箱关闭直接消失 → 靠 A4 / C4 补 |
| 没有超过 700ms 的动效 | ✅ `page-backdrop` 正好 700ms，未超 |
| 可点击元素有按下态 | ❌ 现状无 → A1 必做 |
| 已处理 `prefers-reduced-motion` | ✅ `tokens.css:288-295` 全局覆盖 |
| 只动 transform / opacity | ❌ 现状 2 处 `transition: width` → A7 必做 |
| 大面积模糊 ≤ blur(24px) | ✅ 现状最大 `blur(24px)`（灯箱），未超 |
| 骨架与真实内容同形、到货分块错开 | 🟡 现状图片卡有 shimmer，但无「到货错开浮现」→ C1 / C2 |
| 图片框提前固定宽高比、布局不跳 | 🟡 现状有 `correctRatio()` 事后修正 → C2 用 `aspect-ratio` 前置 |
| 加载更多提前预加载、有「没有更多了」与失败重试 | 🟡 现状有 IntersectionObserver，末页/失败文案需确认 → C3 |
| 图表入场按阅读顺序、数字跟着滚 | ❌ 现状图表直接渲染 → G1 / G3 |
| 图表切换不清空重画 | ❌ 现状切换是整块重绘 → G3（31） |
| 错误就近出现、动作+颜色+文字、不用 alert | 🟡 现状 `notify()` 失败时回落 `uiAlert`（弹窗）→ 需确认是否改为就近提示 |
| 不用 placeholder 当标签 | ✅ 现状用真 `<label>`（`views/shell.py:161-188`） |
| 校验不是一打字就报红 | ✅ 现状无实时校验；H4 只加 blur 校验 |
| 弹出层可点遮罩 / Esc / 关闭按钮关闭 | ✅ 现状 Esc 已支持（`gallery.js:182`、`:340`） |
| 通知不用系统弹框、不压暗整页 | 🟡 Toast 已存在；但 `notify()` 回落 `uiAlert` 是弹窗 → 需确认 |
| 撤销看得见时间 | ⚪ C9 新增后才成立 |
| 断网不吓人 | ⚪ A9 新增后才成立 |
| 阶段勾要等走完、100% 有一次性弹性反馈 | ❌ 现状进度完成无反馈 → F3 / J1 |
| 图标切换是路径变形不是替换 | 🟡 主题按钮/收藏星现状是直接替换 → A5（219） |
| 手机点击区域 ≥ 44×44px | ✅ 现状主要控件 42–44px（`.lightbox-close` 44px、输入 44px）；`42px` 的按钮需复核 |
| 深色不用纯黑、强调色只有 1 个 | ✅ 靛夜 2.0 已满足（`--bg-base:#0e1024`，强调色 `--accent`） |

---

## 5. 待用户确认的开放决策

| # | 决策 | 推荐默认 | 影响 |
|---|---|---|---|
| D1 | 依赖版本：`vue-router 5` / `pinia 4` / `typescript 7` vs 保守版 | **先 pin 保守版**（vue-router 4、pinia 3、TS 5.9），验证通过再升级 | 生态兼容与类型检查稳定性 |
| D2 | 页面门禁：双壳（服务端区分登录/应用壳）vs 单壳（前端判登录态） | **双壳** | 守卫测试改动量、未登录用户是否下载控制台 bundle |
| D3 | `prefers-reduced-motion` 是否改为「150ms 淡入淡出」 | **保持现状（等同关闭）** | 与 skill 条款的严格度差异 |
| D4 | 动效清单是否全量采纳（§4.2，73 行） | **先只做 ✅ 必做项（约 14 条）**，🟡 推荐项（35 条）逐条勾选，⚪ 可选（12 条）默认不做 | 交互手感；✅ 项不改观感或属性能修正 |
| D5 | 是否在迁移期保留旧页面做灰度（按路由开关切换新旧实现） | **不保留**（每批直接替换 + 可回滚镜像） | 回滚成本 vs 双份维护成本 |
| D6 | CSS 是否在后续批次组件化（scoped/SFC） | **暂不组件化** | 组件化会打爆 `_css.py` 系守卫，需同批迁移 |
| D7 | 登录/登出是否 JSON 化 | **保留表单 POST + 303** | 保留 429 锁定、Cookie 与守卫语义 |
| D8 | 是否允许新增界面元素（撤销条 / 断网横幅 / 顶部进度条 / 滑动确认） | **默认不做**（§4.2 中全部标 ⚪） | 「只换实现不改观感」的保守口径；新增元素会改变界面构成 |
| D9 | JSON 化方式：新造 `/admin/api/*` 路径 vs 现有端点加 `X-Requested-With: fetch` 双模 | **双模**（复用 junk 已有的 header 约定） | 守卫测试改动量；避免维护两套 URL |
| D10 | dist 落地路径 | **`/app/dist`**（放在 `app` 包之外） | 放 `app/` 内会被 `test_ui_inline_style.py` 扫描误伤；代价是要补 `Dockerfile` 的 `chmod` |

---

## 6. 验收标准（可观察）

1. 13 条页面路由 URL 不变；未登录访问控制台页面返回 200 + 登录壳，无会话 Cookie、无业务数据、`Cache-Control: private, no-store`。
2. 全站响应 CSP 头与现状逐字一致；`dist` 产物扫描无内联 `<script>`、无 `on*=`、无 `<style>`。
3. 控制台 9 页 + 图库 + 门户 + 两个登录页 + 相似审核 + 回收站功能等价（含筛选、选择模式、灯箱、批量操作、轮询、无限滚动、签名图片恢复）。
4. 导航语义不变：顶栏 3 项、最长前缀命中、顶栏唯一 `aria-current`、静态页侧栏 `is-context`。
5. 视觉零漂移：颜色/字体/密度/圆角/间距/断点/层级全部来自 `tokens.css`；CSS 文件原样搬运，class 名不变。
6. 写操作鉴权不变：Cookie + `csrf` 表单字段（图库侧另加 `X-Requested-With` + 同源 Origin）；只发 CSRF 头仍被拒。
7. 守卫测试同批演进完成，无「假绿」遗留；`test_ci_collection_floor` 收集数下限同步调整。
8. 镜像可构建并运行：只读根文件系统、非 root、`cap_drop: ALL` 下前端产物可正常加载；`/assets/*` 命中 `immutable`。
9. 动效：仅在用户确认清单后实现；全部动效 ≤700ms、禁 linear、只动 transform/opacity、尊重 reduced-motion。

---

## 7. 附录：实测基线与证据索引

**本次实测（2026-12-20，只读，未改任何文件）**

| 项 | 结果 |
|---|---|
| **全量测试基线** | `python -m pytest tests -q` → **1111 passed, 5 skipped, 55 subtests passed**（59.65s）。收集数 1116，`test_ci_collection_floor` 下限 950，余量约 166 |
| 核心 5 个守卫测试 | `python -m pytest tests/test_admin_page_routes.py tests/test_admin_asgi_stack.py tests/test_ui_nav_current.py tests/test_ui_redesign_layout.py tests/test_frontend_csp_and_assets.py -q` → **71 passed, 9 subtests passed**（6.59s） |
| UI 相关守卫全集（`tests/test_ui_*.py` + gallery/admin/single-source/build-context 等 40 个文件） | **391 passed, 22 subtests passed**（5.63s） |
| 静态资产路由 | 19 条 `@web_app.get('/xxx.css'\|'/xxx.js')`（`webapi.py:203-298`），非 StaticFiles；`static_rev._ASSETS` 19 项一一对应 |
| Node / npm | `node v22.13.0` / `npm 10.9.2`；npm 源可达，已实测各包最新版本（见 §2.1） |
| 工作树 | `git status` 干净；分支 `main`，HEAD `261d724 refactor: 删除标签规则页并统一管理台组件` |
| 前端规模 | `app/static/` 23 文件 7,204 行；Python 渲染侧约 3,437 行（views 1,645 + admin_web 1,455 + gallery/index/login_html 269 + ui_nav 108） |
| 动效 skill 条目 | `references/motions.md` 共 295 条编号（196 条为空位）；本次逐条提取 88 条候选的参数原文，产出 73 行清单（必做约 14 / 推荐约 35 / 可选约 12 / 明确不采纳 3，另有 10 行是「不采纳某条目、改用淡入或保留现状」），并附 20 条不采纳清单 |

**调研方式**：本次为只读调研，未修改任何现有文件；除主线程阅读外，另派三路并行调研（前端现状与 DOM 契约 / 守卫测试耦合面 / 后端集成点与部署链路 / 动效参数提取），所有结论均带文件行号证据。

**关键证据索引**

- 页面渲染：`admin_web.py:340/384/421/471/500/515/586/607/748/1052/1234/1346`、`webapi.py:1626/1630/1634`
- 外壳与导航：`views/shell.py:114-149`、`ui_nav.py:21-108`
- CSP：`admin_web.py:52-59`、`webapi.py:1641-1649`
- 缓存中间件：`webapi.py:443-484`
- 静态资产与版本化：`webapi.py:188-298`、`static_rev.py:18-90`
- 图片签名：`webapi.py:383-414`
- Service Worker：`app/static/sw.js`、`webapi.py:969-985`
- 令牌：`app/static/tokens.css`（动效令牌 80-84 行、z-index 86-107 行、reduced-motion 288-295 行）
- 部署：`Dockerfile`、`docker-compose.yml`、`.dockerignore`、`.gitignore`、`tests/test_build_context_ignore.py`
- 守卫测试：`tests/test_admin_page_routes.py`、`tests/test_admin_asgi_stack.py`、`tests/test_ui_nav_current.py`、`tests/test_ui_redesign_layout.py`、`tests/test_frontend_csp_and_assets.py`、`tests/_css.py`
- 历史审查（含「测试钉死清单」）：`.zwork/analysis/frontend.md`（2026-11-24，注意早于 2026-12-07 的 UI 重构，结论需以当前代码为准）
- 动效 skill：`.zwork/skills/ui-motion-skill-main/skills/ui-motion/{SKILL.md,references/motions.md,references/foundations.md,references/anti-cheap.md,references/motions/*.md}`
