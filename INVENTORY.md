# 共享组件清单与 M1 决策（ui.css）

> 批次 4 · frontend.md **M1**「ui.css 共享组件层 27 个类零使用，全站仍是两套组件体系」的落地记录；
> §5 同时收 M18-M23/M11/M12 的对拍证据，§7 收本批次收尾三项（M34/L14/L18·L20）。
> 对应 IMPROVEMENT_PLAN.md §6 决策 3（分页迁移 vs 直接删除）。护栏：`tests/test_ui_component_adoption.py`。

## 1. 口径

「已使用」= 类名在 `app/**` 的模板（`.py` / `.html`）与脚本（`.js`）里出现过（`ui.css` 自身除外），
按 `(?<![\w.-])类名(?![\w-])` 精确匹配，所以 `class="ui-card"` 与 `.ui-card:hover` 都算，`card` 不会误配 `ui-card`。

| 时点 | ui.css 定义的 `ui-*` 类 | 已使用 | 零使用 |
| --- | --- | --- | --- |
| `HEAD`（`9f32cb7`，批次 2–4 的改动都还没提交，故这一列同时含批次 2/3 的成果） | 46 | 19 | **27** |
| 当前工作区 | 42 | 29 | **13** |

「27 个零使用」与 frontend.md M1 的证据行逐字对得上。批次 3 把 `ui-skeleton`（M35）、
`ui-load-more*`（图库分页）、`ui-help` + `ui-field-error`（M36）真正用了起来；
本批次的 M1 又接走 `ui-card`、`ui-toast`/`ui-toast-box`、`ui-progress`，并删掉
`ui-modal`/`ui-modal-box`/`ui-modal-title`/`ui-modal-actions`/`ui-brand-sub` 五条死规则。
体积口径受同一文件的多轮改动影响，这里不列字节数。

## 2. §6-3 决策：混合，以「分页迁移（B）」为主

- **B（迁移）**——凡是页面与 ui.css 组件**同义**的重复实现，一律改为「页面挂组件类 + 页面只留差异」：
  toast（图库）、卡片外壳（五页）、进度条（控制台）。
- **A（删除）**——凡是**已被别的机制整体取代**、不可能再被采用的死块，直接删：
  `.ui-modal*` 五条规则 + `@keyframes ui-fade-in`（弹层已统一到 `ui-dialog.js` 的 `.ui-dialog-*`）、
  `.ui-brand-sub`（品牌区只有 mark + name，没有副标题槽位）。
- **不迁（保留元素选择器）**——admin.css 的表单/控件基线。理由见 §3。

## 3. 控件基线为什么不改成 `.ui-input/.ui-field`

M18 已把 admin.css 的控件规则全部锚定成 `:where(form,.ui-form) input:not([type=checkbox])` 这类
「容器锚点 + 元素选择器」，页面级污染为零。把它换成 ui.css 的 `.ui-input/.ui-select/.ui-textarea/.ui-field`
需要给 24 个 `<form>`、81 个 `input/select/textarea`（外加 45 个 `<label>`）逐个加类，换来两个净损失：

1. **漏标即失焦**——元素选择器对新控件天然生效，类名则要靠人记得写；
2. **值不等**——`.ui-input` 是 `padding:0 var(--space-4)` + `--fs-14`，控制台基线是 `padding:10px 11px` +
   继承 13px，迁移会改变全部表单的观感（属设计变更，需机主拍板，见 §6-6）。

因此 `.ui-input/.ui-select/.ui-textarea/.ui-field/.ui-label/.ui-help/.ui-check/.ui-fieldset`
留在 ui.css 作为「非表单容器场景」的可选组件（`ui-dialog.js` 的输入框就是这种场景，
它自带 `.ui-dialog-input`），**当前零使用是有意保留的组件词汇表，不是待清的死代码**。
护栏 `test_ui_control_scoping.py` 保证的是「不会有第二条页面级控件规则」，与本决策不冲突。

## 4. 本批次已收敛清单

