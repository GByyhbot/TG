# 控制台 Vue 重构契约（批次 2~6，2026-12-22）

> 本文件是 `app/admin_web.py` 重构时的实现契约；配合 `docs/frontend-refactor-plan.md`（总体方案）使用。
> 目标：控制台 9 页 + 两个登录页全部由 `frontend/` 的 Vue 3 应用接管；服务端只留认证门禁 + 安全头 + JSON API + 页面壳。
> 动效遵循 `.workbuddy/skills/ui-motion`（v0.72.0，2026-12-22 已从 `.zwork` 同步）。

## 1. 路由与门禁（服务端）

| URL | 登录前 | 登录后 |
|---|---|---|
| `/admin`、`/admin/stats`、`/admin/categories`、`/admin/ai-classify`、`/admin/junk`、`/admin/similar`、`/admin/trash`、`/admin/api`、`/admin/export` | 200 + `admin.html`（登录壳：`data-auth="anonymous"`，无业务数据、无会话 Cookie、`Cache-Control: private, no-store`） | 200 + `admin.html`（应用壳：`data-auth="session"`）；SPA 取 `/admin/api/*` 自行跳转 |
| `/admin/login` | 200 + `admin.html`（登录壳） | 303 → `/admin`（保留旧语义） |
| `/tg/login` | 200 + `tg-login.html`（`tg-login` 入口） | 200（页面公开；数据接口 `/api/tg/*` 403 时前端显示「需管理员登录」） |
| `/assets/*` | Vite 产物，`immutable`，缺失真 404 | 同 |
| `/ui-theme.js` | 保留在 `app/static`（主题唯一来源），`static_rev` 版本化 | 同 |

- 页面壳由 `app/admin_web.py` 的 `_admin_login_shell()` / `_admin_app_shell()`（经 `_read_shell(_ADMIN_SHELL)`）返回：读 `FRONTEND_DIST_DIR/admin.html`（`/admin*` 九页与登录页共用同一份壳，按认证态改写 `data-auth`），`/tg/login` 读 `tg-login.html`；**不在 HTML 里注入业务数据或 CSRF**（CSRF 走 `/admin/session` JSON）；缺失产物 → 503（与公开页一致）。
- `admin.html` 的 `<head>` 与 `portal.html` 同口径：`<script src="/ui-theme.js">` 在样式表之前（`tests/test_frontend_dist.py` 钉住）。
- 旧 `similar.html` / `trash.html` / `views/*.py` / `admin-tabs.js` / `admin-stats.js` / `admin-junk.js` / `admin-ai.js` / `admin.js` / `trash.js` / `similar.js` / `admin.css` / `review.css` / `auth.css` 源码在 `frontend/src/styles` 原样复用（视觉冻结），旧文件在批次 6 删除。

## 2. JSON API（全部复用既有 URL，双模：`X-Requested-With: fetch` 或 `Accept: application/json`）

