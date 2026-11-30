# TG Image Ingestor 全面完善方案

- **分析日期**：2026-11-24 · **代码基线**：HEAD `9f32cb7`（2026-11-22）· 测试基线：`python -m unittest discover -s tests -q` → **280 项通过（3 项 Windows 环境性跳过）**（本机隔离 venv 实跑）· **2026-11-25 快照 460 项通过（共收集 463，3 项 Windows 环境性跳过）**（见 §12-§14）· **最新候选 1128 项，输出 `Ran 1128 tests in 44.387s` / `OK (skipped=2)`**（2026-11-29 发布回写，见 docs/OPERATIONS.md）
- **方法**：三路独立深读（后端核心 26 模块 / 前端全部页面与静态资源 / 测试·运维·仓库卫生）→ 全部「高」级发现由主审逐条人工复核 → 汇总为本方案。与 2026-09-29、2026-11-06、2026-11-08 三轮已实施项**不重复**（见 PROJECT_ANALYSIS.md §8-10）。
- **证据全文**：[docs/review/2026-11-24/backend.md](docs/review/2026-11-24/backend.md)（69 条：高 8/中 32/低 29 + 拆分蓝图）、[frontend.md](docs/review/2026-11-24/frontend.md)（63 条：高 7/中 36/低 20 + 对比度实算表 + 测试钉死契约清单）、[ops.md](docs/review/2026-11-24/ops.md)（测试/文档/运维/仓库四域 36 条编号发现 + 大量「核对一致」项）。本方案所有编号（H-x/M-x/L-x/T-x/D-x/O-x）均指向对应报告，附文件:行号。

---

## 0. 核验说明（先读）

主审对子代理报告的**全部「高」级发现**做了独立复核，结果：

| 发现 | 结论 | 核验方式 |
| --- | --- | --- |
| 限速 `_RATE_BUCKETS` UnboundLocalError（后端 H-01） | ✅ 实锤 | AST（函数内 587 行赋值、无 `global`）+ 隔离最小复现；影响 `/api/image`、`/api/random`、`/api/wallpaper` 三条路由**每次请求必 500** |
| `api_categories` 引用未定义 `hidden`（后端 H-02） | ✅ 实锤 | AST：`hidden` 仅在 `_tag_counts`(414-446) 局部赋值；`api_categories`(457-489) 无定义，库中有任一标签图即 500 |
| TG 掉线时 `age_hours` 崩溃（后端 H-03） | ✅ 实锤 | 读码 main.py:1857-1882：仅在线上分支赋值 |
| 登录失败计数误伤（后端 H-05） | ✅ 实锤 | 读码 admin_web.py:179-197：任何无凭证请求（含轮询）都计一次失败 |
| `/healthz` 冻结缓存（后端 H-08） | ✅ 实锤 | 读码 admin.py:2465-2469：`_health()` 不检查缓存年龄 |
| 分类页工具条被吸顶壳层遮挡（前端 H4） | ✅ 实锤 | 层叠核验：`.toolbar{top:8px;z-index:5}`（admin.css:56）低于 `.ui-topbar{top:0;z-index:60}`（56px）+ `.ui-subtabs{top:56px;z-index:50}`（admin.css:535）——滚动后整条不可见 |
| 浅色主题主按钮对比度（前端 H2） | ✅ 属实 | tokens.css:192 存在 `--btn-primary-text:#ffffff` 覆盖（渐变末端 1.81:1） |
| **前端 H1「API 示例 HTML 损坏」** | ❌ **证伪剔除** | 原始字节核验：4 行的 `</code>`/`<button`/`</button>` 完整且顺序正确——是审查工具对密钥打码吞掉 `</code><button` 造成的视觉误判。已在归档报告标注，**勿实施** |
| sequential_updates 队头阻塞（后端 M-01） | ✅ 属实 | 代码默认、config.example.yaml、config.yaml 三处均为 `true` |

其余「中/低」发现均附了行号级证据，抽查未见方向性错误；个别推断类（后端 H-04 EBUSY、M-10 band 召回率、M-18 懒缩略图峰值）在方案中标注为「待容器内验证」。

### 0.1 委派工作对账（收尾时补充）

本方案由三路委派审查（后端核心 / 前端 UI / 测试·运维·仓库）汇总而成：**三路全部完成且回执可用，无失败、中断或空回执**。但各子路自报了未覆盖范围，如实列如下：

- **分工接缝（已闭合，无遗漏）**：admin.py 的渲染半区（约 L125-2016）后端路只抽查了转义与数据流，该区域的完整 UI/布局/转义审查由前端路承担（M33/M34 等即出自前端路）；botproxy.py 归运维路（O-03、T-02），gallery_html.py 归前端路。两路拼合后无未派发模块。
- **浏览器级视觉实测未做**（前端路自报）：布局结论来自 CSS 层叠/定位推导，H4/M3/M5/M7 等几何类条目已在 §5 列为待三档实测项。
- **依赖 CVE 联网核对未做**（运维路自报，无漏洞库可用）：仅盘点版本，不断言存在已知漏洞，已转为批次 7 的 pip-audit CI 建议（见 §5 新增行）。→ 2026-11-26 随批次 7 · T-09 落成 CI 的 `audit` 作业（见 §26）；本机不可验证、首轮结果未回写。
- **release.sh 在真实 Docker 环境的行为未验证**（运维路自报：现有测试用假 docker 且 Windows 跳过）：发布链路的最终验证只能在 NAS 上做发布演练（见 §5 新增行）。
- **auth.py（60 行）无逐行深度审查**：其鉴权主体逻辑（common.py 会话派生、admin_web.py CSRF/锁定/限速）已由后端 M-09/L-07 与运维路覆盖，残余风险低。
- **主审复核边界**：全部「高」级发现逐条实锤/证伪；「中/低」级仅抽查，未逐条复算行号。

## 1. 总体结论

项目工程质量仍处于准专业水准（事务边界、路径校验、发布回滚、文档纪律都在位），但 **2026-11-21/22 两轮快速迭代引入了 3 处「本地 280 项测试全绿、线上必挂」的确定性崩溃**——根因是现有测试对 webapi 公开路由与断线路径的覆盖为零。当前主要矛盾按优先级：

1. **线上正坏着**：`/api/random`、`/api/wallpaper`（登录页/门户背景的免鉴权接口）、`/api/image` 每请求 500（限速函数每次抛 UnboundLocalError）；`/api/categories` 在有任何标签图时 500；TG 掉线期间全部管理页状态报 `status_error`——恰是最需要看状态的时刻。
2. **可用性暗坑**：管理台 handler 同步阻塞 webapi 事件循环（快照未命中时最长 60s）；登录误锁（会话过期后开着的管理页标签 ≈75s 内把 IP 锁 5 分钟，**输对密码也被拒**）；`/healthz` 永远返回首次快照（主循环死锁 Docker 也不重启）；`config.yaml` 单文件 bind mount 上 `os.replace` 疑似 EBUSY（管理台「保存并应用」与失效频道自动清除可能在线上全部失败，需一行命令验证）——**后续证实**：失败在更早一步的临时文件创建，`errno=30 EROFS`；已改目录挂载修复（§19/§20）。
3. **UI 设计系统只建了一半**：tokens.css/ui.css 底座良好（令牌齐、护栏测试在位），但 ui.css 的 27 个组件类**全站零使用**（≈290 行死代码），admin.css 仍是 440 行历史层 + 27 处 `!important` + 27 处硬编码颜色的旧体系；6 个对比度不达标项、10 套断点、3 套内容宽度、2 套主题切换 id、7 份主题切换实现。
4. **测试与安全盲区**：10 个模块零测试（含 botproxy——fail-open 问题正因无测试而未被发现）；webapi 27/30、admin_web ~40/55 路由无测试；无 CI/lint/类型检查；容器以 root 运行、无 cap_drop；botproxy 无 token 时对全网卡 fail-open；SSH 发布无主机密钥校验。
5. **架构债到期**：main.py 3,582 行（100 个函数）/ admin.py 2,521 行 / db.py 1,811 行持续增长，2026-11-06 起的「后续拆分」一再顺延；已出现「AST 抽取函数再 exec」这种只为绕过模块不可导入而写的测试。**2026-11-26 复核**：main.py 3,740 行 / 99 个函数、admin.py 2,229 行 / 78 个、db.py 1,943 行 / 78 个——admin 因批次 5 的收口变薄，db 仍在长；exec 型测试从「新出现的怪事」变成有棘轮盯着的存量欠债（14 → 11，§28）。

## 2. 发现全景

| 领域 | 高 | 中 | 低 | 明细 |
| --- | --- | --- | --- | --- |
| 后端核心 | 8 | 32 | 29 | backend.md（另含 main.py 15 组 / admin.py 5 组拆分蓝图） |
| 前端 UI（剔除 1 误报） | 6 | 36 | 20 | frontend.md（含 WCAG 对比度实算表、测试钉死契约清单） |
| 测试/文档/运维/仓库 | 4 | 13 | 19 | ops.md |

**合计约 180 条有效发现。** 三份报告每条均含：严重度 · 文件:行号 · 原文证据 · 问题 · 具体改法。

---

## 3. 实施路线图（十个批次，按依赖与风险排序）

每批独立提交、独立验证；批次 0-1 是「止血与可用性」，2-4 是 UI 专项（用户点名重点），5-6 后端与安全，7-8 测试与文档，9 架构演进。总量估算约 15-20 个工作日。

### 批次 0 · 线上止血（0.5 天，5 个 1-3 行修复 + 5 条回归测试）🔥 ✅ 2026-11-24 完成（实施记录见 §11）

| # | 改法 | 依据 |
| --- | --- | --- |
| 1 | `webapi.py:587` `_rate_limit` 加 `global _RATE_BUCKETS`（或改原地 pop） | 后端 H-01；恢复 /api/image、/api/random、/api/wallpaper |
| 2 | `webapi.py:481` 前加 `hidden = _hidden_gallery_tags()`（或让 `_tag_counts` 一并返回） | 后端 H-02 |
| 3 | `main.py:1857` 循环前初始化 `age_hours = None`，掉线分支显式置 None | 后端 H-03 |
| 4 | `admin_web.py:195` 删除 `_require_auth` 内的 `_record_auth_failure`，失败计数只在 `admin_login_submit` 密码错误时记 | 后端 H-05 |
| 5 | `admin.py:2465` `_health()` 加 `time.monotonic() - cached["ts"] <= 60` 判断，超龄探活主循环失败返回 503 | 后端 H-08 |
| 6 | 补 5 条回归测试：连续两次调 `_rate_limit`；`_tag_counts` 非空时 `/api/categories`；mock `CLIENT.is_connected()=False` + 一条 channel_health 后 `admin_status_snapshot`；带过期 cookie 连续 GET `/admin` 5 次后 POST 正确密码应 303；`_health` 缓存过期后重算 | 三类「本地全绿线上必挂」的病灶就是路由级测试为零 |

**验证**：全量 unittest ≥286（280+新增）；`curl /api/random?api_key=...` 与 `/api/wallpaper` 返回 200/302。

### 批次 1 · 可用性与事件循环解堵（1-2 天）✅ 已完成（H-04 于 2026-11-26 收口；实施记录见 §11、§19-§20）

1. ~~**H-04 EBUSY 验证（先做，一行）**~~ **已完成并修复（2026-11-26）**：挂载点确认存在，但失败点是 **EROFS** 而非 EBUSY（见 §19）；机主选定目录挂载方案，compose 已改 `./config:/app/config:rw` + `TG_CONFIG=/app/config/config.yaml`，`_write_config` 不动（见 §20）。原方案里的 `./conf` 目录名与 `admin.py:2117-2124` 行号均已过时。
2. **H-06 ✅ 已完成**：落盘阶段改为 `_resolve_library_path()` + `asyncio.to_thread`，跨 bind mount 的 move 与原子替换在线程池执行，不再阻塞主循环；未引入原方案设想的 `_persist_file()`（现行实现见 `app/main.py:629-637`、`:982-1026`）。
3. **H-07**：admin_web 全部同步等待主循环的 handler（`_run_async` → `future.result(60)`）改普通 `def`（FastAPI 自动进线程池）或 `to_thread`；`api_status` 等 40+ 处（admin_web.py:409-414 等）。同理修 L-04（`_status_cache` 无锁并发穿透）。
4. **M-01**：`sequential_updates` 默认 `false`（config.example.yaml + main.py:209 + 线上 config.yaml 三处）——当前一个频道大图下载阻塞所有频道消息派发，`PROCESS_SLOTS` 并发形同虚设。**行为变更，见 §6 决策 2。**
5. **M-02**：`main.py:1092` `CHANNEL_BY_ID` 先建新 map 再原子整体替换，消除重检/保存配置窗口内新消息静默丢弃。
6. **M-07**：登录/表单体先查 `Content-Length`（>128KB 直接 413）再流式读取——当前未登录攻击者 POST 大 body 可把 1GiB 容器打 OOM。
7. **webapi 同步查询全部 `to_thread`**：`/api/gallery`（M-05）、`/api/image`、`_random_by_tag`（M-06，同时改 `ORDER BY RANDOM() LIMIT n`）、JSON 导出（M-08，改 StreamingResponse）、`/api/stats/analytics` 与 `/api/gallery/meta`（M-29）、`/admin/junk/list` 轮询（M-17，DB 权威路径不再整份解析 junk_scan.json）、`today_count` 同步 Redis（M-16）。

**验证**：全量测试；浏览器实测管理台多页并发滚动时缩略图不卡顿；`/admin/export/json` 大库导出期间 `/api/gallery` 响应正常。

### 批次 2 · UI 视觉基础整备（1-2 天）🎨 ✅ 2026-11-25 完成（实施记录见 §12）

用户点名重点。这一批把「设计系统的地基」补完，为批次 3-4 铺路；全部改动可被护栏测试锁定。

1. **对比度修复（6 项）**：
   - H2：删除 tokens.css:192 的 `--btn-primary-text:#ffffff`（浅色沿用深色文字，全站主按钮 6.3-10.4:1 达标）；
   - H3：浅色语义色换深档：`--success:#047857`、`--danger:#be123c`、`--warning:#92400e`、`--info:#0369a1`；新增 `--accent-text:#4f46e5` 供文字/链接（填充/边框仍用 `--accent`），`.foot a/.card-status/.eyebrow/.ui-chip/.sim-progress/.trash-remain` 等改引；
   - H6：深色 `--text-weak:#868cb8`，浅色 `--text-weak` 并入 `--text-sub`（放弃第三层级）；9/10px 字号全部升 11/12px；
   - 护栏：`test_ui_refactor.py` 加「解析 tokens.css hex 复算对比度 ≥4.5」。
2. **字号令牌（M8）**：tokens 增 `--fs-11/18/28`；映射表 9/10→11、12.5→12、13.5/15→14、17/18→18、23/24→24、27→28；三套单位（px/rem/em）统一 px；新增 `test_ui_font_tokens.py`（仿现有圆角护栏）。
3. **断点收敛（M9）**：全站统一三档 **640 / 760 / 1100**（719→760、720→760、560/600/660→640、800/860→760、900→1100）；ui.css 头部注释同步；新增 `test_ui_breakpoints.py`。
4. **z-index 层级表（M24）**：tokens 定义 `--z-sticky:60/--z-subtabs:50/--z-dock:90/--z-modal:1000/--z-toast:1100/--z-skip:130`；ui.css 顶部写完整层级注释；`.tag-modal` 从 80 升为 `--z-modal`（当前 < 选择栏 90，短屏弹窗被操作栏盖住）；新增 `test_ui_zindex.py` 扫裸数字。
5. **safe-area（M6）**：tokens 定义 `--safe-b/--safe-r`；图库 sel-bar/lightbox-bottom/toast/back-top、junk 灯箱关闭钮 6 处 `bottom/right` 加 `calc(x + var(--safe-b))`；3 处 viewport meta 加 `, viewport-fit=cover`。
6. **静态资源版本机制（M2）**：新增 `app/static_rev.py` 按内容 sha256 前 8 位生成版本；替换三轨版本号（admin.py 常量、7 处硬编码 `ui.css?v=`、similar/trash 硬编码 admin.css 版本）；静态路由统一 `Cache-Control: public, max-age=31536000, immutable`；`ui-dialog.js` 5 处无版本 → 带 hash（同步改 test_ui_dialog_and_selection.py:126 的精确断言为正则）。
7. **主题切换统一（M10）**：admin-theme.js 升级为全站 `ui-theme.js`（初始化、切换、aria-pressed、`prefers-color-scheme` 变化监听、同步 meta theme-color）；消灭 7 份实现、2 套 id。
8. **品牌一致性（M31）**：manifest 与图标从旧「暗金」黑底金字改为靛夜渐变；theme-color 双值（dark `#0e1024` / light `#eef0fa`）；管理页补 theme-color。
9. **内容宽度令牌（L20）**：`--w-wide:2400px/--w-content:1280px/--w-portal:1120px` 三处改引变量。

### 批次 3 · UI 布局与交互缺陷修复（2-3 天）🖱️ ✅ 2026-11-25 完成（实施记录见 §13-§14）

按页面逐条销账（每条均已给出具体 CSS/HTML 改法，见 frontend.md）：

**布局缺陷（遮挡/截断/重叠）**
- H4：分类页工具条 → `top:calc(顶栏 56px + 页签 44px + 8px)` 走壳层高度变量，z 升 40；≤760px 改 static。更彻底：把「保存并应用」迁到底部固定操作坞（复用 similar 页 `.sim-actionbar` 模式）。
- H5：skip-link 统一 ui.css 单一定义、z 用 `--z-skip`（控制台 5 页 + 门户当前被顶栏遮住，键盘用户第一站不可见）。
- M3：similar/trash 反馈条 `#message` 同 H4 处理或改底部 toast。
- M4：概览推理卡 `strong` 补 `white-space:normal + line-clamp:2`（当前「核显 GPU（OpenVINO）」截断为「核显 GPU（O…」）。
- M7：选择模式下 toast 遮住操作按钮/返回顶部 → `body.sel-mode` 下移 + toast 宽度避开右下角（注意 `216px` 精确字串被测试钉死，只动 toast 不动 `.shell` 规则）。
- M32：`scroll-margin-top` 从旧 72px 改 `calc(壳层高 + 12px)`（AI 页刷新后锚点定位被遮 82px）。
- L13：≤760px 隐藏顶栏版本徽章或只显示短 hash。
- L4：≤760px 只隐藏搜索按钮、保留清除按钮（当前手机无法清空搜索）。

**交互与反馈**
- M14：抽 `ui-http.js` 的 `tgFetch`（超时、401 统一跳转、错误消息）；similar/trash/junk/login/门户全部接入（similar.js:10 当前 500 时把 `Unexpected token '<'` 直显给用户；junk 轮询静默空转）。
- M15：`tgPolling`（visibilitychange 暂停、连续失败提示）；TG 登录页切页签不清 QR 轮询的泄漏修复。
- M13：4 处 innerHTML 拼接点改 `textContent`（图库 702 错误消息未转义、admin.js 421/462、admin.py 1894）；加「innerHTML 右侧不得拼接」护栏。
- M35：similar/trash/login QR 首屏补 `.ui-skeleton` 骨架（组件已定义，零使用）。
- M36：表单校验失败重渲染加 `aria-invalid + aria-describedby` 字段级错误。
- M17：回收站列表分页（当前一次性渲染全部 + 每次 decide 后全量重建）。
- M16：瀑布流 `queueMasonryLayout` 合并为每帧一次（当前每张图 3 次全量重排，300 卡时尤其明显）。
- M29/M30：文案统一——junk 删除改「移入回收站（N）」并写明 7 天可恢复（当前「不可恢复」与实际行为矛盾）；「秘钥」→「密钥」；AI 页硬编码「Chinese-CLIP · CPU」改走 `inference_backend` 映射（与概览矛盾）。
- L1/L2/L5/L6/L7/L9/L11：密钥 pattern 多余转义、门户斜体状态字、相似页当前组高亮、reload busy 守卫、日志截断提示、16px 防缩放放宽到 760、门户 fetch 超时。

**无障碍**
- H7：`ui-dialog.js` 增加通用 `uiTrapFocus`（Tab 循环）+ 背景 `<main>` 设 `inert`；junk 灯箱打开移焦点/关闭归还焦点。**同时修正 PROJECT_ANALYSIS §9.1「已补焦点陷阱」的错误记载（实际从未实现）。**
- M25：TG 登录页 tablist/tab/tabpanel 语义 + 消息容器 `role=status/alert` + autofocus。
- M26：灯箱 `alt` 动态生成（文件名/序号/尺寸——当前读屏只听到「图片查看，对话框」）。
- M28：相似/回收站页签 `aria-current` 只留顶栏，页签改弱高亮（当前双「当前页」语义错误）。
- M27：主导航四页统一顺序「工具箱/图库/相似审核/控制台」+ 抽 `render_nav(active)` 单一来源。

### 批次 4 · UI 组件与模板收敛（3-5 天）🧹 ✅ 2026-11-26 完成（实施记录见 §15；未引入 stylelint）

1. **ui.css 组件迁移（M1，决策见 §6-3）**：推荐「分页迁移」而非删除——admin.css 表单 → `.ui-field/.ui-input/...`；五页卡片（`.sim-card/.trash-card/.login-card/.card`）→ `.ui-card`；图库 `.toast-box` → `.ui-toast-box`（两者 `bottom:84px;z:1100` 完全一致，明显是复制未收敛）；similar/trash 补 `.ui-skeleton`；删除 ui.css 中已被 ui-dialog 取代的 `.ui-modal` 死块。每迁一页加「旧类不得再出现」护栏。
2. **admin.css 治理**：M21 做「最终值回填」把 MP v3 层写回原选择器、`!important` 归零；M18 删元素级全局规则（裸 `button{`/`label{`/`input{`）；M22 删 5 处重复全局（`:focus-visible/.sr-only/reduced-motion/[hidden]` 只留 tokens.css）；M23 硬编码颜色全部映射令牌（含 junk 灯箱整段、`var(--text,#e7edf9)` 回退值）；M19 删死 CSS ≈45 行（`.stale/#maintenance/.hero-*` 等）；M20 内联 style 清理（`<th style="width:18%">`→ colgroup、`display:none`→`hidden`、进度条改 CSS 变量）；L17 一次性格式化。
3. **JS 工程化（M11/M12）**：admin.js 包 IIFE + `window.TGAdmin`；junk/AI 页 260 行内联脚本外移为 `admin-junk.js/admin-ai.js`（**这是 admin.py f-string 整页 500 事故的直接病灶**——test_admin_page_routes.py:4-7 记录了 2026-11-22 那次 `{danger:true}` 被 f-string 当格式化字段）；分类行 Python/JS 双源改 `<template id="category-row-tpl">`。
4. **转义（M34）**：admin.py 4 处未转义插值（pub_key/model_path/标签名）补 `html.escape(quote=True)`；若引入 Jinja2 由 autoescape 兜底。
5. **传输（L14）**：`GZipMiddleware(minimum_size=1024)`（首访 CSS 81KB+JS 29KB 当前原样传输）。→ 批次 4 实施后于发布前复核**撤回**（镜像 starlette 0.46 只排除 SSE），重做条件见批次 7 第 6 项与 §16；2026-11-26 已按自写白名单重做（§27）。
6. **PWA（L18）**：Service Worker 无 fetch 事件名存实亡——删除或补离线壳（二选一）；L20 sw.js 从 base64 内嵌（webapi.py:737）改独立文件可 review。

### 批次 5 · 后端正确性与数据层（2-3 天） ✅ 2026-11-26 完成（实施记录见 §17）

- M-03：重任务取消时 `shield` 工作线程（当前取消只杀协程，互斥锁释放后线程仍在跑，互斥失效 CPU 叠加）；M-04：`_AUTO_SCAN_FLAG` 置位竞态（迁移时修）。
- M-19：`processed` 表（每条 TG 消息一行）永不清理 → 加周期任务保留最新状态、删 N 天前终态行；`deleted_hashes` 维持现状。
- M-10/M-11：band 召回实际 ≈64% 行（非注释所称「少量候选」）→ 容器内 `EXPLAIN QUERY PLAN` 验证后改两级策略（≤7 走 8-bit，8-15 走 4-bit）或独立 band 窄表；`phash.py:70` 相似扫描仍 8-bit（阈值 8-15 退化为 O(N²)，11.6K 张≈6700 万对）——与 db 已升级的 16×4-bit 对齐。
- M-12：相似扫描全量记录驻留内存（10 万张≈100-200MB）改按 id 流式分页喂 band 桶；`get_images_full` 的 IN 占位符分块（超 32766 整条查询失败）。
- M-20：LIKE 通配符转义 + `ESCAPE '\'`；日期筛选改生成列 + 索引（当前对列套函数全表扫描）；`message_date`/`created_at` 两种格式混用。
- M-21：三套 schema 演进机制统一为 `schema_migrations(name)` 有序迁移清单。
- M-24：`shutil.move` 先落 `.partial` 再 `os.replace`（当前跨设备拷贝中断会在图库留截断文件且永不自愈）；孤儿重建忽略 `*.partial`。
- M-32：4 种时间表示统一 `common.utc_now()/to_utc_iso()`；`_today_bounds` 从 TZ 推导（当前硬编码 UTC+8）。
- M-13/M-14/M-15/M-22/M-25/M-30/M-31 及全部 L 级：见 backend.md §2.2-2.3（各 1-5 行改法）。
- M-18：懒缩略图并发上限（默认执行器 1 核容器 5 线程全解码，30 张首屏≈500MB 峰值逼近 1GiB OOM）→ 专用 2 线程池 + Semaphore + 超大图 draft/reduce。