| 组件 | 采用位置 | 页面保留的差异（唯一合法重复） |
| --- | --- | --- |
| `.ui-toast-box` / `.ui-toast` | `gallery_html.py`（`#toastBox` + `notify()`） | `.ui-toast-box .ui-toast{max-width:min(420px,calc(100vw - 88px))}` 让开「返回顶部」按钮；`body.sel-mode` 的 156/216px 抬升照旧 |
| `.ui-card` | `index_html.py` ×3、`similar.html` ×3、`trash.html` ×2、`admin_web.py` ×1、`admin.py` ×4（`.stats-card`） | 见 §5 各行 |
| `.ui-progress` / `> i` | `admin.py`（AI 结果条、垃圾图扫描条，JS 选择器同步改 `.ui-progress > i`） | 宽度改由 markup 投 `--pct`，上限走 `.progress-inline{max-width:480px}`（M20） |
| 删除 `.ui-modal*` | — | 弹层统一 `.ui-dialog-mask/-card/-text/-input/-actions` |

**批次 3 已落地、此前未记录的采用**：`ui-skeleton`（similar/trash/QR 首屏骨架，M35）、
`ui-load-more*`（图库分页）、`ui-help` + `ui-field-error`（M36 字段级错误）。

## 5. 实测可见变更（1440×900，同一次浏览器会话，`/old` vs `/new` 孪生台）

对拍方式：`data/preview/shell_pages.py` 把 HEAD 与工作区两套模板 + 两套 CSS 挂在同源
`/old/`、`/new/` 下，runner 用 1440×900 iframe 逐元素取 `getComputedStyle`。

本节提到的三个工具（`shell_pages.py` / `admin_ab.py` / `admin_preview.py`）是一次性审计脚手架，
随批次 4 结束删除（含 `data/preview/` 目录与 10 个预览服务进程）；下表数字是删除前实测的记录，
复现方法是「`git show HEAD:app/…` 与工作区各起一份、同 DOM 比 `getComputedStyle`」，不是现存脚本。

| 元素 | 外壳（padding / border / radius / background / box-shadow） | 变化 |
| --- | --- | --- |
| `index .card` ×3 | 逐项相同（`20px 24px`、`1px solid var(--border)`、16px、`var(--bg-panel)`、`--shadow-2`） | `min-width:auto→0`；transition `.15s→.25s`（组件用 `--dur-slow`）；悬停边框 accent 55%→40%；`.hover-lift` 从「无人定义的类」变成真正生效的 `.ui-card.hover-lift` |
| `.sim-card` ×3、`.trash-card` ×2 | 逐项相同（`22px 24px`、1px、16px、`var(--surface)`、`--shadow-soft`≡`--shadow-2`） | 无（`min-width:0` 原本已写） |
| `admin-login .login-card` | 逐项相同（padding `40px 36px 32px`、`--shadow-3`、blur 仍由页内声明） | `min-width:auto→0` |
| `admin.css .stats-card` ×4 | `16px` / 1px / `--radius-md` / `--surface` / `--shadow` 全部保留 | 无（仅 `border` 交给组件，值同 `--line`≡`--border`） |
| 图库 toast 条目 | — | 字号 13→14px、行高 18.85→21px、padding 10/16→12/16px、高度 41→46px、变体边框混色 30%→35%；容器 `position:fixed / bottom:84px / z-index:1100 / left` **逐字一致** |
| 扫描进度条 | — | 轨道底色 `--line`→`--fill-track`（.10→.07 透明度）、填充由纯 `--primary` 改站点渐变、transition `.4s→.25s`；高度 10px、`border-radius:999px` 不变 |

**M20（内联 style 收敛，`data/preview/admin_ab.py` 8 页孪生台 + `shell_pages.py`）**——
判定口径：`--pct` / `--barh` / `--tint` 与工具类必须复刻被删掉的内联声明的计算值。