| 方法 | URL | 请求 | 响应（JSON） |
|---|---|---|---|
| GET | `/admin/session` | — | `{authenticated, version, csrf}`（未登录 401 `{error:"需要登录"}`） |
| GET | `/api/status` | — | 快照原样（已有） |
| GET | `/admin/api/backups` | — | `{backups: [文件名…]}`（新增） |
| GET | `/admin/api/dashboard` | — | `{status, backups, csrf}`（概览页一次取齐） |
| GET | `/admin/api/channels` | — | `{channels: [{name,category,enabled,sources,download}], backups, counts: {分类: 数量}}` |
| POST | `/admin/save` | 表单字段 `csrf`、`count`、`name_i`、`category_i`、`enabled_i`、`sources_i`、`rule_*_i` | `{ok, message}` / 400 `{ok:false, error}` |
| POST | `/admin/action` | `csrf`、`action`、`from?` | `{ok, message}` |
| POST | `/admin/tasks/cancel` | `csrf`、`label` | `{ok, message}` |
| POST | `/admin/restore` | `csrf`、`backup` | `{ok, message}` |
| POST | `/admin/gpu/retry` | `csrf` | `{ok, gpu}` |
| POST | `/admin/api-key` | `csrf`、`api_key` | `{ok}` |
| GET | `/admin/api/public-key` | — | `{api_key, enabled}`（新增，密钥只给已登录会话） |
| GET | `/admin/api/export` | — | `{categories:[{category,count,bytes}], total, total_bytes}` |
| GET | `/admin/api/cleanup` | — | `{cleanup}` |
| POST | `/admin/cleanup` | `csrf`、`enabled`、`interval_hours`、`keep_days`、`min_size_mb`、`max_width` | `{ok, cleanup}` |
| POST | `/admin/cleanup/run` | `csrf` | `{ok}` |
| GET | `/admin/api/ai-classify` | `label?`, `after?` | `{cfg, status: ai_result, validation, item, label, evaluation, metrics24, redis, inference_backend, inference_models, message?}` |
| POST | `/admin/ai-classify/save` | `csrf` + 表单字段（`enabled`、`keywords`、`model_enabled`、`model_max_tags`、`label_name[]`…） | `{ok, warns, message}` |
| POST | `/admin/ai-classify/test` | `csrf`、`image_id` | `{ok, result}` |
| POST | `/admin/ai-classify/review` | `csrf`、`label`、`filter_label`、`image_id`、`expected` | `{ok, validation, item, label, message}` |
| POST | `/admin/ai-classify/validation/generate`、`/reset`、`/evaluate`、`/apply-thresholds` | `csrf`（+ `label`/`force`） | `{ok, message}` / `{ok, validation, item, label}` |
| POST | `/admin/ai-classify/validation/review`、`/admin/ai-label/delete` | 同旧字段 | `{ok}` |
| GET | `/admin/junk/list` | — | 原 JSON（已有）+ `cleanup`、`similar_scan`、`counts`、`log_total` |
| GET | `/admin/api/junk` | — | `{list: <同 /admin/junk/list>, cleanup, similar_scan}`（新增，首屏一次取齐；保留 `/admin/junk/list` 供轮询） |
| POST | `/admin/junk/scan`、`/stop`、`/complete` | `csrf`（+ `ids`） | `{ok}` |
| POST | `/admin/junk/delete` | `csrf`、`ids` | `{ok, deleted}` |
| POST | `/admin/library/action` | `csrf`、`action` | `{ok}` |
| GET | `/admin/similar/list` | — | 原 JSON（已有） |
| POST | `/admin/similar/decide` | `csrf`、`action`、`ids` | 原 JSON（已有） |
| GET | `/admin/trash/list` | `limit?`、`offset?` | 原 JSON（已有） |
| GET | `/admin/csrf` | — | `{csrf}`（已有） |

约定：
- 写操作一律 `application/x-www-form-urlencoded`，`csrf` 放表单字段（`_check_csrf` 只读字段）；
- 错误响应：`{ok:false, error:"中文提示"}` + 4xx（400 业务/校验，401 未登录，403 CSRF/跨源，413 过大）；
- 未登录的 JSON 请求：`/api/status` 401（已有）；其余 `/admin/*` JSON 请求 401 `{error:"需要登录"}`（旧代码返回 200 登录页的语义只保留给「页面 GET」）；
- 所有 303 旧路径原样保留：表单 POST（无 JSON 信号）仍返回 303 重定向。

## 3. 前端结构（frontend/src）

```
admin-main.ts                   入口：路由 / pinia / 全局弹窗 toast
pages/AdminLogin.vue            /admin/login（登录卡片 + 429 倒计时）
pages/TgLogin.vue               /tg/login（二维码 / 手机号）
pages/PortalPage.vue            既有（批次 1）
pages/GalleryPage.vue           既有（批次 1）
layouts/AdminLayout.vue         顶栏 + 分组侧边栏 + <main id="main-content">
pages/admin/*.vue               9 个控制台页面
components/admin/*.vue          SubmitButton / CountUp / CopyButton / OfflineBanner /
                                ChannelPicker / AiValidation / AiCalibrationChart / JunkLightbox …
components/ui/UiConfirm.vue     弹窗（升级为 skill 96 动效：遮罩 blur + 弹性缩放）
components/ui/UiToast.vue       轻提示（保留）
api/http.ts                     同源 fetch（已有；新增 buildForm / parseError）
api/admin.ts                    本文档 §2 的端点封装
stores/session.ts               csrf / 版本 / 登录态
router/index.ts                 13 条路由（/、/gallery、/tg/login、/admin/login、9 个 /admin/*）
```