### 批次 6 · 安全加固（1-2 天，部分需 NAS 验证）✅ 2026-11-26 全部完成（O-01/O-02/O-03/O-04/O-06/M-07/M-09(CSRF)/M-28/H-02/H-03；实施记录见 §22、§23；已发布到 NAS 并线上复验）

- O-01 ✅ 2026-11-26：Dockerfile 补 `chmod -R a+rX,u+w /app/app /app/requirements.txt`（COPY 只带模式位不带 ACL，镜像内代码树原本是 `000`）+ 建 `tgapp` uid/gid 1000 + `HOME=/home/tgapp`（opt-out 文件构建期预置）+ `USER 1000:1000`；compose 加 `user: "1000:1000"`。线上已 recreate 复验：`uid=1000`、`CapEff=0`、GPU `['CPU','GPU']`、真实 CLIP 推理 ok、14 个写点 + 5 个根级 JSON 原地写 + `/app/config` 原子替换全部通过（**无需批量 chown**，ZFS ACL 才是真权限）。
- O-02 ✅ 2026-11-26：`cap_drop: [ALL]`（无需 cap_add：实测零能力下设备与写点全通）、`pids_limit: 256`（实测峰值 52）、`memswap_limit: 2g` 显式钉住（实测溢出 ~398MB，收成 1g 会 OOM 137）、`stop_grace_period: 30s`（实测该键行为生效；但停机只用 0.643s、退出码 143——应用无 SIGTERM 处理器，宽限期是上限而非用途，见 §6 新列项）。护栏 `tests/test_container_hardening.py` 15 项。
- O-03 ✅ 2026-11-26：botproxy 改 fail-closed（无 token 时 503，显式 `auth_enabled: false` 才放行并记 WARN）；弃用 query 传 key（`?proxy_key=` 取消，前端两处 `?key=` 一并消除）；配置读取改文件签名缓存（mtime_ns+size，无 TTL 窗口）；新增 `tests/test_botproxy_auth.py` 28 项。
- M-09 ✅ 2026-11-26（CSRF + CSP 实现）：令牌改由会话凭据派生 `HMAC(csrf_seed, cookie|Authorization)`，重新登录/会话过期/重启即换；`tests/test_csrf_session_bound.py` 20 项 + 5/5 变异核对。会话 Cookie 可选 `Secure` 已随批次 5；管理台 `script-src 'self'` 已收紧，内联脚本与内联事件处理器清除，真实 HTTP 守卫覆盖全部管理页。浏览器交互复验仍受当前视口不可用限制，见 §31。
- M-28 ✅ 2026-11-26：`/images` StaticFiles 加扩展名白名单（`.svg` 刻意排除），名单收敛到 `app/common.py` 的 `IMAGE_EXTENSIONS` + `is_image_name()`；`tests/test_images_extension_allowlist.py` 8 项（含真实 HTTP 往返）。
- M-07（批次 1 已列）+ O-06 ✅ 2026-11-26：release.py SSH 改 `load_system_host_keys + load_host_keys + RejectPolicy`，配 `--show-host-key` / `--trust-host-key --expect-fingerprint` 带外接入；O-04 + H-02 ✅：`.dockerignore` 补齐凭据段并与 `.gitignore` 双向对齐，零引用的 `.botproxy_auth_token.txt` 移入 `data/legacy/`。

### 批次 7 · 测试与 CI（2-3 天）🧪 ✅ 已完成（实施记录见 §24-§31；真实 SIGTERM stop 仍未复验，不冒充已验证）

- **新增（批次 6 实测引出）**：SIGTERM 优雅停机处理器——线上实测 `docker compose stop` 只用 0.643s、退出码 143（默认处置），说明在途推理/备份没有收尾机会；`stop_grace_period: 30s` 目前是空上限。补一个信号处理器：停止接单 → 等 `heavy_lock` 释放 → checkpoint/关闭 DB，再退出 0。→ ✅ 2026-11-26 完成（实施记录见 §24；NAS 真实 `compose stop` 复验要等下次发布/recreate，需单独授权）。


1. ~~**T-01（当天可做）**：`test_count_consistency.py` 6 个 pytest 风格顶层函数改包 `unittest.TestCase`~~ **已完成（随 `29ea14a`，2026-11-26 复核）**：该模块现在是 `CountConsistencyTests`，`python -m unittest tests.test_count_consistency` → `Ran 6 tests / OK`，已计入发布门禁的 830 项收集数。
2. **路由级测试**：走完整 ASGI 栈（未登录 303/401、缺 CSRF 拒绝、Basic 与 Cookie 双路径——当前 admin_web 测试直调 endpoint 绕过全部中间件）；botproxy 3 组（见 O-03）；webapi 27 条未测路由中的公开面（/api/categories、/api/random、/api/wallpaper、/api/tags）。**注意（§16）**：不要用 `httpx.ASGITransport`——当前 requirements 没有 pin `httpx`，`tests/` 引用它会让候选镜像门禁直接 `ModuleNotFoundError`；口径改用 `test_gallery_http.py` 的「uvicorn 线程 + urllib」。→ ✅ 2026-11-26 完成（实施记录见 §25；botproxy 三组已随批次 6 的 `tests/test_botproxy_auth.py` 覆盖，本项补的是管理台与公开面）。
3. ~~**T-04**：AST 抽取+exec 的 3 个 main 函数迁到可导入模块（与批次 9 拆分解耦，先迁纯函数）。~~ → ✅ 2026-11-26 完成（实施记录见 §28。实际迁出 **4 个对象**——3 个函数外加同处的 `SlotLimiter` 类；`tests/` 的 AST+exec 站点 14 → 11，并新增棘轮把 11 钉成上限）。
4. **CI（T-09）**：最小流水线 = `unittest discover`（断言收集数 ≥280，防再出现收集为 0）+ `ruff check` + `pip-audit -r requirements.txt` + `node tests/gallery_race.cjs`（真竞态测试已写好却不在任何自动化里）+ UI 护栏测试（批次 2 建立对比度/字号/断点/z-index/主题/品牌 6 项，批次 3 增文案一致性/灯箱与登录语义/当前页语义/焦点陷阱/innerHTML 拼接/fetch 接入 6 项，共 12 模块）。→ ✅ 2026-11-26 完成（实施记录见 §26；阈值按当轮真实数字定为 950，不是原文写的 280）。
5. **测试质量**：T-06/T-07 全局路由表与缓存状态改 patch；29 个钉文本用例在文档标注「结构护栏」属性（T-05）。→ ✅ 2026-11-26 完成（见 §31：29 项属性已写入前端报告与对应测试文件；路由表及五类全局缓存改 `patch.object`，全量实跑见 §31）。
6. **L14 传输压缩重做（批次 4 撤回，见 §16）**：两条可选路径——(a) 升 `fastapi`/`starlette` pin 到排除表含 image/video/audio/font 的版本；(b) 自写 content-type 白名单中间件（`text/*`、`application/javascript`、`application/json`、`image/svg+xml`），不依赖 Starlette 内部表。无论哪条，都必须**在候选镜像内**测 `image/jpeg` 响应无 `content-encoding`，而不是拿本机 site-packages 当依据。→ ✅ 2026-11-26 走 (b)（实施记录见 §27）。走 (b) 前的替代证据是用 uv 现建一份**当时与镜像同 pin 的 3.12 环境**（fastapi 0.115.12 / starlette 0.46.2 / uvicorn 0.34.2）跑通 `tests/test_http_compress.py` 21 项与当时全量 1020 项，并在该环境里实测出「`GZipMiddleware` 会把 2.25MB JPEG 压成 2.247MB 且耗时 145ms vs 白名单 52ms」；当前依赖已升级，候选镜像复验以发布日志为准。

### 批次 8 · 文档与仓库卫生（0.5-1 天）✅ 2026-11-30 文档收尾完成（对账范围、修正与代码/配置边界见 §32）

- **文档漂移 9 项**：D-01 快照 TTL 10s→60s；D-02 镜像策略改「自动保留 3 release + 2 prev」；D-03 删 `review-backups/` 幽灵目录；D-04 测试数 213→以命令输出为准 + 核对日期；D-05 模块行数更新；D-06 `admin.host` 仍被读取的说明；D-07 config.example.yaml 补 `ai_classify/public_api/gallery_tags/botproxy auth/stall_alert` 等整段；D-08 build_info.json 发布产物说明；D-09 PROJECT_ANALYSIS §2 标注历史。
- **仓库卫生**：H-01 `.gitignore` 补 `.audit_client.py/.sync_temp_dir/.zcode/.zwork/tools/_*.py/.pytest_cache/.venv/data/thumbs/...`（当前 5 个未跟踪项一次 `git add -A` 即入库）；H-03 以 .gitignore 为基线对齐 .dockerignore；O-07/O-08/O-09 发布脚本三处（端口硬编码、失败镜像标签、cp -a 改 rsync --delete）。
- README「验证与维护」补 `node tests/gallery_race.cjs`。

### 批次 9 · 架构演进（长期）✅ 已销账：不做，不在当前计划内

原 backend.md §3 的 main.py / admin.py 拆分蓝图、L-21/L-22 与 frontend M33 ② 均保留为历史建议，不转为待办或后续排期。旧批三 G4 采集管线整体迁移同步销账，不执行，也不迁移到 `app/ingest.py`；已完成的 H-06/M-24 局部修复作为实施历史保留。

---

## 4. UI / 布局完善专项详表（用户点名重点）

前端 62 条有效发现按七个维度归组（每条的一行摘要；完整证据与改法见 frontend.md）：

| 维度 | 条目（编号·位置·一句话改法） |
| --- | --- |
| **视觉基础** | H2 tokens.css:192 删白字覆盖；H3 浅色语义色换深档+`--accent-text`；H6 `--text-weak` 两主题调整+9/10px 升 11/12；M8 字号令牌+映射表；M9 断点 10 套→3 档；M24 z-index 层级表（`.tag-modal`80<`sel-bar`90 倒挂）；M6 safe-area+viewport-fit；L20 三套内容宽度→令牌 |
| **布局缺陷** | H4 admin.css:56 工具条 top:8px/z:5 被 60+50 的 100px 吸顶壳层整条遮挡→走壳层高度变量或迁底部操作坞；H5 skip-link 两处 z 不及顶栏→`--z-skip`；M3 similar/trash 反馈条同病灶；M4 推理卡 strong nowrap 截断；M7 选择模式 toast 盖操作钮/返回顶部；M32 scroll-margin 72px 按旧壳层估算（实际壳层 100px）；L13 版本徽章 25 字符挤压移动顶栏；L4 手机无法清空搜索 |
| **组件一致性** | M1 ui.css 27 类零使用 vs 各页 `.card/.field/.sim-card` 手写→分页迁移；M18 admin.css 裸 `button{}/label{}/input{}` 元素级规则互相覆盖→作用域化；M21 `!important` 27 处+「MP v3 最终层」未回填旧层；M22 `:focus-visible/.sr-only/reduced-motion/[hidden]` 6 处重复定义；M23 硬编码颜色 27 处（junk 灯箱整段、`var(--text,#e7edf9)` 深色回退）；M19 死 CSS 45 行+8 处 `.section-head` 用未定义；M20 内联 style 28 行 |
| **交互与反馈** | M14 tgFetch（similar 500 直显 JSON 解析错误、junk 轮询静默空转）；M15 轮询后台不暂停/QR 轮询泄漏；M13 innerHTML 4 处（1 处未转义）；M35 骨架缺口；M36 表单字段级错误；M17 回收站全量渲染；M16 瀑布流 3 次全量重排；M29/M30 文案矛盾（「不可恢复」vs 回收站 7 天；「Chinese-CLIP·CPU」vs 核显 GPU） |
| **无障碍** | H7 全部弹层无焦点陷阱/背景不 inert（文档 §9.1 与实现冲突，需修正记载或补实现）；M25 登录页无 tablist/aria-live；M26 灯箱 alt 恒空；M28 双「当前页」；L5 相似页键盘无可见高亮；L12 登录页无 main 地标 |
| **信息架构** | M27 四页主导航顺序两版；M28 控制台 11 个页签不分组、与顶栏重复；M30 AI 页与概览设备信息不同源 |
| **前端工程化** | M2 版本号三轨+无 Cache-Control→内容 hash；M10 主题切换 7 份实现/2 套 id→ui-theme.js；M11 inline onclick+全局污染；M12 分类行 Python/JS 双源→template；M33 f-string 拼 260 行内联 JS（已出过整页 500）→外移+可选 Jinja2；M34 4 处未转义插值；L14 压缩已挂自写白名单（§27）；L18 PWA 名存实亡；L19 弹窗 aria-label 固定 |

## 5. 待验证项（需容器/浏览器环境，无法本地确认）