| 位置 | 计算值对拍 | 结论 |
| --- | --- | --- |
| 导出页 `.export-table th` ×3 | 554 / 308 / 370 px = 轨道 1232 px 的 45 / 25 / 30% | `nth-child` 列宽 ≡ 原 `<th style="width:…">`；`table-layout:fixed`、数值列右对齐搬进 CSS 后盒子逐字节相同（仅 M19 `.section-head` 带来的 +16px y 位移） |
| `.scroll-x` 包裹层、`.export-actions` | 宽高与 `overflow-x:auto` / `display:flex;gap:14px` 原值一致 | 工具类与组件修饰类等价替换 |
| AI 页 `.ai-label-table th` ×4 | 214 / 618 / 166 / 190 px，与旧版内联列宽一致 | 列宽写成 `.ai-label-editor th:nth-child()`，7 列评估表不受污染（护栏已钉） |
| AI 页标签名单元格 | 单元格 padding `6px → 8px 10px`，内部 `input[name=label_name]` 宽 `202 → 194` px、x `127 → 131` | **有意变更**：M18 作用域化后表格单元格统一走 `.ai-label-table td` 内边距 |
| AI 页 `.rule-actions` / `.flex-full` | margin-top `14px → 12px`；`flex-grow:1 / basis:100%` 与原 `flex:1 1 100%` 相同 | **有意变更**：14px 不在 `--space-*` 阶梯上，回归 12px 基线 |
| AI 页 `.rule-actions.tight` | 计算 margin-top `6px → 8px`（`--space-2`） | 注入对照元素实测（假数据无 `collect` 行，真实实例未渲染） |
| AI 页 `.ai-evaluation` | 两版 margin-top 均 22px | 旧版内联 `margin-top:20px` 本就被 `.task-output{margin-top:22px}` 覆盖——删除的是死声明 |
| AI 页 `.check-label.small`、`.ai-cell-hint` | font-size 12px、color `var(--text-secondary)` 与旧内联一致 | 字号/提示色改走组件修饰类 |
| 统计页 `.hbar-fill` ×7、`.hour-cell i`、`#chart-trend polyline/circle` | 192/100/3/192/102/1024/532 px 与 44px 柱高、291×106 折线包围盒逐项相同 | 数据改由 `--pct`/`--barh` 投递，`stroke`/`fill` 走 `.spark-line`/`.spark-dot` |
| 控制台 `.job-bar i` | 136.344 px（= 30%）两版一致 | admin.js 改 `setProperty('--pct', …)` |
| 垃圾图页 `.ui-progress` | 1144×10 px 与旧 `.prog-bar` 相同 | 外壳见上一行 M1 记录，M20 只换数据投递方式 |
| 标签规则页 `form[style]` → `.inline-form` | 96×21 px、`display:inline` 一致 | — |
| 登录页 `#btnCancelQr` / `#btnCancelPhone` | margin-top 均 8px | `.mt-2` 等价替换 |
| 登录页 `#codeField` | margin-top `18px → 20px`（`--space-5`） | **有意变更**：18px 不在阶梯上 |
| 图库背景行 `.bg-random` / `.bg-pause` | grow/basis/width `1 / 0% / 346` 与 `0 / 46px / 46` px 逐项一致，font-size 16px | `.input-row{gap:var(--space-2)}` 未改 |
| similar / trash tools 行 | margin-top 均 16px、宽 1182 px | `.mt-4` 等价替换 |

**M11/M12（页内脚本外移 + 分类行单一来源，零视觉变更）**——这一步改的是 JS 的**位置**，
不是样式，所以对拍方式是「功能等价 + 像素不变」，跑在 `data/preview/admin_preview.py`（假数据，
`app/static` 原样直出）上逐页点：

| 页面 | 实测 |
| --- | --- |
| 分类配置 | `TGAdmin.addRow()` 克隆 `#category-row-tpl`：新行 13 个 `[name]` 全部重编号为 `_2`、`aria-labelledby=category-title-2`、序号 `#03`（旧 JS 模板写的是 `#00` 且没有 `aria-labelledby`）、焦点落到 `.name-input`、`#count` 2→3；`removeRow()` 经 `uiConfirm` 后回到 2 行并重新编号；`batchToggle(true/false)` 勾 2/0；`toggleShowDisabled()` 隐藏 1 行、按钮文字「显示停用↔隐藏停用」；频道选择器打开（`.picker-panel` + 陷阱）后 Escape 关闭、`body.picker-open` 清除、`#main-content` 的 `inert` 释放 |
| 图库检测 | `#junk-select-all` 由 `addEventListener` 接管（原内联 onclick 删除）：6/6 勾选、按钮 `移入回收站（0）→（6）` 且解除 disabled；扫描条初值由服务端 `data-running="false"` 投递，`.ui-progress > i` 的 `--pct` 仍由 `setProperty` 写；灯箱开→下一张→关：`aria-label`、`.jl-cap`、`alt` 兜底文案逐条正确，关闭后焦点回到 `.junk-check`，`body.style.overflow` 清空、`inert` 释放 |
| 图库统计 | 四张图全部出图，`.hbar-fill` 宽度 192/100/3/192/102/1024/532 px 与趋势折线 291×106——**与上表 M20 那组数字逐字节相同**，证明脚本换文件不改像素 |
| AI 分类 | `#ai-validation` 的 `data-bound="1"`；`#ai-validation` 锚点进入后按 `s` → 走片段请求 → `.validation-feedback.error`（`role="alert"`）落地，`is-loading` / `aria-busy` 均已释放；切页签后快捷键不再响应 |
| 运行概览 / API | 概览点「刷新状态」生成 `.job-bar i` 的 `--pct:30%` 与 `.job-pct` 文本；API 页 `reportValidity()` 把原生气泡镜像进 `#err-api-key` 并置 `aria-invalid`，改对后清空 |
| 全部 8 页 | `<script>` 无 `src` 的个数为 0；`window` 上除 `TGAdmin` 外无新增键（旧 `form`/`dirty`/`PICKER_DATA`/`api`/`running`/`refresh`/`toggleAll`/`buildJunkCard`/`bindAiValidation` 全部消失）；控制台无 JS 报错（仅假图片路径 404） |