## 4. 动效清单（按 `.workbuddy/skills/ui-motion` 规则，只做清单内条目）

| 条目 | 落地位置 | 参数 |
|---|---|---|
| 96 确认对话框 | `UiConfirm.vue` + `admin.css` 尾部追加 | 遮罩 200ms 淡入 + backdrop blur 8px；卡片 scale 0.8→1 `cubic-bezier(.34,1.56,.64,1)` 260ms；关闭 scale .9 + 淡出 |
| 04 提交按钮三连变 | `SubmitButton.vue`（保存分类 / 保存 AI 配置 / 保存密钥 / GPU 重探） | 收缩 300ms ease-in-out → 转圈 → 成功变绿 + 对勾 350ms → 停留 1s 恢复；失败红色 + 摇头 400ms（幅度递减） |
| 40 复制变勾 | `CopyButton.vue` | 图标缩淡 250ms → 对勾 0.6→1 描边 300ms；文字上滚换「已复制」；宽度 200ms；停留 2s |
| 219 星标收藏 | `ImageCard.vue`（图库）+ 灯箱收藏按钮 | 缩 0.74、旋转 -24°、spring 回弹；取消反向 + 三条星芒 0.34s |
| 15 骨架屏扫光 | 相似审核 / 回收站 / AI 验证区首屏骨架（`ui-skeleton`） | 共用一道光、1.5s、`aria-hidden` |
| 17 加载更多 | 回收站续页新卡片 | 下方 24px 滑入 450ms `cubic-bezier(.2,.75,.25,1)`，错开 50ms |
| 217 批量塌陷 / 221 行内插入 | 分类行删除/新增、垃圾图删除、相似卡片移除 | 0.42s ease-in-out + 错开 0.07s；插入 0.54s 轻回弹 |
| 148 进度环填充 / 31 切换变形 / 28 柱子长出来 | 概览任务进度环、统计页图表、小时分布 | 见 plan §4.2 F3/G1/G3 |
| 92 金额平滑滚动 | `CountUp.vue`（概览 KPI、统计数字） | 0.8–1.2s easeOutCubic，千分位，结束时精确停住 |
| 14 毛毛虫标签 | `AiTabs.vue`（AI 分类三页签） | 下划线 350ms spring，文字颜色随进度渐变 |
| 56 断网提示 | `OfflineBanner.vue`（全局 `navigator.onLine`） | 顶部横幅滑入 300ms，恢复变绿 250ms 后收起 |
| 82 登录方式切换 / 23 输错摇头 / 83 密码小眼睛 | `TgLogin.vue`、`AdminLogin.vue` | 见 plan §4.2 D 段 |
| 无障碍 | 所有动效遵守 `prefers-reduced-motion`（tokens.css 全局规则，无需额外写） | — |

## 5. 测试与守卫迁移

- 旧守卫（`tests/test_ui_*.py` 等 46 个）在本批同批演进：保留后端安全契约（CSP/Cookie/CSRF/401/403/429）与设计令牌守卫；HTML 锚点改到 dist 产物与 Vue 组件源码；删除只针对旧模板字符串的断言（不再「假绿」）。
- 新增 `tests/test_frontend_admin_api.py`：JSON API 的鉴权 / CSRF / 双模 / 关键业务路径（stub server + 真实 uvicorn 线程）。
- 前端新增 vitest：store / router / 关键组件（SubmitButton、CountUp、CopyButton、AiTabs 等）。

## 6. 决策记录（对应 plan §5）

- D1：pin `vue-router 4.6` / `pinia 4.1` / `typescript 5.9`（实测可用）。
- D2：双壳（服务端返回 `data-auth` 壳；业务数据 JSON）。
- D3：reduced-motion 保持 tokens.css 现状。
- D4：动效按 §4 清单实现 ✅/🟡 项，⚪ 新增元素（撤销条/顶部进度条/滑动确认）不做。
- D5：不保留旧页面灰度。
- D6：不做 scoped CSS；新增动效 CSS 集中追加在 `frontend/src/styles/admin.css` 末尾并遵守全部令牌守卫。
- D7：登录/登出保留表单 POST + 303；SPA 登录用 fetch 跟随 303 并以 `/admin/session` 判定。
- D9：双模（复用 URL + header 分流）。
- D10：dist 仍在 `/app/dist`。