| 项 | 验证方法 | 影响 |
| --- | --- | --- |
| ~~H-04 config.yaml 单文件 bind mount 的 EBUSY~~ **已实测并修复上线（2026-11-26，NAS）**：失败点不是 EBUSY/EXDEV 而是 **EROFS**——live 容器 `touch /app/config.yaml.tmp` 直接 `Read-only file system`，而 `_write_config`（app/admin.py:1819）正是先把临时文件写在 `/app` 再 `os.replace`；一次性容器同形态复现：`ATOMIC_RESULT fail errno=30 Read-only file system` / `INPLACE_RESULT ok`（原地写 bind 目标可行，读回一致） | 迁移后台同上跑生产 `_update_config`：`SAVE ran` 无异常、`tmp_leftover=[]`、`config_backups=10`，随后 sha256 还原一致；`/proc/mounts` 为 `/app/config` 目录挂载，`/app/config.yaml` 已不存在，约 10 秒后日志 `运行配置已热更新`（见 §21） | **决策 1 已落地＝目录挂载**：compose 换 `./config:/app/config:rw`，`_write_config` 的 tmp + `os.replace` 回到同一个可写文件系统；实施见 §20、线上迁移与端到端验证见 §21、docs/OPERATIONS.md |
| M-10 band 召回率 ≈64% | 真实库 `EXPLAIN QUERY PLAN` + 1000 张探针统计候选行数 | 若属实优先级升高（每张新图 64% 行做 Python 汉明距离） |
| ~~M-18 懒缩略图内存峰值~~ **已实测（2026-11-26，NAS）**：30 路并发 → `{'503': 20, '200': 10}`、2.97s（2 worker + 8 队列的闸按设计生效，超出即 503+Retry-After）；内存 baseline `current=411.8MiB` → 压测中采样峰值 `449.1MiB`（+37.3 MiB），cgroup `memory.peak` 607.1MiB 不变，离 `memory.max=1073741824` 很远。注：`memory.peak` 在容器内只读，无法清零，故以采样值口径报告 | 容器内 `python /tmp/m18_probe.py`（30 路 urllib + 0.2s 采样线程），本次生成的 10 个 webp 已删除 | OOM 边界确认：这条路径不是 OOM 主因 |
| 前端 H4/M3/M5/M7 几何推导 | 1280×800 与 390×844 两档浏览器实测截图 | 层叠推导置信高但未实测 |
| ~~L-29 index.json 消费者~~ **已核实并删除（2026-11-26，a2e6135）** | `grep -rn "index.json" app/ scripts/ docs/` 只剩写入方自身，webapi 全部走 DB 查询、`_media_pool` 直接枚举目录 | 每 30 分钟的全库 `GROUP BY` + 写盘任务已随批次 5 移除，`INDEXER.scan_filesystem` 仍在统计路径上使用 |
| ~~O-01 非 root 的 GPU 访问~~ **已实测可行（2026-11-26，NAS）**：一次性容器 `--user 1000:1000 --group-add 44 --group-add 105 --device /dev/dri/{card0,renderD128}` → `devices ['CPU','GPU']`、`gpu_name Intel(R) UHD Graphics (iGPU)`；实写测试 uid 1000 对 `/data/tmp`、`/data/thumbs`、`/data/config-backups` 全部 `WRITE_OK`（探针文件已建已删）。**注意**：`ls -ld` 显示这些目录是 `d---------`（000），但 ZFS ACL 与 mode 位不一致，`os.access` 和真实写入都放行——非 root 判定必须以实测写为准，不能看 mode 位。唯一附加要求是 `HOME` 指到可写目录（否则 OpenVINO 报 `Failed to create openvino_telemetry file ... allow write access to /`） | `docker run --rm --user 1000:1000 --group-add 44 --group-add 105 --device ... --entrypoint python tg-tgcollector:latest -c "from openvino import Core; print(Core().available_devices)"` | 批次 6 的 O-01 **可以执行**，不再有设备权限阻断 |
| ~~O-01/O-02 的镜像侧前提与线上落地~~ **已实测并完成（2026-11-26，NAS）**：镜像内 `/app/app/*.py` 原本是 `000`（COPY 保留模式位、丢弃 ACL），root 靠 `CAP_DAC_OVERRIDE` 掩盖；补 `chmod a+rX` 后，候选镜像以「uid 1000 + cap_drop ALL + pids 256 + mem 1g/swap 2g + 真实挂载」跑完整权限矩阵：14 个目录创建+fsync+删除、既有文件 `O_RDWR`、5 个根级 JSON tmp+replace 回读一致、`/app/config` 原子替换、`available_devices=['CPU','GPU']`、一次真实 `clip_analyze` → **failures=0**。线上 recreate 后 `health=healthy`、`RestartCount=0`、`OOMKilled=false`、四路 200 | `tests/test_container_hardening.py`（15 项，含 4 组变异核对）+ OPERATIONS「资源限制与模型」 | 零能力与非 root 都不需要 cap_add / 批量 chown |
| ~~O-02 三个数字~~ **已实测（2026-11-26，NAS cgroup v2 高水位）**：`pids.peak=52`（GPU 推理 + 32 路解码；空闲 20），400 并发 fork 时 256 拦下 164 个（`BlockingIOError`）；推理把 `memory.max` 顶满并溢出 `~398MB` 进 swap，`--memory 1g --memory-swap 1g` 直接 exit 137；`stop_grace_period` 配 30s vs 不配的实测 `docker stop` 30s/10s（同一忽略 SIGTERM 的进程），但真实应用停机只用 **0.643s、退出码 143**（无 SIGTERM 处理器） | 上述实测记录 + `docker inspect` 回读（`capdrop=[ALL] pids=256 mem=1073741824 memswap=2147483648`） | 三项数值进 compose；「优雅停机处理器」已补进批次 7 清单 |
| 依赖 CVE 状态 | **pin 已升级，Linux 3.12 完整清单审计干净（2026-11-26，CI run 45790080319）**：`aiohttp 3.14.5`、`fastapi 0.165.0`、`starlette 1.10.0`、`Pillow 13.0.0`。Windows 可安装子集与 Linux CI 的 `pip-audit -r requirements.txt` 均输出 `No known vulnerabilities found`；首轮升级审计还发现 Pillow 11.3.0 受影响，随后升到 13.0.0 | 候选镜像完整测试、路由与 L14 压缩复验随本轮发布执行；Windows 子集审计不能冒充完整 Linux 证据，见 §31 |
| ~~发布门禁内存余量~~ **已实测并结案（2026-11-26，NAS 一次性容器，见 §30）**：anon 高水位 CPU 453–507 MiB、GPU 783 MiB；`memory.peak` 随限额走（768/1024 档顶满并刷 `memory_events.max` 2,000+ 次，1536 档不撞顶），`oom=oom_kill=0`，768/1024/1536 三档复跑全 rc=0 → **`VALIDATE_MEM=768 MiB 不改**，撤 GPU 的理由是 anon 本身就超限额 | `.zwork/probe_gate_mem.py`（限额扫描）+ `.zwork/probe_gate_mem_anon.py`（进程存活期内每秒采 anon/current/peak）；基线 `/bin/true` 证明 `memory.events` 是容器级、不继承宿主 | 判 OOM 风险看 anon 与 `oom_kill`，不看 `memory.peak`；`app/model_check` 自报的 `peak_bytes` 是含缓存口径 |
| ~~release.sh 真实 Docker 行为~~ **已实测（2026-11-26）**：一次真实发布走完（`release-20261126T012459`，门禁 `Ran 830 tests / OK (skipped=1)`，切换后 `health=healthy`），并因此暴露+修掉了「仓库根工件没挂进镜像」的缺陷（见 §18） | NAS 上按 OPERATIONS 流程做一次发布演练 | 发布链路最终验证已通过 |

## 6. 需机主拍板的 6 个决策（决策 1-4 已定，2026-11-26）

1. ~~**H-04 验证结果二选一**~~ **已定（2026-11-26）：改目录挂载**，保留 `tmp + os.replace` 的原子语义；代价是存量安装要把 `config.yaml` 迁进 `config/` 并重建容器一次（迁移步骤在 docs/OPERATIONS.md）。
2. **`sequential_updates=false`**（M-01）：并发提升（多频道大图不再队头阻塞）但消息处理顺序不再严格有序——去重/限速已有信号量保护，推荐改，属行为变更需知情。
3. **ui.css 27 个零使用组件**：分页迁移（推荐，治本）vs 直接删除（承认 ui.css 只做外壳，省 3-5 天）。若选迁移，批次 3/4 合并执行更高效。
4. **Jinja2 迁移**（M33 ②）：根治 f-string 转义/壳层重复/空行，但 14 个渲染函数全重写（≈3-4 天）+ 测试从字符串断言改为渲染断言。可先做 ①（内联脚本外移）观察一个迭代再决策。
5. **Docker 非 root 化**（O-01）：安全性收益明确，但需 NAS 上验证 GPU 设备权限与 /data 属主，有部署回滚成本。
6. **浅色主题色值**：H2/H3/H6 的推荐值已按 ≥4.5:1 复算（见 frontend.md 附录 A），若机主对品牌色有偏好可在达标范围内另行指定。

## 7. 验证纪律（每批次通用）

1. 每批结束跑 `python -m unittest discover -s tests -q`（基线 280/3skip，逐批只增不减）+ `python -m compileall app -q`；UI 批次额外跑 4 个护栏测试与 `node tests/gallery_race.cjs`。
2. UI 改动按 1280 / 768 / 390 三档视口浏览器实测（层叠推导的条目以实测为准）；每批留存截图对照。
3. **测试钉死契约（重构红线）**：frontend.md §2 列出全部被断言钉死的 DOM/CSS/JS 文本——图库 6 个 `window.*` 导出与 inline onclick、`padding-bottom:216px` 精确字串、`<script src="/ui-dialog.js">` 无版本、统计页恰 2 个 `aria-current`、admin.js 轮询三段文本等。改动涉及这些内容时**必须同批同步改测试**，不得先改代码后补测试。
4. 区分既有失败：动手前记录基线（当前 280 全绿无既有失败，是干净基线）；每批引入的新失败当批清零。
5. 破坏性/部署面改动（compose、Dockerfile、发布脚本、数据清理任务）单独提交并先在 NAS 验证容器演练。

## 8. 附：批次与发现编号对照速查

- 批次 0 ← 后端 H-01/H-02/H-03/H-05/H-08
- 批次 1 ← 后端 H-04/H-06/H-07、M-01/M-02/M-05/M-06/M-07/M-08/M-16/M-17/M-29、L-04/L-23
- 批次 2 ← 前端 H2/H3/H6、M2/M6/M8/M9/M10/M24/M31、L20
- 批次 3 ← 前端 H4/H5/H7、M3/M4/M5/M7/M13/M14/M15/M16/M17/M25/M26/M27/M28/M29/M30/M32/M36、L1-L13
- 批次 4 ← 前端 M1/M11/M12/M18/M19/M20/M21/M22/M23/M33/M34、L14/L17/L18/L19
- 批次 5 ← 后端 M-03/M-04/M-09（仅 Cookie Secure 开关，CSRF 在批次 6）/M-10/M-11/M-12/M-13/M-14/M-15/M-18/M-19/M-20/M-21/M-22/M-24（复核，代码随 29ea14a 入库）/M-25/M-26/M-30/M-31/M-32、L-01…L-20、L-23…L-29（L-21/L-22 原计划归批次 9，现已销账；M-28 → 批次 6）
- 批次 6 ← 运维 O-01/O-02/O-03/O-04/O-06、后端 M-09（CSRF 部分）/M-28、卫生 H-02/H-03
- 批次 7 ← 运维 T-01/T-02/T-03/T-04/T-05/T-06/T-09
- 批次 8 ← 运维 D-01…D-09、H-01、O-07/O-08/O-09
- 批次 9 ← backend.md §3 拆分蓝图、L-21/L-22、frontend M33 ②（已销账，不做）

---

## 11. 2026-11-24 第一轮实施记录（批次 0 + 令牌基座）

**执行方式**：原计划三路子代理并行（后端 / 前端页面 / admin 样式），三路均因托管模型配额耗尽（`managed_model_quota_exhausted`）在开工前失败、零残留（git 工作区仅含主审改动）；改由主审亲自实施，后续批次待配额恢复后再派发或继续手工推进。

**已实施**：

1. **批次 0 全部 5 项止血** + 回归测试（`tests/test_hotfix_regressions.py` 7 项）：
   - H-01 `_rate_limit` 加 `global _RATE_BUCKETS`（`/api/random`、`/api/wallpaper`、`/api/image` 三条路由从每请求 500 恢复）；
   - H-02 `api_categories` 补 `hidden = _hidden_gallery_tags()`（`/api/categories` 恢复）；
   - H-03 `admin_status_snapshot` 的 `age_hours` 移到连接分支外初始化（源级护栏测试）；
   - H-05 `_require_auth` 仅对「提供了 Basic 凭证但不匹配」计数，无凭证访问/轮询不再把 IP 锁死；登录提交密码错误仍计数；
   - H-08 `_health` 加 60 秒龄检查，`_run_async` 增加可选 `timeout`（健康探测 10s），`/healthz` 不再返回冻结快照。
2. **令牌基座（批次 2 前置）**：tokens.css 新增 `--fs-11/18/28`、七级 `--z-*`、`--shell-topbar-h/--shell-subtabs-h`、`--w-wide/content/portal`、`--safe-b/--safe-r`、`--accent-text`；浅色语义色加深（H3）、两主题 `--text-weak` 达标（H6）、删除浅色主按钮白字覆写（H2）；ui.css 层级/宽度令牌化、`.ui-btn.small` 触屏 40px、全站唯一 `.skip-link`、reduced-transparency；新增 `app/static/ui-http.js`（tgFetch/tgPolling）与 `/ui-http.js` 服务路由（页面接入待批次 3）。
3. **T-01**：`test_count_consistency.py` 6 个 pytest 风格用例包进 `unittest.TestCase` 并补临时库清理——此前从未被门禁命令执行。
4. **新护栏**：`tests/test_ui_contrast_tokens.py`（两主题 8 类文字色 + 主按钮×渐变 3 停靠点 WCAG 复算 ≥4.5）。
5. **批次 8 文档与卫生**：`.gitignore` 补齐（`.audit_client.py`/`.zwork`/`.zcode`/`.sync_temp_dir`/`data/thumbs/` 等 18 类）；ARCHITECTURE（D-01 TTL 60s、D-02 镜像 3+2、D-03 幽灵目录、D-05 行数、D-04 核对日期）、OPERATIONS（D-02、D-06、核对日期）、README（D-04 核对日期与测试数、补 `node tests/gallery_race.cjs`）。

**验证**：`python -m compileall app -q` 通过；全量 `python -m unittest discover -s tests -q` → **296 项通过（3 项 Windows 环境性跳过）**（基线 280：+6 口径用例、+7 止血回归、+3 对比度护栏）；`node --check app/static/ui-http.js` 通过；`node tests/gallery_race.cjs` 通过。各回归测试针对的缺陷形态均已在修复前经 AST / 最小复现证实（见 §0 核验表）。

**未实施（后续批次）**：批次 1 其余项（H-04 需 NAS 验证、H-06/H-07 解堵、M-01/M-02/M-07、webapi 同步查询 to_thread 批）；批次 2 其余项（静态版本 hash、ui-theme.js 统一、theme-color/manifest）；批次 3 页面级 UI 修复与批次 4 组件收敛；批次 5-7 后端数据层/安全/CI。`ui-http.js` 已就绪但页面尚未接入。

---

## 12. 2026-11-25 第二轮实施记录（批次 2 收尾 · UI 视觉基础整备）

**开工时基线是红的**：`test_dialog_script_loaded_on_pages_with_call_sites` 断言 `<script src="/ui-dialog.js"></script>` 无版本，而 M2 的 `static_rev` 已在 `render_shell` 里注入 `?v=<hash>`——即 §11「未实施」里的静态版本项已落地但未同步钉死契约。按 §7.3 红线同批修复：断言改为容忍可选版本参数（`/ui-dialog\.js(\?v=[^"]+)?`），并补 `test_dialog_script_version_follows_content_hash` 正向锁住「渲染产物必须带当前 hash 版本」。

**已实施（批次 2 余项 + 提前的高收益几何项）**：

1. **M9 断点收敛**：11 档（560/600/640/660/719/720/760/800/860/900/1100）→ 规范三档 640 / 760 / 1100；`@media` 里禁用 `min-width` 分层；`scroll-margin-top:72px` 改 `calc(var(--shell-h) + 12px)`。护栏 `tests/test_ui_breakpoints.py`。
2. **M24 层级令牌化**：全站裸 `z-index` 数字 → `--z-*`（tokens.css 补 `--z-popover/toolbar/subtabs/sticky/drag/dock/backtop/modal/modal-raised/toast/dialog/skip` 全表）；修正 `.tag-modal`(80) 被选择栏 `.sel-bar`(90) 压住的倒挂；`.skip-link` 升 `--z-skip`。护栏 `tests/test_ui_zindex.py`（含「令牌表本身 tag-modal > sel-bar」的推导断言）。
3. **M8 字号令牌化**：`font-size` 与 `font` 简写里的 px/rem 字面量全部改 `--fs-*`；9/10/12.5/13.5/15/17/23/27px 与 .66/.68rem 等低于可读下限或重复档位并入 11/12/14/18/24/28；`clamp()` 停靠点同样令牌化；三个「页标题」统一 `--fs-24`。护栏 `tests/test_ui_font_tokens.py`。
4. **M6 安全区**：`--safe-b/--safe-r` 在 7 处消费（图库选择栏/灯箱底栏/Toast/返回顶部、相似页与回收站提示条、灯箱关闭与下一张按钮），6 个页面 viewport meta 补 `viewport-fit=cover`（否则 `env()` 恒为 0）。
5. **提前落地的批次 3 条目**：H4 顶栏/工具条吸顶改用 `--shell-h` 计算基准、M32 移动端 `.toolbar` 转 static、M3 `#message` 提示条让位、H5 灯箱底栏 `calc(156px + var(--safe-b))`、L4 搜索按钮图标态、M7 选择模式下 `.back-top` 隐藏 + Toast 上移（保持 `padding-bottom:216px` 钉死字串不动）。
6. **M10 主题切换统一**：新增 `app/static/ui-theme.js` 作为唯一来源——解析存档或系统偏好、`<head>` 内同步执行（首帧不闪色）、DOM 就绪后接管按钮并补图标/`aria-pressed`、`prefers-color-scheme` 变化时跟随（仅当用户未显式选择）。兼容两套按钮 id（`#theme-toggle`/`#themeToggle`）与四种内部结构（`.theme-icon`、`span[aria-hidden]`、纯文本、带 `.theme-label`）。删除 7 份页面实现与 `admin.py::_theme_bootstrap_script()`；`admin-theme.js` 的 AI 子页签逻辑独立为 `admin-tabs.js`，主题部分随文件删除。护栏 `tests/test_ui_theme_single.py`（`tg-theme` 只出现在 ui-theme.js、脚本先于样式表、页面不得自行 `dataset.theme=`/`matchMedia`/绑按钮、路由与版本化在位）+ `test_admin_page_routes.py` 新增全管理页 head 接线契约。
7. **M31 品牌一致性**：manifest `theme_color/background_color` 由改版前的 `#0b0d12` 改 `#0e1024`；PWA 图标由「黑底 + 金框 + 金字」改为 `--grad` 靛→紫→青渐变底 + `--btn-primary-text` 文字；7 个页面统一声明深浅双值 `theme-color` meta 与 `<link rel="icon" href="/icon.svg">`。护栏 `tests/test_ui_brand.py`（色值直接回读 tokens.css 的 `--bg-base`/`--grad`/`--btn-primary-text`，禁止回流旧配色）。
   - 偏离 frontend.md 建议一处：主题切换时不用 JS 改写 `meta[theme-color]`，改用 `media="(prefers-color-scheme: …)"` 双值声明由浏览器原生跟随——少一处状态同步，且未支持 `media` 属性的浏览器取首个（深色）也符合默认主题。
8. **静态版本名单单一来源**：`static_rev._ASSETS` 增 `ui-theme.js`/`admin-tabs.js`，`_ASSET_RE` 改为由 `_ASSETS` 生成，杜绝「加了路由却忘了版本化」。

**验证**：`python -m compileall app -q` 通过；全量 `python -m unittest discover -s tests -q` → **320 项通过（3 项 Windows 环境性跳过）**，较 §11 的 296 净增 24（+12 断点/层级/字号护栏、+6 主题护栏、+4 品牌护栏、+1 版本契约、+1 管理页 head 接线）；`node --check` 通过（ui-theme.js / admin-tabs.js）；`node tests/gallery_race.cjs` 通过。浏览器实测（本地 `TG_DATA_DIR=data uvicorn app.webapi:web_app`）：图库/门户/登录三页的主题按钮四种结构均验证「加载即正确图标 + `aria-pressed` + 点击翻转 + `localStorage` 落盘 + 再点回原值」，亮/暗两版截图无破版；窄视口（556×569，命中 ≤640 档）选择模式下 `.shell` padding-bottom 216px、Toast 底距 216px、`.back-top` display:none、`.sel-bar` 距底 18px，与 M7 契约一致。

**未实施（后续批次）**：批次 3 其余页面级修复（M26 灯箱 `alt` 缺失、M13/M14/M15/M16/M17 等）、批次 4 组件收敛（M1/M11/M12/M18-M23/M33/M34）；批次 5-7 后端数据层/安全/CI；`ui-http.js` 页面接入仍未开始。浏览器实测本轮只覆盖 ≥640 与 ≤640 两档窗口，1280/768/390 三档全量对照留待批次 3 一并补做。一次性迁移脚本（`tools/_batch2_mech.py`、`tools/_batch2_sem.py`）已删除。

---

## 13. 2026-11-25 第三轮实施记录（批次 3 · 无障碍、反馈一致性与 fetch 治理）

**已实施**：

1. **文案与推理设备口径（M29/M30/M4/L13）**：图库检测删除确认改「移入回收站（N）…7 天内可恢复」，与 `trash.html` 保留期口径一致；「秘钥」→「密钥」全站清零；AI 分类页硬编码「Chinese-CLIP · CPU」改走 `admin.py` 的 `inference_backend` 唯一映射（与概览卡同源）；概览推理卡 `strong` 补换行，不再截成「核显 GPU（O…」。护栏 `tests/test_ui_copy_consistency.py`（含「同一设备名不得在两页各写一份」的映射单点断言）。
2. **灯箱 `alt` 与登录页 tab 语义（M26/M25）**：`openLightbox` 动态写 `alt`（文件名/序号/尺寸）与 `aria-label`，关闭时清空；TG 登录页改 `role=tablist/tab/tabpanel` + `aria-selected` + roving `tabindex` + `tabKeys` 方向键（←/→/Home/End 同时移动焦点，不只是切选中态），三个消息容器 `role=status`+`aria-live=polite`，错误时升级为 `role=alert`+`assertive`，手机号输入 `type=tel` + `autofocus`。护栏 `tests/test_ui_lightbox_and_login.py`。
3. **页签当前页语义 + 焦点陷阱（M28/H7）**：`aria-current="page"` 只留顶栏，控制台次级页签改 `.nav-link.is-context` 弱高亮（相似审核/回收站两页此前出现「双当前页」）；`ui-dialog.js` 新增通用 `window.uiTrapFocus(container, {restore})`——Tab/Shift+Tab 首尾环绕、焦点在容器外时拉回、背景 `<main>` 置 `inert`、release 幂等且不提前解除嵌套 inert、归还原焦点。接入 5 处：统一对话框、频道选择器、图库灯箱、标签弹窗（3 个开点）、junk 灯箱（并补打开移焦/关闭归焦）。护栏 `tests/test_ui_nav_current.py`、`tests/test_ui_focus_trap.py`（含「弹层必须挂在 `<main>` 之外」——`inert` 连累子树，写在 main 内会被自己屏蔽；图库 `#toastBox` 因此移出 `</main>`）。
4. **innerHTML 拼接点消除（M13）**：`admin.js` 状态点改 `setStatusDot()`（`replaceChildren(document.createElement('i'), text)`，浏览器实测 DOM 与原字符串版逐字节一致）、选择器空态改 `pickerEmpty()`、图库网格空态改 `gridEmpty()`、进度条改节点+`style.width`；确需拼 SVG 的两处（`admin.py` 柱状/折线图）值已全部经 `esc()`/数字，改以行内标记 `innerhtml:trusted-svg` 显式豁免。护栏 `tests/test_ui_innerhtml_guard.py`：扫描页面 JS 源，右侧含变量拼接的 `innerHTML` 一律失败，且豁免恰好 2 处、均在 `admin.py`、均确为 `.innerHTML`。
5. **fetch/轮询治理（M14/M15 + L11）**：`ui-http.js` 接入门户、TG 登录、图库检测、相似审核（`similar.js`）、回收站五页，四个命名缺陷点全部收口——`similar.js` 的 500 不再把 `Unexpected token '<'` 甩给用户（`httpMessage` 透传服务端 `detail`）；junk 轮询 `catch(function(){})` 静默空转换为 `pollFailed` 连续 3 次失败写 `#junk-scan-error`；QR 轮询改 `tgPolling`（隐藏即停、401 即停）+ 150 次上限 + `startQrPolling` 先 `stopQrPolling`，且 `switchTab('phone')` 会 `cancelQR()` 停轮询并通知服务端；门户三个状态请求补 6/6/8s 超时、会话行 `style="display:none"` 改 `hidden`。`admin.js` 的状态轮询与 `gallery_html.py` 的 `api()` **刻意不迁移**（前者被 `test_admin.py` 三段字串钉死且自带 AbortController/指数退避，后者需把 `key=` 拼进查询串并透传 `detail`），理由写进护栏文件头，防「顺手统一」。护栏 `tests/test_ui_http_wiring.py`（19 项）。

**本轮抓到的真实回归（已修）**：`render_shell` 的脚本顺序是 `body → ui-dialog/ui-http/admin.js → admin-tabs.js → extra_scripts`，而图库检测的三段页内 IIFE 原先写在 `body` 末尾——M14 迁移后它们在 `tgFetch`/`tgPolling` 定义之前求值，`(()=>{…tgPolling(refresh,15000)})()` 直接 ReferenceError，状态条与扫描轮询双双失效。修复：`detection_script`/`junk_lightbox_script`/新拆出的 `junk_page_script` 一并改走 `extra_scripts=`（与统计页 `chart_script` 同法），`test_script_preloads_before_first_use` 把「共享库必须先于首次调用加载」钉成契约；`stats` 页仍保留 1 处裸 `fetch('/api/stats/analytics')`（自带 `r.ok` 与 catch，M14 未点名，批次 4 内联脚本外移时一并接入）。

**验证**：`python -m compileall app -q` 通过；全量 `python -m unittest discover -s tests -q` → **380 项通过（3 项 Windows 环境性跳过）**，较 §12 的 320 净增 60；5 个 UI 护栏模块单跑 54 项通过；`node --check` 覆盖 6 个外部 JS + 8 段页内脚本（含 `similar.html`/`trash.html`/junk 三段）全部通过；`node tests/gallery_race.cjs` 通过。浏览器实测（本地静态预览服务 + `uvicorn app.webapi:web_app`）：登录页 tablist 角色/`aria-selected`/roving tabindex/方向键移焦/`Enter` 不再触发面板按钮/错误态升 `alert`；`uiTrapFocus` 的 `inert` 装上与解除、Tab 首尾环绕、release 幂等、灯箱 6 个可聚焦元素识别；`pickerEmpty` 把恶意 payload 渲染成纯文本（`childElements:0`）；图库空态与网格提示正常；图库检测页 `typeof tgFetch/tgPolling/uiConfirm/uiTrapFocus === 'function'`、状态条走 tgFetch 错误分支显示「状态刷新失败，稍后自动重试」、控制台仅 3 条预期 404 无 JS 异常；回收站页在 556px 窗口无横向溢出。
**测量口径限制（诚实记录）**：browser-use 无改视口能力，实际窗口 556×569 只命中 ≤640 档，1280/768/390 三档全量对照仍未做完；管理页路由在本地 `webapi` 上不可达，故管理页走「渲染产物 + 静态预览」两级验证，真机 NAS 验证待批次 7。

**未实施（批次 3 余项）**：M16 瀑布流每帧一次、M17 回收站分页、M27 主导航 `render_nav(active)` 单一来源、M35 首屏骨架、M36 `aria-invalid` 字段级错误、L1/L2/L5/L6/L7/L9/L10/L12。→ **以上余项已在 §14 全部清账，批次 3 结束。** 之后接批次 4（M11/M12 内联脚本外移与 admin.css 治理）、批次 5-7。

---

## 14. 2026-11-25 第四轮实施记录（批次 3 补余项 · 布局性能、分页与字段级错误）

**已实施**：

1. **主导航单一来源（M27）**：新增 `app/ui_nav.py`——`NAV_ITEMS` 一处定义顺序（工具箱 · 图库 · 相似审核 · 控制台），`render_nav(active)` 按最长前缀判「当前页」（`/admin/similar` 归相似审核而非控制台），静态页留 `<!--UI_NAV-->` 占位由 `inject_static_nav` 在请求期与 `static_rev` 同机替换，避免第六份手写副本。此前门户/图库与壳层/静态页是两种顺序，移动端折行后落点不同。
2. **首屏骨架（M35）**：相似审核两栏、回收站网格、TG 登录 QR 三处补 `.ui-skeleton` 占位（组件此前零使用），并在 `load()` 的 `finally` 统一 `dropSkeletons()` + 摘 `aria-busy`——失败路径也必须收场，否则骨架一直「像在读」。护栏 `tests/test_ui_skeleton.py`。
3. **相似页交互（L5/L6）**：当前组高亮改走 `is-current`（悬停/聚焦/点击三入口同一判定），`load()` 与 `submit()` 共用 `busy` 互斥——重入时 `replaceChildren()` 会掐掉上一批未完成的卡片事件与高亮。
4. **删除日志截断一致（L7）**：`/admin/junk/list` 返回 `junk_log_view`/`log_limit`/`log_total`，页面按「已截断」与「共 N 条」如实标注，不再让截断后的列表看起来像全量。护栏 `tests/test_junk_log_limit.py`。
5. **字段级错误语义（M36）**：`admin.py` 新增 `parse_field_error`/`field_error_attrs`/`render_field_error`——服务端把「第 N 行名称/目录名/来源」这类整体错误串回落到具体输入框（`aria-invalid` + `aria-describedby` + `<small class="ui-help ui-field-error" role="alert">`），API 密钥页另加页内脚本镜像原生校验（`invalid` 写消息、`input` 清空）；控制台登录页由服务端写 `show` 与凭证字段属性。护栏 `tests/test_ui_field_errors.py`。
6. **低风险 CSS/markup 五条（L1/L2/L9/L10/L12）**：密钥 `pattern` 的短横线转义、门户状态字 `font-style:normal`、16px 防缩放从 ≤640 放宽到 ≤760（`admin.css` 断点收敛，640 档不再重复定义）、`trash.html` 共享库脚本移出 `<head>` 且仍先于首次调用、登录页 `<div class="login-card">` 改 `<main>` 地标 + 主题按钮 40px。护栏 `tests/test_ui_markup_details.py`。
7. **瀑布流每帧一次重排（M16）**：`gallery_html.py` 的 `queueMasonryLayout(urgent)` 合并调度——每帧至多一次 `layoutMasonry()`、每趟只读一次容器指标（`getComputedStyle` 的列数与 `columnGap`）、只给 span 变化的卡片写 `gridRowEnd`；列间距改由 CSS 提供（桌面 `--space-3`／移动端 `--space-2`），JS 不再写死 12px。此前每张图 onload 触发「同步排一遍 + rAF + 200ms」，一页 60 张就是 180 次全量遍历。护栏 `tests/test_gallery_masonry.py` + `tests/gallery_masonry.cjs`（`vm` 里跑真实 JS 切片，数指标读取/写入次数）。
8. **回收站分页与增量渲染（M17）**：`similar_review.py` 加 `TRASH_PAGE_SIZE = 60`、`list_items(..., limit, offset)`（参数化 `LIMIT/OFFSET`，`limit=None` 保留全量语义供 purge 护栏）、新增 `trash_totals()`；`/admin/trash/list` 回 `total`/`total_bytes`（全表口径，翻页不变）+ `limit`/`offset`/`has_more`/`retain_days`，`limit` 上限 200 挡住 `?limit=999999`、负数 offset 归零（SQLite 负 LIMIT 等价「不限」，不能透传）；`trash.html` 改累积式续页（IntersectionObserver 哨兵 + `加载更多` 退路 + `content-visibility:auto` 兜底），刷新时按 `offset=0&limit=已加载数` 保住窗口，滚到第 5 页删一张不再掉回第 1 页。护栏 `tests/test_trash_paging.py`。

**本轮顺带抓到的两个真实缺陷（均已修，非计划条目）**：

- **API 密钥的 `pattern` 在 Chrome 里根本无效**：字符类写成 `[A-Za-z0-9_-]{4,64}`，而浏览器按 `v` 标志编译 `pattern`，未转义的 `-` 直接判语法错误 → Chrome 放弃该字段的格式校验，密钥哪怕填 `ab!` 也能提交（实测表现：探测脚本因页面真的提交而报「Inspected target navigated or closed」）。改为 `[A-Za-z0-9_\\-]{4,64}`（渲染后恰好一个反斜杠），`tests/test_ui_markup_details.py` 把「两种错写法都不许出现 + 渲染结果只允许一个反斜杠」钉死。
- **登录错误横幅永远不显示**：`admin_web.py` 的页内脚本比对 `__ERROR__` 哨兵来决定加 `show`，但哨兵本身已被替换成真实消息，条件恒假 → 告警条一直是 `display:none`，凭证输错后页面「静默失败」。改由服务端 `_login_page(message)` 直接写 `show` 与字段属性，脚本删除。

**验证**：`python -m compileall app -q` 通过；全量 `python -m unittest discover -s tests -q` → `Ran 463 tests` / `OK (skipped=3)`，即 **460 项通过（共收集 463，3 项 Windows 环境性跳过）**，较 §13 的 380 净增 80；本轮 6 个新护栏文件单跑实测 10/17/9/17/11/12 项全绿；`node --check` 覆盖 6 个外部 JS 全部通过；`node tests/gallery_race.cjs` → `PASS: stale category and pagination responses are discarded`；`node tests/gallery_masonry.cjs` → `gallery masonry: ok (9 metric reads, 40 span writes, 2 fallback timers)`。浏览器实测：M36 三处（分类页红边+红字+`aria-invalid`/`aria-describedby` 落地，注意 `transition: border-color .15s` 需等 ~250ms 再取计算样式；密钥页填 `ab!` 被拦、`a_b-c9` 通过；登录失败横幅确实可见）；M16 在 3 列与 2 列下按实际 `getBoundingClientRect().left` 分组复核，**0 处重叠**、span 余量 8–10px、改 `columnGap` 后 span 跟随；M17 用 145 条合成行的桩服务实测——首屏 60 张、统计条按全表显示「当前 145 张 · 占用约 72.50 MB」、meta「已显示 60 / 145 张，向下滚动继续加载」→ 滚动续到 120 → 按钮补到 145 并显示「已加载全部 145 张」且按钮隐藏、计算样式确认 `content-visibility:auto` + `contain-intrinsic-size: auto 300px`、请求序列恰为 `offset=0/60/120&limit=60` 与彻底删除后的 `offset=0&limit=145`（保住已加载窗口）、控制台零报错。
**测量口径限制（诚实记录）**：browser-use 仍不能改视口，本轮回收站实测窗口为单列档（列数按实际 `left` 分组统计，非按索引奇偶推断——上一轮据此误报过 10 处重叠，已纠正）；管理页在本地 `webapi` 不可达，分页走「桩 JSON + 渲染产物」两级验证，真实 NAS 三档对照仍留给批次 7。

**批次 3 状态**：条目全部清账（H4/H5/H7、M3/M4/M5/M7/M13/M14/M15/M16/M17/M25/M26/M27/M28/M29/M30/M32/M36、L1-L13）。下一步接批次 4（M11/M12 内联脚本外移与 `admin.css` 治理、M18/M19/M20-M23 组件收敛），之后批次 5-7。

---

## 15. 2026-11-26 第五轮实施记录（批次 4 · UI 组件与模板收敛）

**已实施**：

1. **`admin.css` 治理（M21/M18/M22/M19/M23）**：
   - **M21 `!important` 归零**——「最终值回填」：把「MP v3 最终层」(原 `:443+`) 的声明写回原选择器、删掉被它压住的历史声明。`git show HEAD` 口径下 16 处 → **声明级 0 处**（余 7 处只在注释里解释为什么不再需要，护栏 `code()` 会先剥注释）。三处不是简单删除而是换了表达：禁用态不抬起改 `:where(button,.btn):not(:disabled):hover`；`.action-title .actions` 的 `display:grid!important` 靠特异性；`.ai-review-frame img` 的 `width/height!important` 本无对手（ui.css/tokens.css/页内都没同名规则），删除并用注释钉住这个前提。审计记录的 27 处含批次 2/3 已消化的历史层，实测基线是 16。护栏 `tests/test_ui_no_important.py`（12 项，含「去掉 `!important` 后最终值不变」的逐条反证）。
   - **M18 元素级全局规则作用域化**——裸 `button{`/`label{`/`input:not([type=checkbox]){`/`textarea{`/`select{` 全部改 `:where(form,.ui-form) …` 容器锚点，**裸元素选择器计数 0**；靠容器判定而非「逐个控件挂类」，新增控件天然继承，不会出现「忘记挂类即失焦」。护栏 `tests/test_ui_control_scoping.py`（16 项：作用域前缀在位、页面级控件规则为 0、反向注入坏 CSS 变红）。
   - **M22 全局规则三份并存清零**——`:focus-visible`/`.sr-only`/`prefers-reduced-motion`/`[hidden]` 只留 tokens.css（+ ui.css 的 `[hidden]` 一份），删掉 admin.css 与 login_html.py 里的 5 处副本；护栏 `tests/test_ui_no_duplicate_globals.py`（5 项）按「同一全局选择器在 `app/static` + 模板中出现 ≤1 次」扫描。
   - **M19 死 CSS 与「用未定义」**——删 `.dashboard.stale`（`admin.js` 只 `remove`、`test_admin.py` 钉死不许 `add`）、`#maintenance` ×6、`.hero-inner/.hero-actions`、`.maintain-note`、`.grid-sentinel`（JS 从未创建）、`.home-link`、`figcaption b`/`.sim-score .tag`；补通用 `.section-head{display:flex;justify-content:space-between;align-items:flex-start;gap:var(--space-4);flex-wrap:wrap}`，AI/导出/API/标签页 8 处 `<div class="section-head">` 从此有布局基线，两处内联 `style="display:flex;…"` 随之删除。护栏 `tests/test_ui_dead_css.py`（8 项，「类名在 CSS 有定义但模板/脚本零引用」与「模板引用但无定义」双向扫描）。
   - **M23 硬编码颜色清零**——`rgba(129,140,248,.14)` 等品牌字面量 → `color-mix(in srgb,var(--accent) 14%,transparent)`；junk 灯箱整段（`rgba(5,7,12,.92)`/`#fff`/`rgba(255,255,255,.72)`）改 `--bg-base`/`--text-main`/`--bg-raised`/`--border-strong` 组合；删除 `var(--text,#e7edf9)` 这类**深色回退值**（令牌缺失时浅底压浅字）。`admin.css` 的 hex + rgba 字面色实测 **0 处**（`grep -o "rgba\?([^)]*)\|#[0-9a-fA-F]\{3,8\}"`，注释里的说明性色值不计）。护栏 `tests/test_ui_admin_css_tokens.py`（8 项，色值直接回读 tokens.css 定义，禁止回流）。
   - 体积口径诚实记录：`admin.css` 由 539 行长到 615 行——M19 删的死块被 M18 作用域前缀、M20 的 `nth-child` 列宽规则、M23 的 `color-mix` 展开与「为什么这样写」的注释盖过。本条主线是**可预测性**（改一处不再被远处 `!important` 无声覆盖），不是减体积。
2. **ui.css 组件采用（M1，按 §6-3「混合、以迁移为主」）**：零使用类 **27 → 13**、定义类 46 → 42。采用：`.ui-card`（门户 ×3、similar ×3、trash ×2、控制台登录 ×1、`.stats-card` ×4）、`.ui-toast-box/.ui-toast`（图库 `notify()`）、`.ui-progress > i`（AI 结果条 + 垃圾图扫描条，JS 选择器同步）；删除 `.ui-modal*` 五条与 `@keyframes ui-fade-in`（弹层已统一 `ui-dialog.js`）、`.ui-brand-sub`。控件词汇表（`.ui-input/.ui-field/…`）**有意保留为零使用**——理由与「不迁移清单」写在 [INVENTORY.md](INVENTORY.md) §3/§6，那是不做设计变更的边界，不是漏项。1440×900 孪生台（`/old` 与 `/new` 同 DOM）逐元素 `getComputedStyle` 对拍结果见 INVENTORY.md §5：外壳五项（padding/border/radius/background/shadow）**逐字节相同**，只有 `min-width:auto→0`、transition `.15s→.25s`、悬停边框 55%→40% 三处可预期变化，toast 与进度条的观感变更已逐条列出。护栏 `tests/test_ui_component_adoption.py`（16 项，含「旧类名不得再出现在模板」）。
3. **内联 style 清零（M20）**：`app/admin.py` 的 `style="` 由 33 处减到 **3 处**，且三处全是数据投递（`--pct` / `--barh`）——正是该条建议的形态；全仓模板（`app/*.py` + `app/static/*.html`）`style="` 合计也是这 3 处，`style="display:none"` **0 处**（改 `hidden`）。列宽改 `nth-child`（导出表 3 列、AI 标签表 4 列，7 列评估表不受污染）、`table-layout:fixed` 与数值列右对齐搬进 CSS、`margin-top` 内联改 `.mt-2/.mt-4`、提示色/字号改 `.check-label.small`/`.ai-cell-hint`。对拍见 INVENTORY.md §5 末表（导出表列宽 554/308/370px 与旧内联一致；两处 18px/14px 不在 `--space-*` 阶梯上，**有意**归到 20/12px）。护栏 `tests/test_ui_inline_style.py`（12 项）。
4. **JS 工程化（M11/M12 + M33①）**：`admin.js` 包成单 IIFE、只出口 `window.TGAdmin`（旧全局 `form`/`dirty`/`PICKER_DATA`/`api`/`running`/`refresh`/`toggleAll`/`buildJunkCard`/`bindAiValidation` 全部消失，8 页 `window` 上除 `TGAdmin` 外零新增键）；AI 页约 110 行、junk 页约 150 行、统计页图表脚本外移为 `app/static/admin-ai.js`/`admin-junk.js`/`admin-stats.js`，走 M2 的内容 hash 版本机制——**`admin.py` 里无 `src` 的 `<script>` 由 6 处减到 0**，f-string `{{ }}` 双写只剩弹窗参数/正则 7 处以内；分类行 DOM 双源改 `<template id="category-row-tpl">`，`TGAdmin.addRow()` 克隆后 13 个 `[name]` 重编号、`aria-labelledby`、序号 `#03`、焦点落 `.name-input` 全部实测与旧 JS 模板等价（旧模板写死 `#00` 且无 `aria-labelledby`）。这直接拆掉 2026-11-22 那次「容器内 267 测试全绿却整页 500」的病灶。护栏 `tests/test_ui_admin_js_scope.py`（13 项）+ `tests/test_admin_page_routes.py` 两条页级冒烟（逐页无内联脚本体、页脚本按 `?v=[0-9a-f]{8}` 引用且路由能取到 `immutable` 的 JS）。
5. **转义（M34）**：`pub_key`（输入框 + 四条 `data-copy` 共用同一份转义值）、`model_path`、概览 `inference_last_fallback`、AI 标签行 `name`/`threshold`、小时柱 `h`、junk 卡片 `rel`/`thumb` 全部 `html.escape(..., quote=True)`；`onclick` 里嵌的确认文案走新增 `_js_attr()` 两层转义（`json.dumps` 管 JS 引号/反斜杠，`html.escape(quote=True)` 管属性引号）——只写 `html.escape` 不够，属性实体解码发生在 JS 解析之前，标签名里的 `'` 会截断单引号串。护栏 `tests/test_ui_admin_escape.py`（16 项）：真解析器行为对拍（载荷必须以数据形态回来）+ 源码棘轮（属性位置里「直接 `.get()`/`str()` 未转义」为 0）+ 反面自证。**M33②③（render_* 迁 Jinja2、gallery/index/login 后置）本批次不做**：`test_admin.py` 大段直读 `GALLERY_HTML` 常量做 `.count()/.split()`，迁引擎需先重写测试口径，属独立批次；改以「静态棘轮 + 双转义反证」把漏转义钉在门禁里。
6. **传输（L14）——已撤回，见 §16**：本轮曾挂 `web_app.add_middleware(GZipMiddleware, minimum_size=1024)`，依据是本机 Starlette 1.6 的 `DEFAULT_EXCLUDED_CONTENT_TYPES` 已含 image/video/audio/font/SSE。**该前提对候选镜像不成立**：`requirements.txt` pin `fastapi==0.115.12` → `starlette>=0.40,<0.47`，而 0.46.1 的排除表只有 `("text/event-stream",)` 且构造参数不接受排除表，挂上去等于让 1 核容器给 JPEG/WebP/缩略图白烧 CPU。发布前复核已撤下中间件、删除 `tests/test_web_gzip.py`，并把结论钉成 `tests/test_release_readiness.py`。L14 回到「未做」。实测 admin.css 56KB 压到原文 1/3 以下、解压后逐字节相同、`/api/health`（44B）与 `identity` 客户端原样——这些数字属于 1.6 环境，换镜像需重测。
7. **PWA（L18 + 计划 §批次4-6 的「sw.js base64」）**：决策是**保留注册、不补离线壳**——图片与 API 全在登录后且带一次性签名路径，缓存外壳只会带来「看到旧壳、拿不到新图」；`sw.js` 从 `webapi.py` 的 `PWA_SW_B64` 挪进 `app/static/sw.js` 明文可 review（b64  blob 是本轮之前唯一无法 grep 的前端文件），`activate` 仍按 `tg-gallery*` 前缀清遗留缓存。路由 `Cache-Control` 与 `_serve_static` 的 `immutable` **刻意相反**用 `no-cache`：SW 注册 URL 固定、不能用内容 hash 版本号，只能靠每次导航重新校验。附带 `Service-Worker-Allowed: /`。护栏 `tests/test_web_service_worker.py`（9 项，含 `node --check`、源码不再有 `PWA_SW_B64`/`b64decode`、服务字节与磁盘一致）。

**本轮抓到的两个真实缺陷（均在补护栏时发现，非计划点名）**：

- **junk 缩略图 `src` 未转义**（M34 五处之外）：`url = it.get("thumb")` 原样插进 `src="…"`，把载荷喂进渲染函数后 `HTMLParser` 凭空多出 `<img src=x onerror=alert(1)>`。改为渲染期 `html.escape(quote=True)`，缩略图缺失时才回退到 `_quote(rel)`；没有为了过测试放宽断言。
- **`model_path` 二次转义**（补 M34 时反向踩的坑）：赋值处 `_html.escape` 一次、插值处再 `_html.escape` 一次，路径里的 `&` 在只读输入框里显示成字面 `&amp;`。原 `test_ai_classify_page` 测不出来——它断言「某个 `value` 携带载荷」，而载荷被标签名输入框先满足了。改为赋值处留原文、插值处转义一次，并补 `test_model_path_escapes_exactly_once`（载荷特意含 `&`：只带 `"<>"` 的载荷测不出双转义；同时断言 `&amp;amp;` 不出现、解析后的 `value` 等于原文）。

**验证**：`python -m compileall app -q` 通过；全量 `python -m unittest discover -s tests -q` → `Ran 590 tests in 12.932s` / `OK (skipped=3)`，即 **587 项通过（共收集 590，3 项 Windows 环境性跳过，0 失败）**，较 §14 的 463 净增 127；批次 4 的 11 个直接护栏模块单跑合计 **124 项全绿**（component_adoption 16 / control_scoping 16 / no_important 12 / inline_style 12 / admin_js_scope 13 / dead_css 8 / admin_css_tokens 8 / no_duplicate_globals 5 / admin_escape 16 / web_gzip 9 / web_service_worker 9），其余增量来自 `test_admin_page_routes` 两条页级冒烟与既有模块的口径改写（净增数不等于新增断言数，个别既有用例被合并或删除）。`node --check` 覆盖 `app/static/*.js` 全部 10 个文件通过；`node tests/gallery_race.cjs` → `PASS: stale category and pagination responses are discarded`；`node tests/gallery_masonry.cjs` → `gallery masonry: ok (9 metric reads, 40 span writes, 2 fallback timers)`。浏览器实测（1440×900 孪生台 + 假数据预览服务逐页点）：M1/M20 的计算值对拍见 INVENTORY.md §5（外壳五项逐字节相同，差异项全部列出）；M11/M12 的八页交互（增行重编号 13 个 `name`、批量启停、频道选择器 Escape + `inert` 释放、junk 全选→`移入回收站（6）`→灯箱下一张→关窗归焦、AI 锚点 `s` 快捷键与 `is-loading` 释放、概览 `--pct:30%`、API 页 `reportValidity()` 镜像）全部通过，控制台无 JS 报错；M34 修复前后 benign 数据渲染不变（AI 删除确认文案 `确定删除标签「cosplay」？…` 原样、`onclick` 仍是单个属性、取消后遮罩 `hidden`），24 个小时柱标题 `00:00 扫描 0 张 … 23:00 扫描 1 张`。**每个新护栏都做过变异反证**：把 `!important`、裸 `label{`、字面色、未转义插值、二次转义、`PWA_SW_B64`、`add_middleware(GZipMiddleware…)` 逐样改回坏值，确认对应模块变红后才继续。本轮的 590/124 计数是当时的真实输出，发布前复核（§16）撤回 L14 后套件为 587 收集 / 584 通过 / 3 跳过。
**测量口径限制（诚实记录）**：browser-use 仍不能改视口，实测窗口单档；本地 `webapi` 上管理页路由不可达，故批次 4 全部管理页验证走「渲染产物 + 静态预览」两级，真机 NAS 与三档视口对照仍留批次 7；M1 的 toast/进度条观感变更（字号 13→14px、进度条填充改站点渐变、轨道底色 .10→.07）是**已记录的设计侧收敛**，若机主不接受可整段回退，回退点是 INVENTORY.md §4 表。
**明确未做**：L17 `admin.css` 一次性格式化——纯风格重排涉及 615 行（43 行含 ≥3 条规则、114 行残留缩进），而本仓约 10 个护栏是直接正则扫 `admin.css` 源（`no_important`/`dead_css`/`control_scoping`/`admin_css_tokens`/`breakpoints`），格式化会与它们正面冲突；且当前仓库没有 CSS 格式化工具与 CI 门禁，先格式化只会再烂回去。→ 当时计划随批次 7 引入 stylelint + 格式化配置 + 门禁，但批次 7 未引入 stylelint，L17 保持未做。同批遗留：L15 模板空行、L16 令牌别名 lint、L19 统一弹窗 `aria-label` 固定「确认对话框」、`.ui-table` 组件化、M33②③ Jinja2 迁移。

**批次 4 状态**：条目除 L14（发布前复核撤回，见 §16）与 L17 外全部清账（M1、M18-M23、M11/M12、M33①、M34、L18、计划项「sw.js 外移」）。一次性审计与预览工具（`data/preview/`）随批次结束删除，其结论已全部写进本文与 INVENTORY.md。下一步接批次 5（后端正确性与数据层：M-03/M-04/M-19/M-10-M-12/M-20/M-21/M-24/M-32/M-18）。

---

## 16. 2026-11-26 第六轮实施记录（发布前复核 · 本地环境与候选镜像环境对拍）

**触发**：机主问「现在可以发布到 NAS 和同步 GitHub 吗」。批次 4 的套件在本地全绿，但门禁真正跑的地方是候选镜像（`release.sh:63-65`：`docker run --network none --read-only --memory 805306368 … python -m unittest discover -s tests -q`）。本轮把「本地 site-packages」与「镜像 pin 出来的环境」逐项对拍，抓到两个会让镜像门禁直接红的缺陷，均已修完。

1. **阻断项 A · `tests/` 引用镜像里不存在的包**。`tests/test_web_gzip.py` 与 `tests/test_web_service_worker.py` 顶层 `import httpx`，而 `requirements.txt:6` 是裸 `fastapi==0.115.12`——读该 wheel 的 `METADATA` 确认 `httpx>=0.23.0` 只挂在 `Provides-Extra: standard`，没有任何 pin 会把它带进镜像（本机装了 httpx 0.28.1，所以本地 590 项全绿是假信号）。处置：`test_web_service_worker.py` 的三条路由用例改成本仓既有口径——`uvicorn.Server(Config(web_app, lifespan="off"))` 起在临时端口 + `urllib.request`（与 `test_gallery_http.py` 同一写法，uvicorn 是 pin 项）；不往 `requirements.txt` 加 httpx（发布镜像不该为测试多装一个 HTTP 客户端）。
2. **阻断项 B · L14 的排除表前提只对 Starlette 1.6 成立**。`fastapi==0.115.12` 的 `Requires-Dist: starlette<0.47.0,>=0.40.0` → 镜像实装 0.46.x；解出 0.46.1 wheel 的 `middleware/gzip.py` 核对：`DEFAULT_EXCLUDED_CONTENT_TYPES = ("text/event-stream",)`，`__init__(self, app, minimum_size=500, compresslevel=9)` **没有排除表参数**，判定是 `headers.get("content-type","").startswith(DEFAULT_EXCLUDED_CONTENT_TYPES)`。也就是说挂上 `GZipMiddleware` 后，镜像里 JPEG/WebP/缩略图/视频全都会走 gzip——在 CPU 配额 1 核的 NAS 上是纯烧算力换不到体积。处置：**本批撤回 L14**——删 `app/webapi.py` 的 import 与 `add_middleware`、删 `tests/test_web_gzip.py`，原位置留注释写清「0.46 只排除 SSE」的实测依据，L14 重做条件写进批次 7 第 6 项。
3. **新增 `tests/test_release_readiness.py`（6 项）**，把这两类边界钉住：`tests/*.py` 的非标准库 import 必须落在「pin 名 + 已核实的传递依赖（numpy/cv2/pydantic/starlette/anyio）」白名单内（AST 扫描，连函数内 import 一起算）+ 扫描器自身用 `import httpx`/`import orjson` 反证不空跑；`app/webapi.py` 的 GZip 接线用 AST 计名（注释不计，暂缓理由要能写在注释里）+ 合成源码反证；`requirements.txt` 的 `fastapi==0.115.12` pin 一变就要求重新核对 L14，且 httpx 一旦进 pin 就允许护栏回到 `ASGITransport` 口径。
4. **`tests/test_release_flow.py` 加固 + 取证**。三处 IO 无 `encoding`（`write_text`/`read_text`/`subprocess.run(text=True)`）在 Windows 上按 GBK 解码 `release.sh` 的中文注释直接 `UnicodeDecodeError`；fake 命令走裸 `python3`，Windows 命中应用执行别名存根。改为 `encoding='utf-8'` 与 `sys.executable`。**结论（诚实记录）**：该模块 `skipUnless(os.name=='posix')` 在 Windows 上本就跳过；把 PATH 里的 `System32\bash.exe`（WSL 存根）换成 Git Bash 强跑，能跑到 fake 调用日志——`docker compose config -q` → `docker inspect -f {{.Image}}` → `docker tag old-image tg-tgcollector:prev-<TS>` → `docker build`，即「先备份运行镜像再构建」这条顺序已被实证；再往后 MSYS 会把 `-v /a:/b:ro` 的冒号重写成 `C:\…;C:\Program Files\Git\app\tests;ro`，fake preflight 认不出挂载项、不生成 `collector.db`，`cp` 失败退出 1。所以它的完整验证只能发生在候选镜像里（Linux + 真 bash），本地不假装通过。
5. **`app/` 侧依赖盘点**：`app/**` 全部第三方 import 根包为 PIL/aiohttp/aiohttp_socks/fastapi/numpy/onnxruntime/openvino/pydantic/qrcode/rapidocr/redis/socks/starlette/telethon/tokenizers/uvicorn/uvloop/yaml，除 numpy（onnxruntime 带入）、cv2（rapidocr 带入）、pydantic/starlette/anyio（fastapi 带入）外都是 pin 直写项；线上容器已在跑同一套 import，无新增风险。**行尾也核过**：本机 `core.autocrlf=true` 且无 `.gitattributes`，但发布要用的 `release.sh` 工作区字节是纯 LF（`CRLF=0`，SFTP 上传后 NAS 端 bash 可直接执行），`Dockerfile` 虽是 CRLF 却没有任何 `\`+CR 续行（`\\\r\n` 计数 0）且本轮未改动，历次发布已实证可构建。
6. **验证**：`python -m compileall app -q` 通过（含 §15 之后再次确认 `app/webapi.py` 完整：1429 行、无替换字符）；全量 `python -m unittest discover -s tests -q` → `Ran 587 tests in 13.838s` / `OK (skipped=3)`，即 **584 项通过（共收集 587，3 项 Windows 环境性跳过，0 失败）**；`tests.test_web_service_worker` 单跑 `Ran 9 tests / OK`；`tests.test_release_readiness` 单跑 `Ran 6 tests / OK`，并对「重新挂上 GZipMiddleware」做过变异——模块立刻变红。计数变化 = 删 `test_web_gzip`（−9）+ 新增 `test_release_readiness`（+6）。批次 4 的直接护栏重算为 **11 个模块单跑合计 121 项全绿**（component_adoption 16 / control_scoping 16 / no_important 12 / inline_style 12 / admin_js_scope 13 / dead_css 8 / admin_css_tokens 8 / no_duplicate_globals 5 / admin_escape 16 / web_service_worker 9 / release_readiness 6）。

**发布前置状态（实测）**：工作区待入库 = 33 个改动（+1964 / −1586）+ 43 个未跟踪新文件；凭据扫描 29 处命中全部是变量名与测试桩假值（`stub-password`/`test-password`/`valid-token`），`.env`、`.env.admin`、`.env.deploy`、`config.yaml`、`data/collector.db*`、`vendor/` 都由 `.gitignore` 覆盖；`origin/main` 落后本地 22 个提交、本地领先 0 落后 → 推送是快进，不需要强推。

**发布状态**：门禁层面已无已知阻断项。提交、推送 GitHub（快进，本地领先 22 个提交）、`python release.py` 三步都属对外可见动作，等机主明确授权后按「分批提交 → push → 发布 → 用真实输出汇报健康与测试计数」执行。

---

## 17. 2026-11-26 第七轮实施记录（批次 5 · 后端正确性与数据层）

**范围**：backend.md §2.2-2.3 的 M 级条目 + L 级四条线（A/B/C/D）。落地提交 15 个，按时间序：
`589f646` M-32 时间表示统一（`utc_now/to_utc_db/to_utc_iso/parse_utc/local_stamp` 单一出处、`_today_bounds` 从 TZ 推导）·
`3ba1dc0` M-20 LIKE 通配符转义 + 日期筛选走表达式索引 ·
`9df99ce` M-22 在线备份持锁、临时连接走 `configure_conn`、维护 PRAGMA 进线程池 ·
`1db7d14` M-19 `processed` 记账表按保留期裁剪 ·
`d5453f2` M-22 补 `bulk_set_hashes` 列断言 ·
`ab696db` M-10/M-11/M-12 相似扫描流式化、band 形状与 db 的 16×4-bit 对齐、`IN` 占位符分块 ·
`215f068` M-21 结构迁移收进单一 `schema_migrations` 有序清单 ·
`0d82e66` M-18 懒缩略图走独立有界通道，满则 `503` + `Retry-After` ·
`230fa28` M-03/M-04 重任务 `shield` 排空工作线程 + 自动扫描标志位置位移入协程 ·
`458ebae` M-13/M-14/M-15 维护步骤隔离、定时窗口补跑、重检间隔口径统一 ·
`494bb77` M-25/M-26/M-30/M-31 标签规则免写、缩略图目录单源、决策先行、回收站写锁 ·
`a4b1dc1` M-09（仅 Cookie `Secure` 开关）+ L-01/L-02/L-18/L-26 静默失败改可见 ·
`dec2d76` L-05/L-06/L-07/L-08/L-09/L-10/L-27 名单与范围表单源、死代码清零 ·
`545011d` L-03/L-11/L-12/L-15/L-16/L-17/L-23/L-24/L-25/L-28 并发闸、任务登记与 SQL 口径归一 ·
`a2e6135` L-13/L-14/L-19/L-29 注释口径与接口密钥传递收口。

**与本批范围的偏差（诚实记录，不做数字以外的推断）**

1. M-24 的 `.partial` 原子落盘与孤儿重建忽略 `*.partial` 实际随批次 2-4 的合并提交 `29ea14a` 入库（`app/main.py:1009`、`app/similar_review.py:121`、`app/main.py:2683`），本批只复核确认，没有新提交。
2. M-09 只完成 Cookie `Secure` 开关；CSRF 同源校验与 M-28 一并留在批次 6。
3. L-21（类型标注覆盖）与 L-22（结构化日志 / `/metrics`）改动面太大，原计划留在批次 9；批次 9 已于 2026-11-30 销账，两项不再作为待办。
4. L-04 复核时已满足，未产生改动。
5. L-02 只做了「静默失败改可见」，「合并写者」子句未做。
6. L-24 的 `PRAGMA mmap_size` 评估后**否决**：库文件在 SMB 挂载上，mmap 遇网络中断以 SIGBUS 直接打死进程；只把 `temp_store`/`wal_autocheckpoint`/`busy_timeout`/`cache_size` 并入 `configure_conn`，否决理由写进 `docs/OPERATIONS.md`。
7. L-16 保留 `channel_guard.record_failure/record_success` 两个 wrapper（现有测试仍直接调用它们），改的是把循环内 2N 次文件读写收敛成循环末尾一次。

**新增护栏与反向验证**

- 批次 5 直接护栏模块单跑：`test_concurrency_and_sql` 41 项、`test_single_source_and_dead_code` 17 项、`test_comments_and_api_key` 18 项、`test_time_single_source` 15 项、`test_indexer` 1 项、`test_release_readiness` 6 项，合计 **98 项全绿**（`Ran 98 tests in 3.857s` / `OK`，无跳过）。
- 变异验证（把每条规则逐个改回旧写法，看对应测试是否变红）：L 组C **18/18 捕获**、L 组D **12/12 捕获**。过程里踩到两个「假绿」：① `ast.walk` 会同时匹配外层 `if`，导致「补采无条件触发」这条变异仍被判通过，改成在目标函数体里精确匹配 `channels_changed`；② `INDEXED BY` 那条语句在 UNION ALL 里有两处相同的 `FROM` 行，锚点必须全量替换否则报歧义。
- L-13 的注释护栏只认「数字被当成容器额度陈述」的写法（数字紧邻 `容器/额度/上限/mem_limit`），`1g` 与 `1GiB` 等价，标明历史的数字豁免——否则 `视觉会话 345MB` 这类实测峰值会被误判，改法只剩把注释删成废话。
- L-14 把 8 条仍接受查询串密钥的路由按「路径 → 参数名」钉成基线（`/api/tags`、`/api/categories`、`/api/stats/analytics`、`/api/image`、`/api/random`、`/api/gallery`、`/api/gallery/groups`、`/api/gallery/meta`），新增接口用 `Query` 传 key 会让清单测试立刻变红；`_check_auth` 与 `protect_media` 另加「请求头先于查询串」的顺序断言与真实校验行为测试。

**验证**

- `python -m compileall app -q` 通过。
- 全量 `python -m unittest discover -s tests -q` → `Ran 824 tests in 45.427s` / `OK (skipped=3)`，即 **821 项通过 / 3 项跳过 / 0 失败**（3 项跳过是 `posix`/容器相关的 Windows 环境性跳过）。本批 L 组C 收口后的末态是共收集 807（804 通过 / 3 跳过），L 组D 净变化 = 新增 18 项 − 删除 `test_indexer` 里针对已消失 writer 的死用例 1 项。
- `node tests/gallery_race.cjs` → `PASS: stale category and pagination responses are discarded`；`node tests/gallery_masonry.cjs` → `gallery masonry: ok (9 metric reads, 40 span writes, 2 fallback timers)`。
- 候选镜像侧**未**对拍：本机 `docker` 不可用（`docker: command not found`），`release.sh` 的镜像内门禁仍只能在 NAS 发布流程里执行；M-18 的 30 路并发内存峰值、M-10 的真实库召回率、O-01 非 root GPU 三项待验证条目继续留在 §5。

**发布状态**：本批 15 个提交仅在本地仓库；推送 GitHub 与发布 NAS 属对外动作，按惯例等机主明确授权后执行。

---

## 18. 2026-11-26 第八轮实施记录（批次 5 发布 · 候选镜像门禁缺仓库根工件）

**现象**：批次 5 推送后首次 `python release.py` 在 validate 阶段两次失败，候选镜像门禁
`Ran 824 tests in 24.383s` / `FAILED (errors=7, skipped=1)`，全部是
`FileNotFoundError: [Errno 2] No such file or directory: '/app/config.example.yaml'`；
同一时刻本地 `Ran 824 / OK (skipped=3)`。暂存目录
`/vol1/1000/TG/releases/20261126T010123386144Z` 保留未清理。

**根因**：不是批次 5 的代码有问题，是发布链路缺工件。镜像只有 `/app/app`，
`release.sh` 的 validate 只挂了 `tests`/`release.py`/`release.sh`，而批次 5 的口径护栏
（L-13 `_compose_budget()` 读 `docker-compose.yml`、L-19/L-29 读 `config.example.yaml`、
L-13/L-14 读 `docs/OPERATIONS.md`）按仓库根读文件。7 个 error =
`test_comments_and_api_key` 6 个 + `test_processed_prune.test_knobs_documented_in_example_config`
1 个——后者自 M-19（`1db7d14`）起就在踩同一处，只是那时没人发布过。

**修复**：
1. `release.py`：`ROOT_FILES` 补 `config.example.yaml`/`docker-compose.yml`，新增
   `ROOT_DOC_GLOB = 'docs/*.md'`，`collect()` 一并上传。
2. `release.sh`：validate 通用挂载 stage 顶层文件到 `/app/<name>:ro` + `docs/*.md` 到
   `/app/docs/`，跳过清单只留已单独挂载的 `release.sh`/`release.py` 与已 COPY 进镜像的
   `requirements.txt`；`Dockerfile` 改为挂载（新护栏要读它核对 COPY 口径）。
3. `tests/test_release_readiness.py` 新增 `StageArtifactTests`：护栏不再抄清单，而是
   ①AST 扫 `tests/` 里所有「以仓库根为左端」的路径拼接（`ROOT / 'x'` 与
   `os.path.join(ROOT, 'x')` 两种写法都算，临时目录左端不算）；②直接 `exec_module`
   跑 `release.py` 的 `collect()` 拿真实上传清单（读常量声明会漏掉「列了但没接进
   `collect()`」）；③按「通用挂载 / Dockerfile 的 `COPY x /app/x` / validate 单独挂载」
   三条途径算可见性。断言：tests/ 读的东西必须既上传又可见、跳过清单必须逐个有交代、
   凭据与本机配置绝不进 stage。
4. `tests/test_improvements.ReleaseTests` 原断言「`docker-compose.yml` 绝不出现在上传
   清单」与镜像门禁需要它冲突。拆成两条：清单侧仍禁 `config.yaml`/`.env*`；新增
   `test_switch_phase_never_overwrites_deployed_compose`，钉住真正的危险动作——
   release.sh 里任何写向 `$PROJECT_DIR` 的 `cp|rsync|mv|install|tee|>` 行不得出现
   `docker-compose.yml`/`config.yaml`/`.env`。上传只读副本 ≠ 覆盖部署，原断言把两件事混了。

**验证**（全部为当次命令输出）：
- `python -m unittest tests.test_release_readiness` → `Ran 11 tests / OK`
- `python -m unittest tests.test_improvements.ReleaseTests` → `Ran 2 tests / OK`
- 变异核对 9 项全部 CAUGHT：不上传 ROOT_FILES / 不上传 docs 通配 / ROOT_FILES 去掉
  `config.example.yaml` / ROOT_FILES 混进真实 `config.yaml` / 删通用挂载循环 / 不再挂载
  docs / 把 `config.example.yaml` 加进跳过清单 / 跳过清单漏掉 `requirements.txt` /
  Dockerfile 不再 `COPY requirements.txt /app/`；另加「cp compose 进 `$PROJECT_DIR`」
  也 CAUGHT。
- 本机无 docker，改为按镜像实际布局复刻 `/app`（`app/`、`tests/`、顶层 6 个工件、
  `docs/` 只留顶层 `*.md`，不含 `config.yaml`/`.env`/`data/`）跑全量：
  `Ran 830 tests in 35.187s / OK (skipped=3)`；本地真实仓库同口径
  `Ran 830 tests in 37.095s / OK (skipped=3)`（共收集 830，跳过 3，通过 827）。
  同一条 `/app` 布局里不含 `config.yaml`，正是 §20 目录挂载改动的仿真前提。
- `python -m compileall app -q` 通过。

**发布结果**（2026-11-26，`python release.py`）：候选镜像
`tg-tgcollector:release-20261126T012459` 的门禁 `Ran 830 tests in 25.464s` /
`OK (skipped=1)`——共收集 830、容器内通过 829、跳过 1（本地同一份代码是跳过 3，多出的
2 项为 Windows 环境性跳过），7 个 `FileNotFoundError` 全部消失，切换阶段
`Release complete`，容器 `health=healthy`、`OOMKilled=false`、`RestartCount=0`，
线上 `docker-compose.yml` 未被覆盖（切换阶段只回写 `app/`、`Dockerfile`、
`requirements.txt`）。**本机无 docker 的镜像内仿真与真实门禁结果一致**，说明
「复刻 /app 挂载集再跑全量」这条对拍路子可用。

**遗留**：无。上一次失败的暂存目录 `/vol1/1000/TG/releases/20261126T010123386144Z`
（112M，含 stage 里的 `vendor/gpu` deb）已在确认后删除，`releases/` 现为空；线上
`config.yaml`、`docker-compose.yml`、`tgbot-token.txt` 与 `data/` 均未被动过，容器
删除后复查仍 `health=healthy`、`RestartCount=0`。

---

## 19. 2026-11-26 第九轮实施记录（NAS 侧清 §5 待验证项）

本轮不动生产代码，只把 §5 里能在 NAS 上实测的项做出结论。全部为当次命令输出。

**H-04（配置原子写）— 结论：失败点与计划里的猜测不同。**
- live 容器 `touch /app/h04-probe.tmp` → `Read-only file system`；`docker inspect` 确认
  `readonly=true`、`mem=1073741824`、`memswap=2147483648`、`capdrop=[]`、`user=`（空=root）。
- `/proc/mounts` 里 `/app/config.yaml` 确实是单文件 bind（btrfs rw），compose 第 48 行
  `./config.yaml:/app/config.yaml:rw`。
- 一次性容器复现（挂的是本地造的无凭据副本，真实 config.yaml 未参与）：
  `ATOMIC_RESULT fail errno=30 Read-only file system` / `INPLACE_RESULT ok, readback='inplace: yes'`。
- 即 `_write_config`（app/admin.py:1819）的 `config_path.with_suffix(".yaml.tmp")` 落在只读的
  `/app`，**在创建临时文件这一步就 EROFS**，原计划担心的 `os.replace` EBUSY/EXDEV 根本没走到。
  `docker logs | grep -ciE 'read-only file system|Errno 30|Errno 16|Errno 18'` = 0——
  失败沿异常抛给 HTTP 处理，不会以这条形式留日志。**未做**后台端到端保存演练（要动生产配置），
  所以「保存并应用在今天必然失败」是机制级推断，不是端到端实测。
- 因此 §6 决策 1 的两个选项事实已清楚：目录挂载（保住原子写，需一次性迁移宿主文件）
  vs 原地写 bind 目标（实测可用，非原子，但写前已有 `yaml.safe_load` 校验 + `config-backups` 兜底）。

**M-18（懒缩略图并发内存峰值）— 结论：这条路径不是 OOM 主因。**
- 容器内 30 路并发取未缓存原图的 `/thumbs/<rel>.webp`（签名链接，绕开 key）：
  `elapsed=2.97s status={'503': 20, '200': 10}`，`lane: workers=2 queue=8 timeout=20.0s`。
- 内存：`baseline current=411.8MiB` → 压测中采样峰值 `449.1MiB`（+37.3 MiB）；
  `memory.peak=607.1MiB` 不变。cgroup v2（`cgroup2fs`）里 `memory.peak` 只读，
  不能写 0 清零，所以增量按 0.2s 采样线程的 `memory.current` 最大值口径报。
- 探针自己生成的 10 个 webp 已删除（`cleanup: removed 10/30`），其余 20 个从未开工。
- 过程踩坑两次，都是探针自身缺陷而非产品缺陷：URL 未做百分号编码（中文文件名
  `UnicodeEncodeError` ×30）、漏掉 `.webp` 后缀（路由判非法路径 404 ×30）。

**O-01（非 root GPU）— 结论：可行，批次 6 不再有设备权限阻断。**
- `docker run --rm --user 1000:1000 --group-add 44 --group-add 105 --device /dev/dri/renderD128
  --device /dev/dri/card0 ... --entrypoint python tg-tgcollector:latest -c "from openvino import Core"`
  → `devices ['CPU', 'GPU']`、`gpu_name Intel(R) UHD Graphics (iGPU)`。
- 唯一附加要求：`HOME` 要指向可写目录，否则 OpenVINO 警告
  `Failed to create openvino_telemetry file. Please allow write access to the following directory: /`。
- 实写测试（一次性容器挂生产 `/data`，只写探针文件并即删）：uid 1000 groups `[44, 105, 1000]`
  → `/data/tmp`、`/data/thumbs`、`/data/config-backups` 全 `WRITE_OK`。
- **坑（值得单列）**：`ls -ld` 显示这些目录是 `d---------`（000，且 `/data/thumbs` 属 root:root），
  按 mode 位推断「非 root 必挂」会得出相反结论——ZFS 的 SMB ACL 与 POSIX mode 位不一致，
  判定必须以实测写为准。

**§5 剩余未清**：M-10 band 召回率（要 1000 张探针统计）、前端 H4/M3/M5/M7 两档视口几何实测、
`pip-audit` CVE 联网核对。已勾掉：L-29（批次 5）、H-04、M-18、O-01、release.sh 真实 Docker 行为。

**顺带修正**：§3 批次 7 第 1 项 T-01 原文写「当前 `unittest discover` 收集数为 0」，实际已随
`29ea14a` 完成——`python -m unittest tests.test_count_consistency` → `Ran 6 tests / OK`。

**下一批建议**：批次 6 可以开工（O-01 已解除前置条件），但 §6 决策 1（H-04 走 compose 目录挂载
还是代码原地写）和决策 5（是否非 root 化）需先拍板；本轮结论已把两条的代价写清。

---

## 20. 2026-11-26 第十轮实施记录（§6 决策 1 落地：配置改目录挂载）

机主选定「改目录挂载」保留原子写。本轮只动配置路径口径，不改 `_write_config` 的写法。

**代码（消除重复默认值）**：`app/common.py` 新增 `DEFAULT_CONFIG_PATH = "/app/config/config.yaml"`
与 `config_path()`，`CONFIG_PATH` 改为由它求值；原先五处各写一遍默认值的读取点改为调用它——
`app/admin.py:381`、`app/botproxy.py:104` 与 `:135`、`app/webapi.py:55` 与 `:440`。
`config_path()` 每次调用重读 `TG_CONFIG`：热更新与测试都在 import 之后改环境变量，
模块级常量会把旧值冻住（`tests/test_config_mount.py` 有这条行为断言）。
`botproxy._socks_proxy` 的探测列表原来只写死 `/app/config.yaml`，压根没读 `TG_CONFIG`——
这是第 6 处漂移，一并收敛。

**部署形态**：`docker-compose.yml` 的 `./config.yaml:/app/config.yaml:rw` → `./config:/app/config:rw`，
`TG_CONFIG` → `/app/config/config.yaml`；新增 `config/.gitkeep`，`.gitignore` 用
`config/*` + `!config/.gitkeep` 保证目录存在而真实配置不入库。镜像里 `/app` 只有
`/app/app` 与 `/app/requirements.txt`，挂载 `/app/config` 不会遮蔽任何模块。

**发布链路兼容**：`release.sh` 校验用配置改为 `CONFIG_FILE`（先 `$PROJECT_DIR/config/config.yaml`，
回退 `$PROJECT_DIR/config.yaml`，都没有就 `exit 1`）。存在性硬失败不是洁癖：挂载源缺失时
Docker 会建一个**空目录**挂到 `/tmp/config.yaml`，报错只剩一句 `IsADirectoryError`。

**护栏**：`tests/test_config_mount.py` 5 个类 15 项——挂载目录/`TG_CONFIG`/代码默认值三者一致、
旧单文件挂载必须消失、`app/` 里不得再有 `/app/config.yaml` 字面量、`_write_config` 真实往返
（预置半截 `.yaml.tmp`，写完后内容正确且无残留）、release.sh 的两种布局解析。
每类都带反证。**变异核对 9/9 CAUGHT**（退回单文件挂载、改成 `:ro`、`TG_CONFIG` 回退、默认值分叉、
botproxy/webapi 重新写死、`_write_config` 改原地写、去掉存在性判断、release.sh 仍挂旧路径），
逐条改红后按字节还原。

**测试计数（当次真实输出）**：`python -m unittest tests.test_config_mount -q` → `Ran 15 tests / OK`；
全量 `python -m unittest discover -s tests -q` → `Ran 845 tests in 38.278s` / `OK (skipped=3)`
（共收集 845、通过 842、跳过 3、失败 0）；`python -m compileall app -q` 通过。

**上线顺序（重要，发布不会替你做）**：发布链路只同步 `app/`、`Dockerfile`、`requirements.txt`，
**不会覆盖线上 compose**（§18 刚为此加过护栏）。所以：
1. 先发布代码——旧线上 compose 显式设 `TG_CONFIG=/app/config.yaml`，会盖掉新的代码默认值，
   单文件挂载照旧工作，不会中断。
2. 再在 NAS 上按 docs/OPERATIONS.md 迁移：`mkdir -p config && mv config.yaml config/config.yaml`，
   手工同步 compose 的两行，`docker compose config -q && docker compose up -d --force-recreate`。
3. 迁移后必须在管理台改一处设置并确认保存成功——§19 说的「端到端演练未做」只有这一步能补上。

**回滚**：compose 两行改回 + `mv config/config.yaml config.yaml` + recreate 即可；代码默认值不必
回退（compose 始终显式给 `TG_CONFIG`）。

**首次发布被镜像门禁拦下（这就是它存在的意义）**：本地 `Ran 845 / OK (skipped=3)` 全绿，
候选镜像里 `Ran 845 tests` → `FAILED (failures=3, skipped=1)`，全部落在
`tests/test_release_flow.py`——该模块 `@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'))`，
Windows 上整类跳过，**从没在本地跑过**。原因就是我加的 `CONFIG_FILE` 硬失败：
测试合成的项目目录里只有 `release.sh`，没有配置文件，于是 `validate_phase` 在
`docker tag prev-$TS` 之前退出，回滚断言自然抓不到 `docker tag ... latest`。

修法不是放宽 release.sh（生产上缺配置就该停），而是让夹具反映真实部署：
`scenario(failure, layout)` 支持 `dir` / `legacy` / `none` 三种布局，
新增 `test_both_config_layouts_reach_the_build`（两种布局都要走到 `docker build`）与
`test_missing_config_fails_before_touching_image_state`（缺配置必须在 build/tag/run 之前失败）。
模块 docstring 记下这条盲区：本机 `bash` 是 WSL 存根，放宽跳过只会得到 3 个假失败；
用 Git Bash 试跑时 `-v a:b:ro` 又被 MSYS 参数转换改成 `a;b;ro`，`app.preflight` 夹具对不上，
**这个模块的权威执行环境只有候选镜像**。单独验证 shell 逻辑改为直接跑那 3 行解析：
`dir → RESOLVED <root>/config/config.yaml`、`legacy → RESOLVED <root>/config.yaml`、
`none → rc=1 No config.yaml in <root>`。

**测试计数（当次真实输出）**：修复后本地全量 `Ran 847 tests in 32.906s` / `OK (skipped=5)`
（共收集 847、通过 842、跳过 5——新增 2 项都在 posix-only 的类里，所以通过数不变）。

**第二次发布成功**（`tg-tgcollector:release-20261126T021425`）：镜像门禁
`Ran 847 tests in 29.938s` / `OK (skipped=1)`（共收集 847、容器内通过 846、跳过 1），
`Release complete`，切换后容器 `health=healthy`、`restarts=0`、`readonly=true`、`oom=false`，
运行镜像 ID 与候选一致；`/`、`/admin/login`、`/gallery`、`/healthz` 全部 200。
容器内实测 `CONFIG_PATH= /app/config.yaml`、`DEFAULT= /app/config/config.yaml`、
`exists True False`——**代码已上新、部署仍是旧布局，靠 compose 显式 `TG_CONFIG` 兜住**，
这正是 §20 开头说的「先发布、后迁移」顺序成立的原因。`/app/config.yaml` 仍是单文件
btrfs bind（rw），线上 compose 第 44/48 行未被发布改动。
顺带发现两处门禁口径问题：`model_check` 步骤没带 `--device /dev/dri`，验证容器里
`available_devices` 只剩 CPU，模型校验并不覆盖 GPU（已在 OPERATIONS 记下）；
失败那次留下的暂存目录 `releases/20261126T020924802303Z`（113M）与
`release-20261126T020934`/`release-20261126T021020`/`prev-20261126T021020` 三个标签
已在确认后删除（2026-11-26）：删前核对过暂存目录只有 `Dockerfile docs release.py release.sh
requirements.txt tests vendor`、不含任何 `config.yaml`/`.env*`，且 `prev-20261126T021020`
与 `prev-20261126T021425` 同为 `f65ca03b678f`——只解标签、不动镜像，回滚目标仍在。
删除后 `releases/` 为 0，镜像表剩 `latest`+`release-20261126T021425`（`ff51a4790faf`，运行中）
与 `prev-20261126T021425`，容器 `health=healthy`、`/healthz` 与 `/gallery` 均 200。

**仍未做**：~~NAS 侧迁移与端到端保存验证~~（2026-11-26 已闭合，见 §21）；
批次 6 的其余项（O-01/O-02/O-03、M-09 CSRF、M-28 `/images` 白名单、M-07 host key）。

---

## 21. 2026-11-26 第十一轮实施记录（NAS 配置目录迁移 + 端到端落盘验证）

§20 末尾那条「仍未做」已闭合：线上 `config.yaml` 迁进 `config/`、compose 同步、容器重建，
并在真实挂载上跑了一次生产同段的保存。全程只有 recreate 那几秒中断。

**动手前的口径**：迁移前 sha256 记为 `config.yaml` = `569b6806da3abafd…39116d1`、
`docker-compose.yml` = `9f8bdadb31864599…b855ba33`，compose 备份为 `docker-compose.yml.bak-h04`。
线上一共只改两行（`TG_CONFIG` 与 volumes），先 `docker compose config -q` 出 `COMPOSE_VALID` 再重建。

**重建后的实测**（`docker compose up -d --no-build --force-recreate tgcollector`）：

```
health=healthy restarts=0
/dev/mapper/…-0 /app/config btrfs rw,relatime,…   ← 目录挂载，不再是单文件 bind
TG_CONFIG=/app/config/config.yaml
---------- 1 1000 1001 6779 Nov 23 12:34 /app/config/config.yaml
/app/config.yaml: No such file or directory       ← 旧挂载点随 recreate 消失
sha256sum → 569b6806da3abafd…39116d1              ← 与迁移前同一份内容
```

`ReadonlyRootfs=true` 仍在，`ls -l` 那串 `----------` 是 NAS 上 ZFS/btrfs ACL 与 POSIX mode 位
不一致的老现象（§19 记过），不能当权限结论——所以直接跑真实写入。

**端到端落盘**（这次是真正的验证，不是 `touch` 探针）：在容器内用生产同一个
`AdminServer._update_config`（读 → 恒等 mutator → `yaml.safe_dump` → 校验 → 备份 → `tmp + os.replace`）
跑一遍，`loop=None` 让 reload 回调短路，其余整条写路径原样执行：

```
SAVE ran: same_bytes=False before=569b6806da3a after=95a9ae557094
FINAL sha=569b6806da3a match_original=True size=6779 tmp_leftover=[] config_backups=10
```

即 §19 的 `errno=30 Read-only file system` 已不再出现，临时文件写完即被 `os.replace` 收走、无残留，
`/data/config-backups` 轮转到 10 份。`same_bytes=False` 是 `yaml.safe_dump` 重写带来的排版差异
（线上这份只有 1 行注释：`comments 1 keys 13 len_in 5123 len_dump 5068 equal False`），
不是数据丢失；脚本随后按原始字节原子写回，所以线上配置仍是 `569b6806…`。

**运行进程侧**：约 10 秒后日志出现 `运行配置已热更新`（app/main.py:1483 的 `config_watch_task`
比较 `CONFIG_PATH.stat().st_mtime_ns`），证明正在跑的采集器读的就是新路径；启动日志里频道解析、
历史补采全部正常。近 25 分钟日志 `traceback=0`、`read-only file system=0`、`配置热更新失败=0`、
`[ERROR=0`，四条路由 `/`、`/admin/login`、`/gallery`、`/healthz` 全 200。

**顺手修**：`scripts/gpu_config_bench.py:181` 的 `--config` 默认值原来写死 `/app/config.yaml`，
迁移后会在容器里指向不存在的文件；改成解析 `app.common.config_path()`，口径归一。

**没做的**：浏览器里点「保存并应用」的真人工路径未跑（上面用的是同一段落盘代码 + watcher 实证，
覆盖的是失败模式本身）；`release.sh` 的 `model_check` 仍缺 `--device /dev/dri`（§20 记的 GPU 盲区）。

## 22. 2026-11-26 第十二轮实施记录（批次 6 · 安全加固，O-01/O-02 待 NAS）

**本轮范围**：批次 6 中不依赖容器环境的 5 项（O-03、M-09 CSRF、M-28、M-07+O-06、O-04+H-02）全部落地，
每项都做了「把护栏改回脆弱形态 → 测试必须变红」的变异核对。O-01（非 root）与 O-02（cap_drop/pids_limit
等）需要在线上实测，留在本批最后一节，不在本地凭空写数字。

**测试计数（本地实跑，非推断）**：`python -m unittest discover -s tests -q` → `Ran 928 tests / OK (skipped=5)`。
本轮新增 5 个模块合计 81 项：`test_botproxy_auth` 28、`test_csrf_session_bound` 20、`test_release_hostkey` 17、
`test_images_extension_allowlist` 8、`test_build_context_ignore` 8，逐模块单跑均 `OK`、0 失败 0 跳过。

**O-03 botproxy fail-closed**：`_check_proxy_auth` 原判定 `if not enabled or not token: return`——没配
`auth_token` 等于把 `0.0.0.0:59311 → api.telegram.org` 的跳板开放给整个局域网。现在无密钥即 `503`，
只有配置里**显式**出现 `auth_enabled: false` 才允许无鉴权运行并记一条 WARN（区分「忘了填」与「就是不设防」）。
2026-11-26 NAS 只读实测线上这份是 `auth_enabled: false` + 32 位 token（`env_token_len 0`），
`test_current_install_shape_still_serves` 钉住该形态，所以本改动不会把现有部署打成 503。
`?proxy_key=` 查询串取消（零消费者，grep 只有定义处）；`_forward` 里鉴权仍在最前，
用一个格式非法的 Bot Token 请求验证「坏 token 也拿不到 503 之外的响应」，防止绕过。
读盘改为按 `(路径, mtime_ns, size)` 签名的共享缓存，`_proxy_auth_config` 与 `_socks_proxy` 共用一份解析结果；
测试用包装 `Path.read_text` 的计数器证明「3 次请求 × 2 个读取方 = 只读 1 次盘」，并验证改完 token 下一次请求立即生效。
`app/gallery_html.py` 两处把 api key 拼进 URL 的残留一并消除（`api()` 改发 `X-API-Key` 头；
`/api/gallery/delete` 本就走管理会话 Cookie，不再带 key）——`sessionStorage['tg-api-key']` 全仓无人写入，是纯泄漏面。
webapi 读取侧的 `?key=` 回落**保留**：`<img src>` 带不上请求头，且 `docs/OPERATIONS.md` 与
`tests/test_comments_and_api_key.py` 都以现状为口径；砍它属于对外链接破坏性变更，留给机主单独拍板。
变异核对 8/8 CAUGHT（fail-open 回来、query 回落、缓存签名失效、503→401、鉴权挪到 token 校验之后、
不留 WARN、前端两处 `?key=` 复原），还原后两文件字节一致。

**M-09 CSRF 会话绑定**：`AdminServer.__init__` 的 `self.csrf_token = secrets.token_urlsafe(32)` 是进程级常量，
所有会话同值、重新登录不轮换。改为 `session_csrf(credential) = HMAC(csrf_seed, "csrf|" + credential)`：
credential 取会话 cookie（先 `_verify_session_token` 验签），无 cookie 时取显式 `Authorization` 头，
两者都没有则返回空串且 `_check_csrf` 直接拒绝——不留「两边都空即通过」的洞。服务端仍然无状态，
不需要 session→token 表与过期清理。改动面：`app/admin_web.py` 里 12 处 `server.csrf_token` → `_csrf(request)`、
27 处 `_check_csrf(form)` → `_check_csrf(form, request)`、`_render_validation_fragment` 增加 `request` 关键字参数。
`tests/test_admin_*` 的桩 server 各加一行 `session_csrf()` 返回其常量令牌（桩不建模会话，真实派生由新模块覆盖）。
变异核对 5/5 CAUGHT（令牌与会话无关、两边都空即通过、过期 cookie 仍派生、校验退回比较进程种子、重新导出进程级 `csrf_token`）。

**M-28 / M-07+O-06 / O-04+H-02**：`/images` 挂载换成 `LibraryStaticFiles`，非白名单扩展名直接 404
（`.svg` 刻意排除——可内嵌脚本形成同源 XSS），名单收敛到 `app/common.py:IMAGE_EXTENSIONS` + `is_image_name()`，
`app/indexer.py`、`app/thumbs.py`、`app/webapi.py` 的三份重复写法删掉，棘轮只报「集合字面量里 ≥2 个受控扩展名」
以免误伤单个 `.webp` 缩略图后缀。release.py 的 SSH 走 `load_system_host_keys + load_host_keys + RejectPolicy`，
配 `--show-host-key` / `--trust-host-key --expect-fingerprint`（带外指纹核对、0600 原子写 known_hosts、
比对时忽略 `ssh-keygen` 不带 `=` 补位的差异），密钥观测与接入两条路径都在 `getpass` 之前返回——不发密码、不改线上。
`.dockerignore` 补齐凭据段并与 `.gitignore` 双向对齐（新发现：`tgbot-token.txt` 原先不在 `.gitignore` 里）；
根目录零引用的 `.botproxy_auth_token.txt` 移入 `data/legacy/`（可逆处置，非删除），`data/legacy/` 加进 `.gitignore`。

**发布链路补洞**：`ROOT_FILES` 加 `.dockerignore`、`.gitignore`，`release.sh` 为点文件单开一条挂载循环
——`"$STAGE"/*` 不匹配点文件，光加上传清单会让镜像门禁 `FileNotFoundError`。副作用已核对：stage 里的
`.dockerignore` 会成为构建上下文的一部分，但排除表只涉及凭据/数据/缓存，`app`、`requirements.txt`、`vendor/`
都不在其中，且 `test_build_context_ignore.py` 会断言 Dockerfile 的 COPY 源不被排除。
`test_release_readiness.py` 的第三方包白名单原本把 `import release`（tests/test_release_hostkey.py 用）判成镜像缺包，
现在改为从 release.sh 的 `-v "$STAGE/x.py:/app/x.py:ro"` 推导「仓库根模块」名单——挂载一删就红，不写死字符串。

**本轮未做、下一轮处理**：O-01 非 root 化与 O-02 的四项数值（见 §23，已闭合）、M-09 尾部的 CSP
去 `unsafe-inline`（仍未做）、本批的提交与 push（push 需一次授权）。

## 23. 2026-11-26 第十三轮实施记录（批次 6 收尾 · O-01/O-02 容器加固，已发布 NAS）

**范围与授权**：批次 6 最后两项——O-01 非 root 化（机主答复「做，含线上 recreate」）、O-02 的
`cap_drop: [ALL]` + `pids_limit` 落地并**实测**评估 `memswap_limit` 与 `stop_grace_period`。
所有数字取自 NAS 上的真实观测：内核 6.18.18 + cgroup v2 直接暴露 `pids.peak` / `memory.peak` /
`memory.swap.peak`，比采样可靠（采样必然漏峰），镜像内没有 `ps`，线程数只能靠 pids 计数。

**三项数值的实测依据**：
- `pids_limit: 256`——单进程 GPU 推理叠加 32 路并发解码的峰值 `pids.peak=52`（空闲服务 20）；
  容器内一次起 400 个并发子进程时只放出 236 个，其余 `BlockingIOError [Errno 11]`，说明它仍是有效闸门。
- `memswap_limit: 2g`——分类批量推理把 `memory.max`（1 GiB）顶满并溢出约 398 MB 进 swap。
  把 memswap 收成与 mem 相等（等价禁用 swap）时，同一探针在 CLIP 加载阶段直接被杀，`docker run`
  退出码 **137**；保持 2 GiB 时 `oom_kill=0`。Docker 在缺省时的 `MemorySwap=2×mem_limit` 恰好等于 2g，
  所以这不是收紧，而是把隐式默认钉成声明。
- `stop_grace_period: 30s`——用「忽略 SIGTERM 的进程」对比实测：配 30s 时 `docker stop` 耗时约 30s，
  不配约 10s（Docker 默认），都在超时点被 SIGKILL。Docker 28.5.2 的 `docker inspect` 已不再导出该字段
  （Go 模板 `map has no entry`），只能靠 compose 声明 + 行为实测，写不出回读断言。
  **真实应用侧结论（新发现，已补进批次 7）**：线上 `docker compose stop` 只用 **0.643s**、退出码 **143**
  （SIGTERM 默认处置）——`app.main` 没有优雅停机处理器，30s 宽限期目前是空上限。

**镜像侧的硬耦合（做之前没人说过）**：stage 目录里的源码经 SFTP 落到 ZFS 后模式位是 `000`，
`COPY` 只带模式位不带 ACL，于是镜像里 `/app/app/*.py` 全是 `----------`。root 时代靠
`CAP_DAC_OVERRIDE` 读得通；一旦 `cap_drop: [ALL]`（实测连 root 自己都读不到源文件）或换成 uid 1000，
应用在 import 阶段就 `PermissionError: '/app/app/__init__.py'`。所以 Dockerfile 补了
`RUN chmod -R a+rX,u+w /app/app /app/requirements.txt`，且必须排在 `COPY app` 之后、GPU deb 层之后
（实测把 chmod 前置会让 112 MB 的驱动层重跑）。compose 侧同时加 `user: "1000:1000"` + `USER 1000:1000`
+ `tgapp` 账号（HOME=`/home/tgapp`，根文件系统只读所以 telemetry opt-out 文件必须构建期预置）。

**过程中修掉一个真实回归**：候选镜像的发布校验第一次跑到 `app.preflight` 就 exit=1——
`sqlite3.OperationalError: unable to open database file`。根因不是非 root 本身，而是
`shutil.copy2` 把在线备份的 `000` 模式位一起搬进 tmpfs：ZFS 上靠 ACL 还能读写，搬到没有 ACL 的
tmpfs 就是真的不可读写，root 的 DAC_OVERRIDE 一直在掩盖它。改为 `preflight.stage_copy()`（只搬字节 +
`os.chmod(dest, 0o600)`）。同一形态在 `app/admin.py`、`app/ai_validation.py`、`app/webapi.py` 的三处
`copy2` 都是 ZFS→ZFS（同数据集、ACL 继承），不受影响，已逐个核对。

**护栏（含变异核对）**：`tests/test_container_hardening.py` 15 项——cap_drop/user 与镜像 chmod 的
耦合规则、chmod 必须晚于 `COPY app`、三处 uid/gid（compose `user:` / `useradd --uid` / `USER`）一致、
`group_add` 在 uid 1000 下仍是 GPU 设备权限唯一来源、pids/memswap/grace 的实测阈值，以及
「把 cap_drop+user 撤掉后规则必须翻假」等 4 组反证；`tests/test_preflight_copy_mode.py` 5 项——
把源文件 chmod 成 `0444`（posix/Windows 语义一致的中间态）验证副本权限由 `stage_copy` 自己定，
演练 `validate()` 端到端仍能过；变异核对：改回 `shutil.copy2` 后 **1/1 CAUGHT**
（`ValidateDrillTests` 变红），随即恢复。

**测试计数（按命令输出原样）**：本地 `Ran 948 tests … OK (skipped=5)`＝共收集 948 / 通过 943 / 跳过 5；
候选镜像门禁 `Ran 948 tests … OK (skipped=1)`＝共收集 948 / 通过 947 / 跳过 1。差额 4 项是
posix/图形环境的条件跳过（`tests/test_release_flow.py` 整类在 Windows 恒跳过）。

**发布与线上复验**：`--validate` 第一次 exit=1（上面那个回归），修复后二次 validate exit=0
（stage `20261126T034050753798Z`，候选 `tg-tgcollector:release-20261126T034103`）；`--switch` exit=0，
镜像保留清理移除 `prev-20261126T021425`。切换前先确认候选镜像在「生产形态」下的实测：
`--read-only --cap-drop ALL --memory 1g --memory-swap 2g --pids-limit 256 --cpus 1 --group-add 44/105
--device /dev/dri/*` + 真实 `config/`、`data/`、图库、`tgbot-token.txt:ro` 挂载 → **failures=0**
（`/data/tgbot-token.txt` 的 `EROFS` 是 `:ro` bind 的预期行为，应用只读它：`app/notify.py:293`）。
线上 `docker inspect`：`user=1000:1000`、`capdrop=[ALL]`、`mem=1073741824`、`memswap=2147483648`、
`pids=256`；容器内 `CapEff=0000000000000000`、`NoNewPrivs=1`、`Seccomp=2`、`uid=1000 groups=[44,105,1000]`、
`available_devices=['CPU','GPU']`；`health=healthy`、`RestartCount=0`、`OOMKilled=false`；
`/`、`/admin/login`、`/gallery`、`/healthz` 均 200；`--force-recreate` 全程 1.006s；日志里频道解析与
历史补采正常推进（Telegram 会话在 uid 1000 下可用）。线上 compose 改动前已备份为
`docker-compose.yml.bak-o01o02`（md5 `833f638fe36f14bdca1c709ac0c2a866`），本次两个发布暂存目录与
NAS 侧探针脚本已清理。

**回滚**：镜像层 `python release.py --rollback`（回到 `prev-20261126T034103`，仍是 root + 默认能力）；
compose 层用 `docker-compose.yml.bak-o01o02` 还原后 `docker compose up -d --no-build --force-recreate`。
顺序要求：收紧权限必须「新镜像先行」，回滚则相反——老镜像的代码树是 `000`，配上新 compose 会起不来。

**批次 6 遗留**：M-09 尾部的 CSP 去 `unsafe-inline`；SIGTERM 优雅停机（已补进批次 7）；
`release.sh` 里 `MEMORY=$(compose config … mem_limit …)` 已成死变量（验证预算改用 `VALIDATE_MEM`，
注释口径已与 docs/OPERATIONS.md 对齐）；`release.sh` 的 `model_check` 仍不带 `--device /dev/dri`
（模型门禁 ≠ GPU 门禁）；§5 的 M-10 band 召回率、前端两档视口几何实测、`pip-audit` CVE 联网核对。

---

## 24. 2026-11-26 第十四轮实施记录（批次 7 · 第 1 项 SIGTERM 优雅停机）

**根因（先纠正批次 6 的归因）**：143 不是「PID 1 忽略信号」。compose 第 20 行 `init: true` 让 docker-init 占住 PID 1，它会把 SIGTERM 转发给主进程；python 主线程对该信号仍是 `SIG_DFL`，所以 0.643s 内当场退出。应用侧确实无人接信号：uvicorn 跑在后台线程（`app/webapi.py` 的 `start_webapi`），`capture_signals` 只在主线程生效；telethon 1.45 的 `run_until_disconnected` 不安装任何信号处理器。没有 `init: true` 时才会是另一种表现（PID 1 的 `SIGNAL_UNKILLABLE` 忽略 SIGTERM → 宽限期耗尽 → 137），这也解释了批次 6 「配 30s 与不配都各在超时点被 137 收走」那组对照。

**结构**：状态机放新模块 `app/shutdown.py`，`app/main.py` 只做接线。理由是 `app.main` 模块级就有 `ensure_dirs()` + `load_config()`，Windows 上 `CONFIG_PATH` 解析成仓库外的 `\app\config\config.yaml`，测试里根本 import 不进来——这正是 T-04 要还的债。把可测的逻辑挪进只依赖 asyncio 原语的 `app/shutdown.py`，新测试直接 import 真类，而不是再造第 4 个 AST+exec。

`ShutdownGate` 四件事：
- `install(loop, signals)`：优先 `loop.add_signal_handler`（posix，能打断 `epoll` 等待），环境不支持时回退 `signal.signal`。回退路径在 Windows 也装得上，但 Windows 的 `os.kill(SIGTERM)` 是 `TerminateProcess`，不走 Python 处理器——真信号端到端测试因此用 `signal.raise_signal()` 在**同进程内**发信号，跨平台都是真路径。
- `begin(reason, job_names, cancel_job, disconnect)`：幂等（二次调用返回 False），取消具名任务与断连各自的异常都被隔离并 `log.warning`，不能因为一个取消失败就跳过后续停机。
- `reject(jobs, label, persist, detail)`：置位后 `start_background` 一律拒收——`coroutine.close()` 关掉协程、写 `state: "cancelled"` 再落盘，避免留下永久 `running` 的僵尸条目。排队中的 heavy 任务在**取锁前后各查一次**：拿到锁才排到队的，标记为「容器停机时仍在排队」。
- `drain(lock, timeout)`：直接等 `HEAVY_TASK_LOCK` 释放，复用 M-03 的语义（`to_thread` 被 shield 包住，锁释放即代表线程真跑完），不再另设任务登记表。返回 `idle`/`drained`/`timeout`，超时也继续停机——闸门保证「能收尾」，不保证「必须收尾」。

`until_stopped(primary)` 替代裸 `await CLIENT.run_until_disconnected()`：`asyncio.wait(FIRST_COMPLETED)` 同时等主连接与闸门事件，否则信号处理器只置了位、事件循环还堵在 telethon 的连接等待上，宽限期照样耗尽。主连接的异常仍然冒泡（保持原有的「主连接炸掉 → 退出交给 Docker 重启 → 发告警」路径）。

**预算**：`DRAIN_SECONDS = 12`，护栏 `test_drain_budget_stays_inside_the_container_grace_period` 从 compose 读出 `stop_grace_period` 并钉住 `DRAIN_SECONDS × 2 <` 它（12s 收尾 + admin/cancel/disconnect/checkpoint 的余量）。把预算改成 60s 会被判红（已做变异核对）。

**收尾顺序**（`main()` 的 `finally`，异常退出走同一套）：置闸门 → 停 admin 服务 → `drain(HEAVY_TASK_LOCK)` → 取消 `RESIDENT_TASKS`/`DYNAMIC_TASKS` → `CLIENT.disconnect()` → `await asyncio.to_thread(DB.checkpoint, "TRUNCATE")` → `DB.close()`。checkpoint 单独包 `try`（失败只记日志，下次启动自行恢复 WAL），`DB.close()` 刻意放在它**外面**——这条由 `test_checkpoint_failure_cannot_skip_closing_the_database` 用 AST 钉住。

**测试**：`tests/test_graceful_shutdown.py` 共收集 14 项、通过 14、跳过 0（`Ran 14 tests ... OK`）。四组：`GateBehaviorTests` 6 项走真类真事件循环（真 SIGTERM 置位、begin 幂等与取消异常隔离、reject 两段式、drain 三态、`until_stopped` 0.2s 内被唤醒且主连接异常冒泡、收尾预算）；`MainWiringTests` 5 项对 `app/main.py` 源码做 AST 断言；`RealProcessSignalTests` 1 项子进程真发信号，断言 `heavy-finished`/`primary-released`/`drain:idle`/`installed=SIGTERM`/退出码 0；`WiringRegressionTests` 2 项变异核对，5/5 CAUGHT。受影响模块 `test_background_control`+`test_logic_audit`+`test_db_maintenance_locks` 合跑共收集 44、通过 44、跳过 0。全量 `python -m unittest discover -s tests -q`：**共收集 964，通过 959，跳过 5，失败 0**（`Ran 964 tests in 37.924s / OK (skipped=5)`；上批基线 948）。

**接线过程中真实抓到的问题（不是测试噪声，均已修）**：
1. `test_main_async_paths_use_to_thread` 判红收尾段的同步 `DB.checkpoint("TRUNCATE")`——按既有口径改成 `await asyncio.to_thread(DB.checkpoint, "TRUNCATE")`（15k 行的库上 TRUNCATE 不是零成本，收尾这一刻卡住事件循环会挤掉宽限期）。
2. `test_background_control` 3 项、`test_logic_audit` 1 项 `NameError: SHUTDOWN_GATE`：这两个模块用 AST+exec 抽 `start_background` 跑，替身 globals 里没有新全局。处置是注入**真的** `ShutdownGate()` 而不是塞一个 `None` 桩——被抽出来的函数现在真的会读闸门，桩会让「停机拒收」这条路径在测试里失真。
3. `test_reject_...` 用例里 `persist=list.append` 直接当无参回调传给 `reject()` → `TypeError`；`reject` 的契约是 `persist()` 无参调用，用例改成 `lambda: persisted.append(...)`。
4. 变异靶子踩坑：`close_inside_checkpoint_try` 的靶子 `await asyncio.to_thread(DB.checkpoint, "TRUNCATE")` 在 main.py 出现两次（3114 维护窗口、3815 收尾），`replace(...,1)` 改到了第一处，护栏对着未变异的收尾代码放行——看起来「5/5 CAUGHT」实为 4/5。靶子补上缩进使其唯一，并在 `_run_guardrails` 加「非 replace_all 的靶子必须恰好出现 1 次」的断言，防止同类静默失效。

**明确未做（诚实记录）**：NAS 侧真实 `docker compose stop` 的耗时/退出码未复验——重启线上容器属需授权操作，本轮证据只到本机子进程真信号；本项要等下次发布或一次性 recreate 才能回写（新基线预期：退出码 0、耗时含在途任务收尾但 < 30s）。`docker-compose.yml` 未改（`init: true` 与 `stop_grace_period: 30s` 保持原样）。Windows 下 `signal.signal` 回退路径能装但收不到跨进程 SIGTERM，容器（posix）走 `add_signal_handler`，不受影响。

**批次 7 下一项**：#68 路由级 ASGI 栈测试（禁 `httpx.ASGITransport`，用 `tests/test_gallery_http.py` 的 uvicorn 线程 + urllib 口径）。

---

## 25. 2026-11-26 第十五轮实施记录（批次 7 · 第 2 项 路由级全栈测试，抓出一个长期 500）

**做了什么**：按批次 7 第 2 项补「真实 HTTP 打到完整 ASGI 栈」这一层。两个新模块，口径全部沿用 `tests/test_gallery_http.py` 的 uvicorn 线程 + urllib（没有引入 `httpx`，`tests/test_release_readiness.py` 的导入白名单仍然通过）。

- `tests/test_admin_asgi_stack.py`（共收集 19 / 通过 19 / 跳过 0）：管理台没有独立的 app，`build_admin_router()` 产出的 router 由 `webapi.mount_admin_router()` 挂进唯一的 `web_app`，所以测试自己构造真 `AdminServer`（配置与数据全在临时目录）+ 跑一个 side loop 线程（`_run_async` 需要），再挂载路由、启 uvicorn、`urllib` 打进去，`tearDown` 按快照还原 `routes[:]`。覆盖：未登录的页面/API 两种不同语义（页面 200 回登录卡片、`/api/status` 401 JSON）、`/api/tg/*` 只认会话 Cookie 不认 Basic、`protect_media` 对 `/admin` 的 `Cache-Control` 覆写、真登录的 `Set-Cookie` 属性（HttpOnly/SameSite/Path/Max-Age=604800）、登出撤销 Cookie、Basic 双路径、失败锁定 5 次/300s 与「无凭证浏览不计失败」、CSRF 三态（缺字段 / 换凭据 / 带对字段）、`X-CSRF-Token` 头**不被**服务端读取、成功保存真的改 `config.yaml` 并留下备份与 reload 回调、空 body 与缺 token 的提示必须可区分，以及一条 H-07 的行为验证：桩 `status_callback` 里 `time.sleep(0.45)`，管理页在线程池里慢，事件循环必须在 0.25s 内答完 `/api/health`。
- `tests/test_webapi_public_http.py`（共收集 13 / 通过 13 / 跳过 0）：`/api/tags`、`/api/categories`、`/api/random`、`/api/wallpaper`、`/api/image` 从 socket 打。覆盖标签计数的「按图去重」口径（种子里刻意给同一张图写 `ai` + `rule` 两个来源，`COUNT(*)` 的变异体会露出来）、头优先于查询串的密钥传递口径、`RequestValidationError` → 400（不是 FastAPI 默认的 422）、302 指向的签名 URL 真能取回 JPEG 字节、签名被绕过四种尝试（裸路径 / 换 sig / 越过 900s 上限 / 改大小写）全部拿不到字节、两个按 IP 的限流窗口（120/min 与壁纸 30/min）在真实 HTTP 上生效。

**抓到的真实缺陷（已修，`app/webapi.py:699`）**：`/api/random?type=<分类>` 一律 500。

```
UnboundLocalError: cannot access local variable 'pool' where it is not associated with a value
```

根因是提交 `6e7e862`（阶段6-5：异步与性能优化）：那次把「无分类」分支改成直接用 `_media_pool` 构造 `pool`，同时删掉了原先共享的 `pool = []` + `for folder in folders` 循环，却给「有分类」分支只留下了 `folders = [folder]`——于是带 `type` 参数的每一次调用都撞 `UnboundLocalError`。影响面不小：`/api/categories` 为每个目录分类生成的 url 正是 `/api/random?type=<分类>&count=1&format=json`，等于对外承诺的分类随机图一直是坏的。修复按原语义补回该分支的池子构造（`_image_files` 走 `to_thread`，与另外两条分支同一口径），`folders` 这个中间变量随之删掉。

为什么它活了这么久：`/api/random` 的既有测试只有 AST 级契约（`test_comments_and_api_key.py` 钉「哪些接口收查询串密钥」）和 `test_hotfix_regressions.py` 直接调 `webapi._rate_limit`，没有任何一条真的执行过这个 handler 的分类分支。

**变异核对**（两份脚本在 gitignore 的 `.zwork/` 下，跑完按字节还原源文件）：
- `.zwork/mutate_admin_stack.py`：10/10 CAUGHT（中间件不再覆写 `/admin`、CSRF 改读头、`_csrf` 改 Basic 优先、无凭证也算失败、锁定阈值放宽到 50、Cookie 不再 HttpOnly、令牌退回进程内静态值、保存不校验 CSRF、页面 handler 改回 `async def`、`/api/tg` 接受 Basic）。
- `.zwork/mutate_public_http.py`：11/11 CAUGHT（含 P1「把分类分支退回只设 folders」——正是上面那个真实 500 的复现）。
- 两个脚本都带「靶子必须恰好出现一次」的前置断言，避免 §24 记录的那种 `replace(...,1)` 命中错误调用点、护栏对着未变异代码放行的静默失效。

**全量**：`python -u -m unittest discover -s tests -q` → **共收集 996，通过 991，跳过 5，失败 0**（`Ran 996 tests in 45.651s / OK (skipped=5)`；上一基线 964，新增 19+13）。新模块单独跑：`tests.test_admin_asgi_stack` 共收集 19 / 通过 19 / 跳过 0；`tests.test_webapi_public_http` 共收集 13 / 通过 13 / 跳过 0。

**顺带钉住的两条契约（不是 bug，是实际语义）**：
1. `app/static/ui-http.js` 支持把令牌放进 `X-CSRF-Token` 头，但 `_check_csrf` 只读表单字段 `csrf`。目前没有任何页面用 `csrfToken` 选项提交管理台 mutation，所以两端还没接错；`test_csrf_header_alone_is_not_accepted` 把现状钉住，将来要让头生效必须显式改这条用例。
2. 图库网关的前缀匹配区分大小写：`/IMAGES/x.jpg` 不会进 `protect_media` 的门禁分支，但也匹配不到 `StaticFiles` 挂载点，实测返回 404——两种结果都拿不到字节，属 fail-closed，无需改动。

**明确未做（诚实记录）**：`webapi` 仍有大量路由未走真实 HTTP（`/api/gallery*` 的分页与筛选、`/api/stats/analytics`、`/api/tg/*` 的登录流、`/admin/junk/*` 与 `/admin/similar/*` 的写路径、`/admin/ai-classify/test` 这类需要推理设备的重接口）——本轮只按批次 7 第 2 项点名的公开面 + 管理台鉴权面收口。`/api/random?type=` 的修复只在本地验证，**尚未发布到 NAS**，线上仍是 500，需要单独授权走一次发布。

**批次 7 下一项**：#69 CI 最小流水线（T-09），阈值按本轮真实数字定（共收集 996），并且 `ruff` 本机未安装——`F821`/`F841` 恰好就是本轮这个 500 的类别，值得进流水线。

---

## 26. 2026-11-26 第十六轮实施记录（批次 7 · 第 4 项 CI 最小流水线 T-09）

**做了什么**：新增 3 个文件、清掉 16 个文件的死导入，把「改完代码要等 NAS 构建才知道红不红」这段空窗补成 push 即验。运维侧口径见 [OPERATIONS.md · 持续集成](docs/OPERATIONS.md)。

- `.github/workflows/ci.yml`：四个互相独立的作业——`lint`（`ruff==0.17.6`，版本 pin 死：判定集会随代际变化，「本地绿 CI 红」会把人引去改代码而不是查版本）、`tests`（Python 3.12 + 镜像同款 apt 运行库 + `pip install -r requirements.txt` + 收集数断言 + `python -m unittest discover -s tests -q`）、`ui`（`node tests/gallery_race.cjs`）、`audit`（`pip-audit -r requirements.txt`）。触发 = push/PR 到 `main`、手动、每周一 `18:30 UTC` 定时；`permissions: contents: read`，无 secrets、不部署、不构建生产镜像（`vendor/gpu/*.deb` 不入库，上下文本来就不完整）。
- `ruff.toml`（新）：`select = ["E9", "F"]`、`line-length = 120`、`target-version = "py312"`，排除 `data/`、`vendor/`、`clip_model/`、`.zwork/` 等非源码目录。
- `tests/test_ci_collection_floor.py`（新，共收集 2 / 通过 2 / 跳过 0）：`MIN_COLLECTED = 950` 与判定函数的**唯一来源**，既当用例跑（本地全量 + 候选镜像门禁），也可当独立进程跑（CI 用它，退出码非 0 即红）。
- `.dockerignore`：补 `.github/` 与 `ruff.toml` 两条「不参与构建」；`tests/test_build_context_ignore.py` + `test_release_readiness.py` + `test_config_mount.py` 三个模块共收集 34 项、通过 34、跳过 0。

**为什么阈值不是原文的 280**：本轮实测本地 `discover -s tests` **共收集 998、跳过 5、通过 993**（`Ran 998 tests in 46.4s / OK (skipped=5)`，其中 998 已含本模块自身 2 项）。280 是批次 2 时代的数字，早已作废；取 950 留 48 项余量，允许「合并前删几个冗余用例」，拦的是塌方式减少而不是质量线。

**两处落点而不是一处**：`unittest discover` 在**一个用例都没收集到**时打印 `Ran 0 tests` 并返回 0，门禁会把它读成全绿。把下限写成套件内的用例只能覆盖「用例被批量删除」，覆盖不了「discover 本身坏掉」——那种情况下这条断言会随所有用例一起消失。所以 CI 额外用独立进程跑同一份判定。

**lint 的取舍（不是「风格不重要」）**：全规则画像 2073 项 = `E501` 1959（按 120 列仍剩 443）+ `F401` 16 + `F841` 3 + `F811` 1 + `E402` 27 + `E702` 21 + `B904` 18 + 其余；`F821` 为 0。F 组是本轮唯一真实造成过线上缺陷的类别（`6e7e862` 让 `/api/random?type=` 的 `pool` 在分支里未绑定 → 公开接口长期 500，见 §25）。清零后 `ruff check .` = `All checks passed!`，门禁**从第一天就是绿的**，拦新引入的而不是早就在的；行长与风格类另起一轮，否则会把几个批次的安全改动混进同一个 diff。

**清掉的 20 项 F**：`app/` 6 处（`admin.py` 两个函数里的 `import yaml`——`_update_config` 才是真正写配置的地方、`ai_classify.py` 与 `nude_detect.py` 的 `threading`、`channel_guard.py` 的 `time`、`junk_detect.py` 的 `logging`、`main.py` 的 `datetime`/`timezone`（`timedelta` 仍在用，只删前两个）与 `generate_thumbnails()` 里冗余的 `from pathlib import Path`）；`tests/` 14 处（F401 9 + F811 1 + F841 3，其中 `test_admin_page_routes.py` 是模块级与 `setUp()` 各 import 一次 `tempfile`，删函数内那条）。删之前逐个用 AST 确认目标函数体内没有别的引用点，`test_ui_control_scoping.py:246` 与 `test_junk_log_limit.py:73` 两条 F841 分别按「纯函数调用整行删掉」和「保留调用、去掉绑定（它仍是"渲染不抛异常"的冒烟）」处理。行尾未被改动（16 个文件仍全是 CRLF，`grep -c $'\r'` 与 `wc -l` 相等）。

**变异核对 6/6 CAUGHT**：

| 变异 | 期望 | 实测 |
| --- | --- | --- |
| `MIN_COLLECTED` 抬到 5000 | 独立进程 rc=1 | `FAIL: 共收集 998 项，低于下限 5000…` |
| pattern 匹配不到任何文件（discover 空跑的原始形状） | 判红且 `loader.errors` 为空 | 套件内 `test_floor_rejects_a_silent_empty_discovery` 通过 |
| 临时写入 `return pool_not_bound_anywhere` | ruff rc=1 且报 `F821` | `Found 1 error.`（还原后回到 `All checks passed!`） |
| `PYTHON_VERSION` 改 3.11 | 口径断言 rc=1 | `Dockerfile 已换 Python 版本，CI 的 env.PYTHON_VERSION 要同步改` |
| 把 `imageRequestId` 整体改名 | node rc≠0 | rc=1（抠段失败 → `ctx.loadImages is not a function`） |
| 只删 `if(requestId!==imageRequestId||…)` 里的序号守卫 | node rc≠0 | rc=1 `AssertionError [ERR_ASSERTION]`——这条才是**语义级**证据：陈旧响应真的会写回列表 |

工作流本身的可执行部分逐条核过：YAML `yaml.safe_load` 通过（4 作业齐全），10 个 `run:` 块全部 `bash -n` rc=0，parity grep 对当前 `Dockerfile` rc=0，`node tests/gallery_race.cjs` rc=0，`python tests/test_ci_collection_floor.py` rc=0。

**明确未做（诚实记录）**：
1. **工作流从未真实运行过**——四个作业的首次通过/失败要等一次 push 授权。`tests` 作业在 Linux 上会真跑 `test_release_flow`（5 项 `requires bash`，本地那 5 个跳过全部来自它），结果未知；同理 apt 装齐后是否还有 import 缺口，也只能由首次运行回答。
2. **`pip-audit` 本机不可验证**，依据是两条实测而不是「没试」：Windows + Python 3.14 下解析 `requirements.txt` 先撞 `RuntimeError: uvloop does not support Windows at the moment`，把 uvloop 剔掉后又撞 `onnxruntime==1.20.1` 对 3.14 无解（候选从 1.24.1 起）。Linux + 3.12 与生产镜像同口径，能解析（镜像本身就是这份 pin 装出来的），所以这条核对从建立起就只在 CI 里成立；有没有 CVE 要等首轮。
3. **一次 `errors=1` 未能复现**：本轮某次 `discover -s tests -v` 经 `| grep | head -12` 的输出末尾是 `FAILED (errors=1, skipped=5)`。之后 4 次完整重跑（`-v` 落盘、无管道截断）都是 `Ran 998 / OK (skipped=5)`，5 个时序敏感模块（`test_admin_asgi_stack`/`test_webapi_public_http`/`test_graceful_shutdown`/`test_gallery_http`/`test_lazy_thumb_lane`，共 64 项）连跑 6 轮全绿。最可能的解释是 `head` 提前关管道导致写 stdout 失败被计入 error，但**没有取到那一轮的用例名，不能当结论**；CI 的 `-q` 输出完整落盘，真复发时会直接给出名字。
4. `.ruff_cache/` **不需要**再往 `.gitignore` 里加：ruff 会在缓存目录自建 `.ruff_cache/.gitignore`（内容 `*`），`git check-ignore` 与 `git status` 都证实它已被挡住。

## 27. 批次 7 第 6 项 · L14 传输压缩重做（2026-11-26）

**走的是路径 (b)：自写 content-type 白名单，不升 pin。** 理由不是「升 pin 麻烦」，而是路径 (a) 修不了病根——判定一旦挂在 `DEFAULT_EXCLUDED_CONTENT_TYPES` 上，行为就随 starlette 版本漂移，§16 那次撤回正是本机 1.6 与镜像 0.46 两张表不同导致的。`app/http_compress.py` 只 `import gzip`（纯标准库，无任何第三方依赖），版本漂移面为零；这条差异从此不需要靠「读对方源码」来推断。

**改动清单**

| 文件 | 内容 |
| --- | --- |
| `app/http_compress.py`（新增） | `TextCompressionMiddleware` 纯 ASGI 中间件 + `COMPRESSIBLE_PREFIXES`（9 项）/`COMPRESSIBLE_DENY`（`text/event-stream`）/`MINIMUM_SIZE=1024`/`MAX_BUFFER=262144`/`COMPRESS_LEVEL=6`；`wants_gzip` 按 RFC 9110 解析 `token;q=` |
| `app/webapi.py` | L14 注释改写成「为什么不用 GZipMiddleware」的现场依据；`http_compress.install(web_app)`；`protect_media` 的缓存覆写修掉一处真实缺陷（见下） |
| `tests/test_http_compress.py`（新增 21 项） | 单元层（假下游，能精确造 `Content-Encoding` 已存在 / 206 / 204·304 / 多块流 / 超 `MAX_BUFFER` / 压完变大）+ 真 HTTP 层（uvicorn 线程 + urllib，口径同 `test_webapi_public_http.py`） |
| `tests/test_release_readiness.py` | `GZipDeferralTests` 3 → 4 项：新增「接线必须是自写中间件」+ `starlette_table_reads` 借表扫描器（含反证） |

**压缩收益（本机实测，`gzip.compress` level 6）**：`admin.css` 64237→16646（占原文 25.9%，1.0ms）、画廊 HTML 81477→21620（26.5%，1.7ms）、`admin.js` 28618→8902（31.1%，0.7ms）；level 9 比 level 6 只多省 0.6 个百分点却慢约 40%，故取 6。

**反事实核对：第一次拿到真实 HTTP 的 JPEG 数据**。用 uv 现建与镜像同 pin 的环境（`fastapi==0.115.12` → **starlette 0.46.2** 实测 `DEFAULT_EXCLUDED_CONTENT_TYPES == ('text/event-stream',)`、`uvicorn==0.34.2`、Python 3.12.14），对同一张 2,252,466 字节 JPEG 与 44,888 字节 CSS 各打两轮真请求：

| 接法 | `image/jpeg` 响应 | 该请求耗时 | `text/css` |
| --- | --- | --- | --- |
| A `GZipMiddleware(minimum_size=1024)`（批次 4 曾挂上的写法） | **`content-encoding: gzip`**，2,247,292 字节（只小 0.23%） | 145ms | gzip 13766 |
| B 自写白名单 | plain，与磁盘字节等长 | 52ms | gzip 13775 |

§16 当时只能从 0.46.1 wheel 里读出排除表来推断，现在拿到了「压了等于没压、还多烧近 3 倍时间」的直接观测。

**顺带修掉一处只有真 HTTP 才看得见的缺陷**：`protect_media` 对 `/admin*` 前缀无条件覆写 `Cache-Control: private, no-store`，把 `_serve_static` 给 6 个内容 hash 版本化资源（`admin.css` 64237、`admin.js` 28618、`admin-{ai,junk,stats,tabs}.js`，合计 **120,084 字节**）声明的 `public, max-age=31536000, immutable` 全部盖掉——批次 2 的 M2 永久缓存实际上一直失效。而 `tests/test_admin_page_routes.py:241` 早在断言 `immutable`，却因为是**直调 endpoint 绕过中间件**而从未红过。修法是只放过「`/admin` 开头且扩展名为 `.css`/`.js`」的静态资源，页面（`/admin`、`/admin/xxx`）与 `/api/`、`/images/` 的兜底语义一字未动；新护栏 `test_versioned_assets_keep_immutable_pages_stay_no_store` 双向钉（资源拿到 immutable + `Referrer-Policy` 没被一起删掉、未声明缓存头的 `/api/` 仍是 no-store）。这也是批次 7 第 2 项「路由级 ASGI 栈测试」的价值兑现：**同一处断言，换一层就打到了。**

**首轮 6 红，全部是测试写法问题而不是实现问题**——逐条记下来，因为每一条都会复发：
1. `dict(response.headers)` 把 `http.client` 那个大小写无关的 `Message` 摊成了普通 dict。uvicorn/h11 上线时把响应头统一成小写，于是 4 条 `'gzip' != None` 其实不是「没压缩」，是查不到 `Content-Encoding`。改成直接返回 `response.headers`，和真实客户端一致。定位过程中先用纯 ASGI 直调 `web_app` 打过一遍，`content-encoding: gzip` 当场就在——**先证明实现是对的，再怀疑自己的断言**。
2. `HEAD /admin.css` 实测 **405**：这些资源走的是 FastAPI `@app.get`，`APIRoute` 不会像 Starlette `Route` 那样自动补 HEAD 方法。HTTP 层拿不到 HEAD 响应，改到单元层钉「空响应体 + 已声明的 `Content-Length` 不被改写」。
3. `/images/cat/a.jpg` 实测 **403**：`protect_media` 要 `X-API-Key` / `?key=` / 有效签名三者之一，口径同 `test_webapi_public_http.py`。

**变异核对 9/9 CAUGHT**（`.zwork/mutate_l14.py`，逐条施加→跑 `test_http_compress`+`test_release_readiness`→按原始字节还原并校验一致）：

| 变异 | 抓住它的用例 |
| --- | --- |
| M1 白名单里放进 `image/` | `test_binary_and_stream_types_are_left_alone`、`test_image_response_is_forwarded_without_a_single_copy`、`test_jpeg_over_http_is_never_compressed` |
| M2 把接线改成 `pass  # http_compress.install(web_app)` | `test_css_is_gzipped_and_round_trips`、`test_gallery_page_html_is_compressed_and_byte_identical`、`test_page_script_and_json_are_compressed`、`test_self_written_middleware_is_the_only_compressor` |
| M3 压完变大也硬发 gzip | `test_small_and_incompressible_bodies_stay_plain` |
| M4 `protect_media` 恢复无条件 no-store | `test_css_is_gzipped_and_round_trips`、`test_versioned_assets_keep_immutable_pages_stay_no_store` |
| M5 `gzip;q=0` 也当接受 | `test_accept_encoding_parsing_covers_q_zero_and_wildcard` |
| M6 取消 `MAX_BUFFER` 上限判定 | `test_oversized_text_streams_out_uncompressed` |
| M7 压缩后不改 `Content-Length` | `test_multi_chunk_text_is_gzipped_with_correct_length`、`test_other_headers_survive_and_vary_is_merged_once` |
| M8 图片透传时重建消息（`dict(message)`） | `test_image_response_is_forwarded_without_a_single_copy`——钉的是 `assertIs` 消息同一性，不是「长度没变」 |
| M9 清空 `COMPRESSIBLE_DENY` | `test_binary_and_stream_types_are_left_alone` |

两处变异核对本身又逼出两条修正，都算护栏该有的效果：
1. **接线扫描器原来是正则读源码文本**，`pass  # http_compress.install(web_app)` 这种「注释掉」的改法文本里仍含关键字，会照样绿。改成 AST 找真实 `Call`（`compress_wiring`），并在 `test_scanner_is_not_vacuous` 里把「注释形式必须为 0」写成反证——和 `gzip_wiring` 当初「注释不计」是同一个口径。
2. **首轮 HTTP 图片用例用的是 64×64 纯色 JPEG（约 1KB）**，会被 `MINIMUM_SIZE=1024` 先挡下，于是 M1 在 HTTP 层抓不到（只有单元层红）。换成 320×320 `os.urandom` 噪声图（几十 KB）并在用例里显式断言 `len(body) > MINIMUM_SIZE`，白名单分支才真的被走到。同一轮里 `test_small_and_incompressible_bodies_stay_plain` 的「高熵」也从 `(i*7919)%251` 换成 `os.urandom`——前者 gzip 后仍有 322/4000，压得动，那条断言当时等于没断。

**套件与 lint**：本机 Python 3.14 `python -m unittest discover -s tests -q` → `Ran 1020 tests ... OK (skipped=5)`，即 **共收集 1020 / 通过 1015 / 跳过 5 / 失败 0**；同 pin 的 3.12.14 环境同一句 → `Ran 1020 ... OK (skipped=5)`。较 §26 的 998 净增 22（`test_http_compress` 21 + `GZipDeferralTests` 1）。`ruff 0.17.6 check .` → `All checks passed!`。

**搭 pin 环境时踩到的两条（都不是代码缺陷，但要记）**：`uv pip install -r requirements.txt` 在 Windows 直接失败于 `RuntimeError: uvloop does not support Windows at the moment`（与 §26 里 pip-audit 不可验证同源），只能逐条装 web 侧依赖；装完先红 7 项——3 项 TZ 断言炸在 Windows 无系统 tz 数据库（要 `tzdata` 轮子，本机 3.14 因已装才看不出来）、3 项 `No module named 'numpy'`（**numpy 不在 `requirements.txt` 里**，生产靠 onnxruntime 传递引入）+ 1 项收集数护栏报「discover 期间有 1 个模块导入失败」。补 `numpy tzdata` 后全绿。这一条是 §26 那个收集数下限护栏**第一次真的拦住「少跑了 11 项」**——它判红而不是静默变绿，值得记进 CI 的成效。

**明确未做 / 边界**：
1. **候选镜像内复验仍未做**：本机 `docker` 命令不存在（`bash: docker: command not found`）。兜底是真实存在的——`tests/` 整目录上传、`release.sh` 的 validate 在候选镜像里跑同一句 `discover`，`image/jpeg 无 content-encoding` 会在发布当轮自动复跑；但那次发布要单独授权。
2. **pin 环境是 Windows + 3.12，不是 Linux + 3.12**：uvloop 实际启用、posix 分支（5 项 `test_release_flow` 仍跳过）、大小写不敏感文件系统这三类差异不在上面那份证据的覆盖范围内。
3. **中间件顺序**：实测 `web_app.user_middleware == [Middleware(BaseHTTPMiddleware, dispatch=protect_media), Middleware(TextCompressionMiddleware)]`，即压缩在鉴权中间件的**内层**。功能等价（真 HTTP 两套用例与全量在两个版本上都过），但图片字节要先经 `BaseHTTPMiddleware` 的分块转发才到我的 `send_wrapper`——「零拷贝」只在我的这一层成立，端到端不是。挪到最外层（把 `install` 调到 `protect_media` 注册之后）会改变 403 JSON 与缓存头覆写的先后，收益只是省一次小对象转发，本轮不动，记为可选项。

**批次 7 下一项**：#71 T-04——AST 抽取+exec 的 3 个 main 函数迁可导入模块（顺带清 `release.sh` 的死变量 `MEMORY` 与 `model_check` 缺的 `--device /dev/dri`）。批次 7 剩余：第 5 项测试质量（T-05/T-06/T-07）、第 7 项起的其他条目，以及上面 3 条边界里的镜像内复验（随下一次发布授权一起做）。


## 28. 批次 7 第 3 项 · T-04：AST 抽取+exec 迁到可导入模块（2026-11-26）

**病根不是「代码没拆」，是测试测的是副本。** `app/main.py` 在 import 期就 `load_config()` + `ensure_dirs()`（Windows 下 CONFIG_PATH 还解析到仓库外），测试进不去，只能 `ast` 抽出函数节点、`exec(compile(ast.Module(...)))` 造一份源码副本再喂假全局。这种用例的通病是**对「main 到底调没调它」完全失明**：把 `download_media_with_retry` 的调用整行删掉、签名改错、甚至让它退回一份本地实现，那 3 个 exec 站点照样绿。迁移动机就这一句，所以本项的产出必须是「真实 import + 真实调用点断言」，否则等于换个地方继续自欺。

**迁了 4 个对象（计划原文写「3 个函数」，`SlotLimiter` 是同一段的第五个 exec 站点宿主，一并带走）**

| 去处 | 对象 | main 侧改动 |
| --- | --- | --- |
| `app/limiter.py`（+46 行） | `SlotLimiter` | 只留 `from .limiter import DownloadLimiter, SlotLimiter` |
| `app/download_retry.py`（新增 78 行） | `cleanup_message_temp`、`download_media_with_retry` | 调用点补 `tmp_dir=TMP_DIR, limiter=DOWNLOAD_LIMITER, backup_session=_backup_duplicated_session, logger=log`；删掉随迁移失效的 `from telethon.errors import AuthKeyDuplicatedError`（ruff `F401`） |
| `app/runtime_utils.py`（+35 行） | `wait_for_background_resources` | 保留**同名薄封装**绑定三份全局状态：`jobs=BACKGROUND_JOBS, inflight=PROCESS_INFLIGHT, persist=_persist_background_jobs` |

main.py **3,828 → 3,740 行**（−88），函数定义 99 个。协作者一律显式注入（`tmp_dir`/`limiter`/`backup_session`/`logger`、`jobs`/`inflight`/`persist`/`cancelled`/`sleep_seconds`），沿用 `limiter.py` 既有的 `clock`/`sleep`/`uniform` 约定——新模块纯 `import` 无副作用，测试直接 `from app.download_retry import ...`。

**三条口径迁移前后一字未改，且各配一条行为用例**：`asyncio.CancelledError` 先原样重抛（§24 优雅停机依赖这点，停机取消不得被当成下载失败去清半成品）；`AuthKeyDuplicatedError` → 备份 session 一次 → `break` → 返回 `None`（调用方按「session 失效待重登」处理，不进退避重试）；临时清理只删 `base` 与 `base.*`，`c_1` 不得误伤 `c_10`/`c2_1`。另补 `retry_attempts=0` 的用例——`max(1, x or 1)` 两层兜底任写坏一层，管理台留空重试数就会变成「一次都不下」的静默不采集。

**新增三个测试类，各自带反证**

- `MainWiringTests`（`tests/test_resource_recovery.py`，4 项）：AST 找真实 `ast.Call` 节点与关键字参数，钉住 main 的接线（下载调用点、清理首参 `TMP_DIR`、闸门绑定）。`test_scanner_is_not_vacuous` 证明 `pass  # download_media_with_retry(...)` 这种注释掉判 0，并反向断言 main.py 里**不得再留** `class SlotLimiter` / `def cleanup_message_temp` / `async def download_media_with_retry` 任何一份副本。
- `MainExecRatchetTests`（`tests/test_single_source_and_dead_code.py`，4 项）：`CEILING = 11` 把 AST+exec 站点数往下钉死（**真实欠债 14 → 11**；扫描排除棘轮模块自身那条反证夹具，否则计数虚高且它自己会先红）。另两条断言被迁对象的 `__module__` 归属，以及「tests/ 里不许再用 exec 抽这四个对象」。
- `ReleaseShellHygieneTests`（`tests/test_release_readiness.py`，3 项）：见下节 shell 改动；`dead_assignments()` 先剥行内注释再匹配 `[{$]NAME\b`，`test_scanner_is_not_vacuous` 要求样例脚本如实报出 `['GONE','MEMORY']`。

**顺带清掉的两处 `release.sh`**：删掉 `MEMORY=$(compose config --format json)` 这条死赋值（`set -u` 下从未被读，纯噪音）；给核显留痕加了一次设备探针。**这里有一处本轮结论被实测推翻，见 §29**：这一轮我最初把 GPU 直通加进了 `model_check` 本身，实测证明那条命令在门禁容器的 768 MiB 里跑不完，最终形态是「`model_check` 只跑 CPU + 一个不吃内存的设备探针」。`set -Eeuo pipefail` 下空数组必须写 `${GPU_FLAGS[@]+"${GPU_FLAGS[@]}"}`——直接展开在 bash 4.4 以下会炸，这条本地实测过（空 → `empty: [|]`，非空 → `filled: [--device|x|--group-add|44|]`，探针失败 → `probe failed`）。`bash -n release.sh` 通过。

**变异核对：首轮 16/17 CAUGHT，shell 那几条按 §29 的最终形态重瞄并补 M18-M20 后复跑为 19/20 CAUGHT**（`.zwork/mutate_t04.py`：逐条施加 → 只跑相关测试类 → 按原始字节还原并比对，收尾 `restore: ALL BYTE-IDENTICAL`）：M1-M3 闸与副本、M4-M7 下载语义、M8-M9 闸门顺序与落账、M10-M12 main 接线、M13 exec 复活、M14-M20 shell（M15 又吃 GPU / M16 探针不留痕 / M17 探针失败阻断发布 / M18 门禁内存被放开 / M19 注释丢掉 exit 137 依据 / M20 空数组裸展开，另加 M14 死变量回归）。唯一 MISSED 是 **M5（删掉 `except asyncio.CancelledError: raise`），属同义反复变异**：Python 3.8+ 起该异常继承 `BaseException`，下面的 `except Exception` 本来就接不住它，所以删与不删行为一致——施加 M5 后那 18 项照旧 `OK` 正是这一点的实证。这一行按「写明意图」保留，不当成护栏失效，也不为它编一条假断言。

harness 本身被这轮改坏两次、都已修：一是 M9 的原始变异让 `test_ingestion_blocks_and_records_the_reason` 死循环，我把整轮门禁拖到只能杀子进程，而**被杀不算「抓住」**（首轮那个 CAUGHT 是假阳性）——改成用例自带轮数上限（`cancelled()` 第 5 轮返回 True）+ harness `timeout=150` 报 `HUNG`；二是杀掉子进程后 `app/main.py` 残留 M10 的 `inflight=set(),`（第二轮 originals 读的是脏文件），由 `MainWiringTests` 立刻判红暴露出来，恢复后再核对锚点确认无残留。M7 首轮 MISSED 也是真缺口，补了上面那条 `retry_attempts=0` 用例后本轮 CAUGHT。

**套件与 lint**：本机 `python -m unittest tests.test_resource_recovery tests.test_concurrency_and_sql tests.test_single_source_and_dead_code tests.test_release_readiness -q` → `Ran 96 tests in 5.771s / OK`（共收集 96、跳过 0、失败 0）。全量 `python -m unittest discover -s tests -q` → `Ran 1037 tests in 74.205s / OK (skipped=5)`，即 **共收集 1037 / 通过 1032 / 跳过 5 / 失败 0**，较 §27 的 1020 净增 17，逐条对得上（AST 逐文件比对 HEAD：新增 17、删除或改名 0）——`MainWiringTests` 4、`MainExecRatchetTests` 4、`ReleaseShellHygieneTests` 3、`RecoveryTests` 下载语义 3（AuthKeyDuplicated / Cancelled / `retry_attempts=0`）、`ResourcePolicyTests` 闸门口径 2、`SlotLimiterTests` 的「main 只导入不重定义」1。`ruff 0.17.6 check .` → `All checks passed!`（`ruff format` 不是门禁，仓库整体本就不 format-clean，未引入）。

**明确未做 / 边界**：
1. **`app.main` 依旧不可导入**，接线类断言只能是 AST 结构护栏（钉「调用点存在 + 关键字参数正确」，不钉运行时真发生）；真实行为由被迁模块自己的用例覆盖。原预期由批次 9 把 import 期副作用挪进显式 `main()`；批次 9 现已销账，不再作为待办。
2. **剩余 11 处 exec 站点未清**，明细：`test_logic_audit.py` 2、`test_maintenance_schedule.py` 2、`test_admin_cookie_flags.py`、`test_background_control.py`、`test_concurrency_and_sql.py`、`test_silent_failures.py`、`test_similar_review.py`、`test_similar_scan_scope.py`、`test_tag_rule_apply.py` 各 1。棘轮只保证不再增长；原计划与批次 9 拆分一起削减，批次 9 现已销账，不再作为待办。
3. **NAS 上 `model_check` 的 GPU 首跑没有证据**（本机无 `docker`，当时只有 shell 层实测与 `bash -n`）——这一条已在 §29 用真实测量收口：结论是**不该在门禁里跑 GPU**，GPU 信号改由设备探针提供。发布需单独授权。
4. `release.sh` 那 5 行 shell 在本机 posix 分支之外没有自动化覆盖（`test_release_flow.py` 要求 `os.name == 'posix'`，Windows 恒跳过），CI 的 Linux runner 才是它第一次真跑的地方。

**批次 7 下一项**：#72 测试质量余项（T-05/T-06/T-07：全局路由表与缓存状态改 patch、29 个钉文本用例标注「结构护栏」属性），以及 M-09 的 CSP 去 `unsafe-inline`。批次 7 还欠的镜像内/线上复验（L14 压缩、SIGTERM 停机）都随下一次发布授权一起做；本轮 GPU `model_check` 的口径问题已在 §29 收口。


---

## 29. 2026-11-26 第十七轮实施记录（发布 exit 137 定位：门禁不该跑 GPU）

**现象**：机主授权「提交发布」后，`python release.py` 的 validate 阶段**连两次**以 exit 137 收在 `docker run … python -m app.model_check` 那一步，switch 从未执行，**线上容器一点没动**（`SWITCHED` 只在 `switch_phase` 置 1，validate 失败时 `recover` 不做任何容器操作）。镜像门禁本身是好的：`Ran 1037 / OK (skipped=1)`。`release.py` 退出码仍是 0——老毛病，判定只看日志正文。

**根因是 §28 我自己加的那步 GPU 直通**，不是代码回归。四组真实测量（`.zwork/probe_*.py`，全部在 NAS 上对候选镜像跑）：

| 探针 | 命令形状 | 结果 |
| --- | --- | --- |
| D | `--memory 768m` + 两块设备跑 `model_check` | **rc=137**（cgroup OOM） |
| E | 同一条命令去掉设备 | rc=0 |
| F | 只跑 `Core().available_devices`（探针） | rc=0，输出 `CPU,GPU` |
| 峰值 | GPU 冷缓存 `--memory 2560m` | `memory.peak` = **2,048,192,512 B ≈ 1,953 MiB** |
| 峰值 | GPU 挂热缓存 `ov_cache` @1536m | 仍顶到 1536 MiB 上限，并往缓存卷新写约 200 MiB |
| 峰值 | 同模型集 CPU @1536m | `memory.peak` = **643,022,848 B ≈ 613 MiB** |

门禁容器只有 `VALIDATE_MEM=805306368`（768 MiB）且不给 swap，而宿主总共 7,655 MiB、发布时可用约 3,628 MiB、swap 已用 2,309 MiB。也就是说：要让 `model_check` 摸到 GPU，就得把验证容器抬到 ≥2 GiB 并让宿主内存给一次**纯数值验证**让位——而 CPU 口径自己是自适应的（613 MiB），根本不需要这笔开销。

**决策（已落代码）**：`release.sh` 的 `model_check` 回到 CPU 口径、继续受 `VALIDATE_MEM` 约束；GPU 的信号改由紧随其后的**独立设备探针**提供——它 `--entrypoint python`、不挂内存限额、失败只降级成 `probe failed: …` 并照样 `echo "model_check devices: …"` 留痕（驱动故障应单独排障，不该卡死一次代码发布）。`release.sh` 里那段注释把「为什么不在门禁里跑 GPU」的实测数字钉在原地，`docs/OPERATIONS.md` 的 model_check 段落同步改写（上一轮写的「直通核显 + 这行日志是唯一依据」已按新形态更正，并交叉引用 768 MiB 的出处）。

**验证**：`tests/test_release_readiness.ReleaseShellHygieneTests` 改写成新口径并做变异核对——M15 重瞄成「往 `model_check` 那条命令加回 `${GPU_FLAGS[@]+…}`」，新增 M18（放开内存上限）、M19（注释丢掉 exit 137 依据）、M20（空数组裸展开）→ **shell 7/7 CAUGHT、整轮 19/20 CAUGHT**（唯一 MISSED 是 §28 已标注的同义反复变异 M5），`restore: ALL BYTE-IDENTICAL`。`bash -n release.sh` 通过。本机全量 `python -m unittest discover -s tests -q` → `Ran 1037 tests in 66.489s / OK (skipped=5)`，即**共收集 1037 / 通过 1032 / 跳过 5 / 失败 0**；`uvx ruff check .` → `All checks passed!`。

**教训（已回写记忆）**：给发布门禁加负载之前必须先量它的资源形状。这一步我当时只验了「命令能跑通、参数拼得对」，没验「768 MiB 装不装得下 GPU JIT」，代价是两次失败发布 + 一对多余的 `release-*/prev-*` 标签。

**重发结果（同一轮，成功）**：`tg-tgcollector:release-20261126T073922` 过门禁 `Ran 1037 tests in 41.656s / OK (skipped=1)`（共收集 1037、容器内跳过 1、通过 1036），`model_check devices: CPU,GPU`，DB 预检 `restore_drill: passed`（`images=15413`、`processed=25890`），切换后线上容器镜像 ID 与该 tag 一致、`health=healthy`、`user=1000:1000`、`RestartCount=0`、`OOMKilled=false`，容器内 `available_devices=['CPU','GPU']`，四个页面全 200；`release_images.py --apply` 清掉 6 个旧标签。**顺量出一个疑点（同轮 §30 已判掉，别照抄本段结论）**：门禁日志里 `model_check` 自报 `memory.peak` = 805,306,368 B —— 正好等于 `VALIDATE_MEM`、`memory_events.max` 数千次，我当时据此写成「贴顶通过、没有余量」。**那是误读**：`memory.peak` 大半是读模型文件产生的可回收页缓存，真实匿名需求要采 `memory.stat` 的 anon。同段还把 643,022,848 B 写成「643 MiB」（真实是 613 MiB）。两处口径都在 §30 用复测更正。

**遗留**：① 失败发布残留**已按授权清理**（见 §30）；② CI 首跑的 `pip-audit` 作业红② CI 首跑的 `pip-audit` 作业红：`aiohttp 3.13.2`（PYSEC-2026-4367…4400，修复版 3.14.4）、`starlette 0.46.2`（PYSEC-2026-161/248/249/1941/1942/2280/2281，修复版 0.47.2 / 0.49.1 / 1.x），需要一轮带镜像内复验的 pin 升级，不能只按本地绿就合。


---

## 30. 2026-11-26 第十八轮实施记录（清残留 + 门禁内存余量复测：anon 才是判据）

**先收尾 §29 的清理授权**。删之前先列现场：`/vol1/1000/TG/releases/20261126T071541969398Z`（113M）里只有标准上传集（`app/`、`tests/`、`docs/`、`Dockerfile`、`release.sh` 等），没有独有证据；`release-20261126T071550`（`7ae80f7632f6`）与 `release-20261126T071707`（`41c17e084002`）不被任何容器引用。**关键一条**：`prev-20261126T071707` 和回滚点 `prev-20261126T073922` 是同一个镜像 ID `608b50765c1f`——所以删它是纯 untag，不动层，回滚能力不受影响（删完 `docker image inspect` 仍解析到同一 ID 才算过）。执行后 `releases/` 空、标签只剩 `latest` / `release-20261126T073922`（= 线上 `79d9a9c29573`）/ `prev-20261126T073922`（回滚点），线上容器 `health=healthy`。

**再判 §29 那个「贴顶」疑点。** 两个一次性探针（命令形状与 `release.sh` 的 model_check 完全一致：`--read-only`、`--tmpfs /tmp:size=64m`、不给 swap、`--cpus 2`、只挂 config 与模型）：

| 档位 | `memory.peak` | `anon` 高水位（进程存活期内每秒采样） | `memory_events` | rc |
| --- | --- | --- | --- | --- |
| 基线 `/bin/true` @256m | 4,251,648 | — | 全 0（**证明计数器是容器级、不继承宿主**） | 0 |
| CPU @768m | 805,306,368 ＝ 限额 | **531,288,064 ≈ 507 MiB** | `max` 2,107、`oom_kill` 0 | 0 |
| CPU @1024m | 1,073,741,824 ＝ 限额 | — | `max` 2,090、`oom_kill` 0 | 0 |
| CPU @1536m | 1,268,113,408 **未撞顶** | **475,373,568 ≈ 453 MiB** | `max` 0 | 0 |
| GPU @2600m（带两块设备） | 2,666,217,472 | **821,166,080 ≈ 783 MiB** | `max` 0、`oom_kill` 0 | 0 |

结论三条：
1. **§29 的「768 MiB 贴顶、没有余量」是我误读 `memory.peak`。** peak 里大半是读模型文件产生的可回收页缓存，它随限额走（768/1024 档都顶满并刷 `max` 计数，1536 档才不撞顶），而匿名内存只有 453–507 MiB。`oom=0`、`oom_kill=0`、三档复跑全 rc=0 才是「没危险」的证据。
2. **撤 GPU 的理由因此更硬，不是更软**：GPU 口径光 anon 就 783 MiB，已经越过 768 MiB 限额——不靠缓存也必然被 OOM 杀，这与真实发布里两次 exit 137 一致。原先引用的「1,953 MiB」是 peak 含缓存的粗读数，已在 `release.sh` 注释与 OPERATIONS 换成 anon。
3. **`VALIDATE_MEM=768 MiB 不改**：CPU 口径有约 250 MiB 匿名余量，抬它只会让页缓存多占宿主。要往这一步加负载，先跑 `.zwork/probe_gate_mem_anon.py` 量 anon。

**顺带暴露一个可复现性缺口**：`app/model_check` 自己打印的 `peak_bytes` 取自 `/sys/fs/cgroup/memory.peak`（app/model_check.py:67），也就是把「含缓存的高水位」当成这一步的内存画像——读日志的人（上一轮的我）自然会误判。当前只在文档里钉了口径，没有改程序；若要改，方向是让它同时打印 `memory.stat` 的 anon。

**套件与 lint**：shell 注释与文档改动后 `bash -n release.sh` 通过；`tests.test_release_readiness` → `Ran 15 tests / OK`；全量 `python -m unittest discover -s tests -q` → `Ran 1037 tests in 50.994s / OK (skipped=5)`（**共收集 1037 / 通过 1032 / 跳过 5 / 失败 0**）；shell 变异复跑 **7/7 CAUGHT**、整轮 **19/20**（M5 同义反复）；`uvx ruff check .` → All checks passed。CI（run 45776920415）ruff / node / unittest 全绿，Linux 上 `Ran 1037 tests in 34.834s / OK`＝跳过 0，posix-only 的 `test_release_flow` 第一次真跑并通过；仅 `pip-audit` 仍红（任务 #75）。

**批次 7 下一项**：#75 依赖 pin 升级（需镜像内复验 + 发布授权），或 #72 测试质量余项 / M-09 CSP 去 `unsafe-inline`。

## 31. 2026-11-26 第十九轮实施记录（CSP、依赖 CVE、T-05/T-06/T-07 与内存口径）

### 31.1 M-09 余项：管理台禁止内联脚本执行

- `app/admin_web.py` 的 CSP 收紧为 `script-src 'self'`；`style-src 'self' 'unsafe-inline'` **有意保留**，因为管理页仍有服务端渲染的少量行内样式，本轮不把它误报成脚本策略缺口。其余指令保持 `default-src 'self'`、`form-action 'self'`、`frame-ancestors 'none'`。
- 清除服务端模板里的 `onclick` / `onsubmit`：确认提交、危险操作改用 `data-ui-confirm-submit` / `data-ui-confirm`，由 `ui-dialog.js` 事件委派调用原有确认函数；分类行操作改用 `data-tg-admin-action`，由 `admin.js` 委派，不再导出 `window.TGAdmin`。
- 回收站脚本整体移到 `app/static/trash.js`，加入内容 hash 版本清单与 `/trash.js` 静态路由。分页、骨架清理、恢复、彻底删除、CSRF 失效后的退出行为随原脚本一起迁移。
- 真实 HTTP 守卫覆盖登录页及全部管理页：响应头必须含 `script-src 'self';`，script-src 不得含 `unsafe-inline`，页面不得出现内联 `<script>` 或内联事件属性，并检查带版本 `/trash.js` 的不可变缓存响应。已把 `script-src` 临时变异成允许 `unsafe-inline`，确认该守卫按预期失败，随后源文件逐字节还原。

### 31.2 依赖 CVE（#75）

最终显式 pin：`Pillow==13.0.0`、`fastapi==0.165.0`、`starlette==1.10.0`、`aiohttp==3.14.5`。FastAPI 0.165.0 带来传递依赖 `opentelemetry-api`，完整 requirements 已用 Python 3.12 成功解析为 70 个包。

审计分两层记录，避免把环境差异藏起来：

1. **Windows 可安装子集**：排除 `uvloop` 后安装新 pin，`pip-audit` 输出 `No known vulnerabilities found`。第一次升到 Starlette 0.49.1 后仍报 Starlette/Pillow 漏洞，所以没有停在“已比旧版高”的半程，而是继续升到上述版本。
2. **完整清单**：Windows 无法安装 `uvloop`；尝试 Python 3.14 又被 `onnxruntime==1.20.1` 无 cp314 wheel 阻断，两者都没有用替代版本伪造通过。提交 `62a7121` 后，Linux + Python 3.12 的 CI run `45790080319` 对完整 requirements 执行 `pip-audit -r requirements.txt --progress-spinner off`，输出 `No known vulnerabilities found`。候选镜像内的完整测试、FastAPI/Starlette 路由与 L14 压缩复验随本轮发布执行。

### 31.3 测试质量 T-05/T-06/T-07（#77）

- **T-05**：`test_ui_refactor.py`、`test_ui_radius_tokens.py`、`test_gallery_html.py`、`test_ui_dialog_and_selection.py` 共 29 项明确标注为“结构护栏（非浏览器行为测试）”；`docs/review/2026-11-24/frontend.md` §2 同步说明 6+2+4+17=29 的口径。
- **T-06/T-07**：`webapi.web_app.router.routes` 的快照改 `patch.object`，不再原地改写全局路由；`_PUBLIC_KEY_CACHE`、`_TAG_COUNTS_CACHE`、`_MEDIA_POOL_CACHE`、`_RATE_BUCKETS`、`botproxy._CONFIG_CACHE` 的直接清空/赋值改 `patch.object`。类级补丁用 `start()` + `addClassCleanup(stop)`，用例级用 `enterContext()` / `with`。grep 复查已无 `router.routes[:]`、上述缓存的 `.clear()` 或下标直接写入站点。
- 新增 `test_tag_counts_sql.py` 的每用例 `_TAG_COUNTS_CACHE` 隔离；`test_webapi_public_http.py`、`test_http_compress.py`、`test_gallery_http.py` 的路由与缓存补丁一并调整，避免测试顺序影响结果。

### 31.4 `model_check` 内存口径（#78）

`app/runtime_utils.py` 新增 `anon_memory_bytes()`，优先读 cgroup v2 `memory.stat` 的 `anon`，兼容 v1，缺失/非法时返回 `None`。`app/model_check.py` 每个成功 stage 改输出三项：`memory_bytes`（当前进程）、`anon_bytes`（匿名内存）、`cgroup_peak_bytes`（含可回收缓存高水位），不再用含糊的 `peak_bytes` 代替 anon 判据；`docs/OPERATIONS.md` 已同步。

### 31.5 验证与未闭合边界

- 新 pin 的 Python 3.12 隔离环境最终全量实跑：**`Ran 1041 tests in 59.113s` / `OK (skipped=5)`**，即共收集 1041、跳过 5、失败 0；这里不另行推算“通过数”。提交后的 Linux CI 独立进程先输出「共收集 1041 项 / 导入失败 0」，全量输出 **`Ran 1041 tests in 38.678s` / `OK`**（该输出没有 skipped 计数）。依赖/回收站定向 `Ran 42 tests / OK`，内存/依赖定向 `Ran 35 tests / OK`，HTTP/补丁隔离定向 `Ran 60 tests / OK`，全部补丁隔离模块 `Ran 113 tests / OK`。
- T-06/T-07 变异核对：移除 `test_admin_asgi_stack` 的路由补丁后，5 项测试自身仍全绿，但类运行前后全局路由表不相等（污染发生）；恢复补丁后路由表一致。移除 `test_tag_counts_sql` 的缓存补丁并预置未来时间戳的 `poison` 缓存，目标用例以 `{'poison': 999} != {'jk': 1}` 失败；恢复补丁后同一用例通过且 sentinel 原样保留。两个变异文件均逐字节还原（`restore: ALL BYTE-IDENTICAL`）。
- `uvx ruff check .` 通过；JavaScript 语法检查通过；`node tests/gallery_race.cjs` 通过；`git diff --check` 通过。最后的文档/注释复核命令覆盖发布可运行性、Service Worker、CSP、标签缓存与内存计量，`Ran 32 tests in 5.976s` / `OK`。
- **浏览器交互仍未完成**：修正本地预览夹具的静态资源挂载后，分类页与回收站页的内联脚本/事件属性均为 0，版本化脚本、样式与列表 API 均返回 200，控制台无错误；但 AX 点击仍返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，不能把结构/资源加载核对说成点击行为验证。待 Browser 面板可用后补测确认弹窗、分类新增/删除与回收站交互。
- 提交 `62a7121` 已推送 `main`，CI 四作业全部通过；NAS 发布 `tg-tgcollector:release-20261126T091715` 已完成。候选门禁独立收集 1041 项，全量输出 `Ran 1041 tests in 42.777s` / `OK (skipped=1)`；`model_check` 四个 stage 全 `state: ok`，anon 分别为 480,927,744 / 210,427,904 / 481,853,440 / 529,367,040 B，`oom=oom_kill=0`，设备探针 `CPU,GPU`，DB 恢复演练 `passed`（`images=15436`、`processed=25913`）。线上镜像 ID `sha256:f1876c39584d24b4b0775c8a15e8fb6def31c7c229bd5282e41eccf04e8b19e5` 与候选一致，`health=healthy`、`RestartCount=0`、`OOMKilled=false`、`user=1000:1000`，FastAPI/Starlette/aiohttp/Pillow 版本与 pin 一致，GPU 为 `['CPU','GPU']`，五条关键路由均 200；线上登录页 CSP 实测含 `script-src 'self';`，`/admin.css` 与 `/trash.js` 的 gzip 请求均返回 `Content-Encoding: gzip`。候选镜像完整 `pip-audit` 亦已通过：容器 bridge 网络到 `pypi.org` 不可达，改用宿主网络后 PyPI 读取仍超时，最终以 `--vulnerability-service osv --timeout 30 -r /app/requirements.txt` 输出 `No known vulnerabilities found`；真实 SIGTERM `docker compose stop` 仍不在本轮授权范围内，未执行。


---

## 32. 2026-11-30 第二十轮实施记录（批次 8 文档收尾）

### 32.1 对账范围

- 基线：远端 `main` HEAD `347dce8689892627598bf371f56b9e9dde346f78`，开工前已 `fetch` + `pull --ff-only` 确认一致。
- 文档范围：`README.md`、`docs/` 全部文件（含 `docs/OPERATIONS.md`）、本方案、仓库根其他受版本控制 Markdown，以及 `.env.example`、`.env.admin.example`、`config.example.yaml`。
- 对账口径：8090 统一 Web、8091 仅 Bot 代理；统一模型运行时工厂、按模型隔离冷却、320n GPU 排除走 CPU、OCR CPU 子进程；`sequential_updates=false`、botproxy fail-closed；CI 四作业与收集下限 950；批次 0-7 完成、GPU 三阶段与靛夜 2.0 R1-R4 已上线；批次 9 与旧批三 G4 已销账不做。release 号以 `docs/OPERATIONS.md` 的 2026-11-29 回写为准。

### 32.2 已实施

1. 修正 **20 组文档口径漂移**，只修改 10 个 Markdown 文件：README、ARCHITECTURE、OPERATIONS、ui-refactor/INVENTORY、IMPROVEMENT_PLAN、review/backend、review/frontend、PROJECT_ANALYSIS、REFACTOR_AND_GPU_PLAN、INVENTORY。
2. 对齐当前发布与验证：2026-11-28 `release-20261128T154434`、2026-11-29 `release-20261129T061534`；最新候选 `Ran 1128 tests in 44.387s` / `OK (skipped=2)`，收集下限仍为 950。
3. 对齐推理与资源：统一会话工厂、按模型冷却、320n 固定 CPU、OCR CPU 子进程，以及 `mem_limit: 1g` / `memswap_limit: 2g` / `cpus: 1`。
4. 对齐模块规模与发布产物：更新 `admin_web.py` 等行数，注明 `build_info.json` 由 `release.py` 在发布时生成。
5. 正式收尾批次状态：批次 0-7 标完成，批次 8 标 ✅；批次 9 与旧批三 G4 标“已销账：不做”，历史蓝图不再作为待办或排期。

### 32.3 验证

- `python tests/test_ci_collection_floor.py`：共收集 **1128** 项 / 导入失败 **0** / 下限 **950**。
- `python -m unittest discover -s tests -q`：`Ran 1128 tests in 88.652s` / `OK (skipped=5)`。
- `uvx ruff check .`：`All checks passed!`。
- `git diff --check` 通过；未打开线上 `/gallery`，未调用真实 `/api/gallery`，未连接 NAS 或操作容器，未部署。

### 32.4 范围边界

- 本次只改 Markdown 文档，未改代码、配置、测试或注释。
- D-07 所指 `config.example.yaml` 缺段、O-07/O-08/O-09 所指 `release.sh` 行为，以及 CI 文件中的显示性旧注释，均属代码/配置/测试红线范围，本次保持原样，不记作已完成。
- `config.example.yaml` 缺少 `index` 段是否需要补全尚无运行期消费者证据，列入待核，不猜测、不修改。

---

*证据报告：[backend.md](docs/review/2026-11-24/backend.md) · [frontend.md](docs/review/2026-11-24/frontend.md) · [ops.md](docs/review/2026-11-24/ops.md)（H1 已标注证伪）。本方案自 2026-11-24 起按批次实施，进度见 §11-§32。*