护栏新增 `tests/test_ui_admin_js_scope.py`（13 项）：admin.js 单 IIFE 且只出口 `TGAdmin`、
出口集合与 markup 调用集相等、三个页内脚本零顶层声明、`admin.py` 不再出现无 `src` 的
`<script`、`{{` 只允许残留在弹窗参数/正则（≤7 处）、分类行 `<section class="category-row">`
全仓唯一且由 `#category-row-tpl` 提供。`tests/test_admin_page_routes.py` 另加两页级冒烟：
逐页无内联脚本体、页脚本按 `?v=[0-9a-f]{8}` 引用且路由可取到 `immutable` 缓存的 JS。

## 6. 遗留（不属于 M1 已完成范围）

- `.ui-table` / `.ui-table-wrap`：控制台的表格仍是 admin.css 自绘（`.table-wrap`、`.ai-label-table`、
  `.output-table`）。M20 已把列宽/对齐从 markup 搬进 `nth-child` 规则，但整表挂组件仍需连
  colspan 一起改，留给后续页面改版。
- `.hour-cell i` 高度：`{flex:none}` 缺失时，`--barh` 计算值（最大 56px）会被 62px 轨道的
  flex 收缩压到 44px。改动前后行为一致（内联 `height` 同样被压），所以 M20 判定为中性；
  若真要按数据出图，加 `.hour-cell i{flex:none}` 即可，但那是一次可见的视觉变更，未随收敛夹带。
- `admin-stats.js` / `admin-ai.js` 仍用自己的 `fetch` 助手（M11 是等价搬家，不夹带封装迁移）：
  接 `tgFetch` 会同时改 `tests/test_admin.py` 的既有契约，属 M14/M15 的续集，见该文件反面清单。
- `.ui-switch` / `.ui-check` / `.ui-fieldset` / `.ui-card-title` / `.ui-card-sub` / `.ui-hover-lift`：
  组件已就位，等对应页面改版时按「挂组件类 + 留差异」接入。
- **L17（`admin.css` 一次性格式化）本批次不做**：实测 615 行里有 43 行含 ≥3 条规则、114 行残留
  4 空格缩进（从 f-string 抽出时的遗留），重排是纯风格 diff。而本仓约 10 个护栏是直接正则扫
  `admin.css` 源（`test_ui_no_important` / `test_ui_dead_css` / `test_ui_control_scoping` /
  `test_ui_admin_css_tokens` / `test_ui_breakpoints`），格式化与它们正面冲突；仓库当前也没有
  CSS 格式化工具与 CI 门禁，先格式化只会再烂回去。→ 原计划随批次 7 落地 stylelint + 格式化配置 +
  门禁，但批次 7 未引入 stylelint，L17 保持未做。
- L15（模板输出空行）、L16（令牌别名 lint）、L19（统一弹窗 `aria-label` 固定「确认对话框」）、
  M33②③（`render_*` 迁 Jinja2）同样不在本批次范围，理由见 IMPROVEMENT_PLAN.md §15。
- 本表数字可用 §1 的匹配口径复算；复算脚本见本文件历史版本（一次性审计工具，不入库）。

## 7. 批次 4 收尾三项（M34 转义 / L14 压缩 / L18·L20 Service Worker）

这三项不属于「组件清单」，但都改的是**同一批前端交付物的边界**，记在这里免得散进 commit message。

| 项 | 落地 | 护栏 | 复算口径 |
| --- | --- | --- | --- |
| **M34 未转义插值** | `app/admin.py` 属性位置的数据插值全部 `html.escape(…, quote=True)`：`pub_key`（输入框 + 四条 `data-copy` 共用同一份转义值）、`model_path`、概览 `inference_last_fallback`、AI 标签行 `name`/`threshold`、小时柱 `h`、junk 卡片 `rel`/`thumb`；`onclick` 内嵌文案走 `_js_attr()` 两层转义 | `tests/test_ui_admin_escape.py` 16 项（解析器行为对拍 + 源码棘轮 + 棘轮自证 + 双转义反证） | `admin.py` 里「属性位置直接 `.get()`/`str()` 且未转义」的插值数 = 0 |
| **L14 传输压缩（已撤回）** | 批次 4 曾挂 `web_app.add_middleware(GZipMiddleware, minimum_size=1024)`，发布前复核撤下：镜像 pin `fastapi==0.115.12` → starlette 0.46.x，其 `DEFAULT_EXCLUDED_CONTENT_TYPES == ("text/event-stream",)` 且构造参数不接受排除表，1 核容器会去压缩 JPEG/WebP/缩略图。本机 starlette 1.6 的长排除表不能作为依据 | `tests/test_release_readiness.py` 6 项（GZip 接线用 AST 计数、注释不计、合成源码反证扫描器不空跑、`fastapi==0.115.12` pin 一变即要求重核对） | `python -c` AST 扫 `app/webapi.py` 的 `GZipMiddleware` 引用 = 0（重做条件见 IMPROVEMENT_PLAN 批次 7 第 6 项） |
| **L18 + L20（SW）** | 决策：**保留注册、不补离线壳**（图片与 API 全在登录后，缓存外壳只会「壳是旧的、图拿不到」）。`sw.js` 从 `webapi.py::PWA_SW_B64` 外移为 `app/static/sw.js` 明文；路由 `Cache-Control: no-cache` + `Service-Worker-Allowed: /` | `tests/test_web_service_worker.py` 9 项（文件存在且 `node --check`、源码无 `PWA_SW_B64`/`b64decode`、服务字节与磁盘一致、无 `fetch` 监听是有意决策） | `grep -c "addEventListener('fetch'" app/static/sw.js` = 0 |

`sw.js` 的缓存头与 `_serve_static` 的 `immutable` **刻意相反**：SW 注册 URL 固定、不能用内容 hash
做版本，只能靠每次导航重新校验，改动才会生效——这条约束写进路由 docstring 与护栏，防「顺手统一」。

`tests/test_web_service_worker.py` 的三条路由用例在发布前复核（IMPROVEMENT_PLAN §16）里换成了
「uvicorn 线程 + `urllib.request`」：镜像只 pin `fastapi==0.115.12`，`httpx` 在未安装的
`standard` extra 里，顶层 `import httpx` 会让候选镜像门禁直接 `ModuleNotFoundError`。口径与
`test_gallery_http.py` 一致，断言内容（200、字节与磁盘相同、`no-cache`、`Service-Worker-Allowed: /`）不变。

## 8. Phase 3 口径（2026-11-28 · REFACTOR_AND_GPU_PLAN §5）

### 8.1 admin.css 分节格式化

43 行单行多规则压缩残余与历史 4 空格缩进统一为 2 空格多行结构（每条声明一行、声明文本逐字保留），
按地标选择器插入九个分节横幅（Shell / Dashboard Cards / GPU Status / Forms & Categories / Tables /
AI & Validation / Stats Charts / Junk & Lightbox / Responsive）。语义等价以双口径对拍钉住：
格式化前后解析出的「(选择器, 声明多重集合)」逐条相等（唯一刻意差异：`.hour-cell i` 补 `flex:none`，
修复柱高被 flex 压平的历史缺陷，§5.2.2）。假设旧单行写法的护栏全部升级为
`tests/_css.py` 的结构化断言（`iter_rules` / `rules_of` / `media_rules_of`）。

### 8.2 表格基座收敛的评估结论（未采纳）

§5.2.2 建议管理台表格统一采用 ui.css `.ui-table-wrap`/`.ui-table` 基座。评估后**暂不执行**：
ui.css 的 th/td 内边距（`var(--space-3)`）与 admin 既有 `10px 8px` 不同，直接套基座会改像素（违反红线 4）；
逐表覆写又退化成「类名仪式 + 零清理」。且 admin.css 的表格基线来自裸元素规则 `table{}`/`th,td{}`，
被概览页未收敛的表格共用，无法局部摘除。维持现状；原计划待批次 9 拆层时处理，批次 9 现已销账，不再作为待办。

### 8.3 tgFetch 收口

`admin-stats.js` 与 `admin-ai.js` 的自写 fetch 迁入 `window.tgFetch`（admin.js 的状态轮询保持既有三段
文本契约不动）。admin-ai 的片段加载用 `raw: true` 取 HTML、`admin: true` 让 401 统一跳登录页；
`cache:'no-store'` 不再由 fetch 侧传，admin 响应头本身是 no-store。护栏：`test_ui_http_wiring.py`
新增两文件「零裸 fetch + 必用 tgFetch」断言；`test_admin.py` 的 analytics 契约同步换 tgFetch 版本。

### 8.4 GPU 诊断 UI 契约

概览「推理设备」卡三态：`ov-gpu` 主值带型号进 title；`backend 为空且 inference_gpu_available` 显示
「核显 GPU 就绪 · 空闲待机」（消除「尚未加载模型」误判）；回退状态保留既有契约文案
`GPU 回退 %d 次 · CLIP·NudeNet · OCR：CPU`，title 追加最近错误与冷却倒计时，卡片内出现
「重新探测 GPU」按钮（服务端渲染 + admin.js 轮询两侧同步出现/隐藏）。AI 分类页新增各模型实时后端
（`status.inference_models`）与同款重探入口；图库检测页标注「OCR 固定使用 CPU 子进程」；
门户推理行支持空闲待机文案。护栏：`tests/test_gpu_diagnostics_ui.py` 12 项。概览副文中的 `CLIP·NudeNet` 是现行 UI 契约，不表示 320n 走 GPU；逐模型口径以 `status.inference_models` 为准，`320n.onnx` 固定走 onnxruntime CPU。

### 8.5 auth.css 双 scope

TG 登录页（`body.tg-auth`）与控制台登录页（`body.admin-login`）共用 `auth.css`：两页逐字相同的规则
（box-sizing、@keyframes ui-shake、品牌光晕背景）共享一份，`.brand`/`.field`/h1/输入高度等原值不同的
规则按页面 scope，零视觉变化；两页页内 `<style>` 均摘除，占位符（`__ERROR__` 等）不动。

## 9. 靛夜 2.0 UI 布局重构口径（2026-11-29 · R1-R4）

- **R1 管理台外壳**：`.ui-subtabs` 横栏退役，管理台统一 `.ui-admin-layout`（`.ui-sidebar` 分组侧边栏 +
  弹性主区）；分组与 10 个管理页入口只在 `app/ui_nav.py.ADMIN_NAV_GROUPS` 定义一次（含相似审核）；
  静态页以 `<!--UI_ADMIN_SIDEBAR-->` 占位由 admin_web 注入（携会话 CSRF）。tokens 的
  `--shell-subtabs-h` 语义翻转为「折叠横栏高度」（桌面 0 / ≤1100 44 / ≤760 0），
  全部 `var(--shell-h)` 吸顶偏移断点间自动跟随；新增 `--sidebar-w: 224px`。
- **R2 图库沉浸式**：吸顶簇 4 层 → 2 层（首行 = sr-only 标题 + 分类条 + 右侧工具群；
  次行 = 筛选面板/激活筛选/标签栏按需展开）；`.gallery-frame` 去框；灯箱深邃磨砂 +
  顶部元信息条（`#lightboxMeta`/`#lightboxOpen`）+ 移动端触摸滑动切图（>50px 且
  横向>纵向 1.5 倍）+ 胶囊控制坞；选择坞未激活收为右下角「☑ 批量管理」胶囊。
- **R3 门户与控制台**：门户状态三线收敛 Hero 胶囊条、heroStats 只留最近入库、访客横幅
  带登录 CTA、主入口 3 列 Bento、快捷 3×2 说明卡；概览三层 KPI（主卡 4 槽含双联 /
  `.metric-meter` 内存磁盘计量条 --pct / 次要 5 格）+ 快捷操作两组胶囊；分类卡头并入
  启用开关；AI 复核 `.ai-review-master` 左 55/右 45 分栏；junk 三操作卡 3 列网格。
- **R4 审核台与登录**：`review.css` 重写去重（.info-note/#message/button:disabled 各一份）；
  对比图 360px（移动 220px）、建议保留项 keep 高亮、回收卡 4:3 缩略区 + 剩余天数角标；
  双登录统一 420px 卡 + 44px 徽标 + TG 页悬浮主题钮与底部双返回链接（.nav-links 条移除）。
- 护栏：新增 `tests/test_ui_redesign_layout.py` 13 项；`--pct` 数据变量口径 3→5；
  `.mt-4` 工具类随相似头部瘦身删除（UTILITIES 表同步）。
