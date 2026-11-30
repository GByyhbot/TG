# TG Image Ingestor 项目全面分析报告

分析日期：2026-09-29 · 分析工具：源码审读 + 本地测试执行
（2026-11-06 增补：本报告第 6 节所列改进建议已实施完毕，见文末「2026-11-06 精简与优化实施记录」。§1-§10 保留为 2026-09-29 历史快照；当前状态见 §11.7。）

---

## 1. 项目概述

**TG Image Ingestor** 是一个生产级的 Telegram 图片采集与图库管理系统，以 Docker 单容器形式部署于 NAS（群晖类环境）。核心能力：

- **采集**：多频道实时监听 + 历史游标补采，分钟/小时/日三级限速，分类独立过滤
- **去重**：SHA256 精确 + pHash/dHash 感知哈希近似去重，删除图哈希永久记录防复采
- **AI 后处理**：Chinese-CLIP（ONNX Runtime CPU）自动打标 + 关键词规则 + 可选 NudeNet 融合；OCR（OpenVINO）文字广告检测
- **图库**：分页筛选、搜索、收藏、签名图片链接、缩略图、随机图 API、数据导出
- **审核**：相似图候选审核、垃圾图 OCR 检测、7 天回收站、磁盘清理
- **运维**：配置热更新（~10s 轮询）、后台任务面板、Telegram 通知/日报、健康检查、SQLite 在线备份、受控发布与自动回滚

## 2. 技术栈

> 本节为 2026-09-29 历史快照。现行资源限制为 1 GiB / 1 核，CLIP 优先核显 GPU，`320n.onnx` 与 OCR 固定走 CPU；现行依赖见 `requirements.txt`。

| 层 | 选型 |
| --- | --- |
| 语言 | Python 3.12（容器）/ 本地 3.13/3.14 |
| 采集 | Telethon 1.44（MTProto 用户账号 + SOCKS5 代理） |
| Web | FastAPI 0.115 + Uvicorn（门户/画廊/管理台/API 同端口 8090） |
| Bot 代理 | aiohttp + aiohttp_socks（独立端口 8091） |
| 存储 | SQLite（WAL 模式，12 张表）+ 文件系统 + Redis（跨服务下载配额，可降级内存） |
| AI 推理 | ONNX Runtime 1.20（CLIP，2 线程 CPU）+ OpenVINO 2026（OCR，2 线程）+ tokenizers |
| 图像 | Pillow 11.3（元数据/缩略图 WebP） |
| 部署 | Docker Compose：只读根文件系统、512 MiB 内存、3 核、no-new-privileges、tmpfs /tmp、健康检查 |

## 3. 代码规模与结构

```
app/            37 个 Python 模块，约 17,600 行 + 前端静态资源
tests/          27 个测试文件（README 记录容器内 180 项测试通过）
docs/           ARCHITECTURE.md + OPERATIONS.md（与实现高度同步，核对日期 2026-09-29）
release.py/.sh  受控发布：候选镜像→无网络隔离测试→备份→切换→冒烟→失败自动回滚
```

**核心模块 TOP5（体量）**：

| 文件 | 行数 | 职责 |
| --- | --- | --- |
| main.py | 3,466 | 采集主循环、历史补采、后台任务调度、相似扫描、清理、AI 队列消费 |
| admin.py | 3,322 | 管理台页面渲染、表单解析、配置/任务适配 |
| db.py | 2,254 | SQLite 访问层（事务 + 进程内锁）、Schema、迁移 |
| webapi.py | 1,490 | API/页面路由、会话、签名链接、访问控制 |
| admin_web.py | 1,364 | /admin 路由、CSRF、错误反馈 |

## 4. 架构亮点（值得肯定的设计）

1. **采集与推理解耦**：新图入库不等模型；AI 任务走持久化队列（`image_ai_results`），状态机含 pending/succeeded/no_hit/failed/missing，失败到期重试，配置版本变化只做一次重排，空队列 30s 轮询不空转。
2. **资源边界意识强**：统一重任务锁（OCR/CLIP/缩略图/相似扫描/DB 维护互斥）；CLIP 会话闲置 5 分钟释放；缩略图并发默认 2 且路径锁随用随收；线程池每批最多 2×并发任务防 Future 堆积。
3. **数据一致性补偿**：图库文件与 SQLite 无跨系统事务 → 清理走 `cleanup_pending` 状态 + 中断恢复；删除保留三重哈希防复采。
4. **安全**：只读容器根文件系统、签名时效图片链接、API Key 只读、管理会话 + CSRF、`private, no-store`、凭据与配置不进镜像/发布包/文档。
5. **发布工程成熟**：候选镜像隔离测试（无网络、只读、无生产凭据）→ DB 副本迁移预检 → 带时间戳镜像备份 → 健康等待 → 冒烟 → 失败自动回滚。
6. **文档质量高**：架构/运维文档与代码同步维护，明确记录"当前边界"与"未解决问题"（如 GPU OpenCL 根因未定），不夸大不隐瞒。

## 5. 测试验证结果

### 5.1 本机环境补全与验证（2026-09-29，Windows，Python 3.13.12）

| 阶段 | 结果 |
| --- | --- |
| 裸环境（缺依赖） | 135 tests，12 errors，13 skipped —— 12 个错误**全部为缺依赖**（numpy / fastapi / qrcode / Pillow），非代码缺陷 |
| 隔离 venv 补全依赖后 | **194 tests，全部通过（OK）**，3 skipped（Windows 环境性跳过） |
| 容器历史验收 | 180 项通过（2026-09-28，Python 3.12） |

- 补全环境：隔离 venv `C:/Users/Administrator/.workbuddy/binaries/python/envs/tg`，含 `requirements.txt` 除 4 个大件（onnxruntime / openvino / rapidocr / tokenizers）外的全部依赖；测试对这四个库均为 mock 或不需要，省略以加速安装。
- 运行方式：`C:/Users/Administrator/.workbuddy/binaries/python/envs/tg/Scripts/python.exe -m unittest discover -s tests -q`
- 已知环境坑：pip 26.1.2 在本机代理（127.0.0.1:8686）下索引解析异常（报 `from versions: none`），降级 pip 25.2 后恢复正常。

## 6. 风险与改进建议

| 级别 | 事项 | 建议 |
| --- | --- | --- |
| 中 | `main.py`（3,466 行）与 `admin.py`（3,322 行）过大，文档亦自认 | 按稳定边界拆分（如采集管线/后台任务/调度器），保持接口与回归测试 |
| 中 | 相似图全库扫描随图库线性增长 | 文档已预留方案：规模上升后引入穷举校验过的分段索引 |
| 低 | 本地开发缺 `requirements-dev` 说明，裸环境跑测试报 12 个错误易误判 | 可加 `requirements-dev.txt` 或文档注明最小测试依赖集 |
| 低 | AI 阈值依赖人工留出集，样本不足时阈值保守 | 维持现有 `ai_validation.py` 评估流程，持续积累样本 |
| 低 | SQLite 单写者模型 | 当前单进程规模无需迁移；若未来多实例需换 PostgreSQL |
| 信息 | GPU（OpenCL/Intel）推理在当前宿主驱动+容器组合下编译失败（含微型模型），根因未定 | 文档策略正确：不直通设备；恢复 GPU 前先用微型模型验证 |

## 7. 总体评价

工程质量优秀的个人/小团队生产项目：安全加固、资源控制、故障补偿、发布回滚、文档同步均达到准专业运维水准；主要技术债集中在两个超大模块的拆分与相似扫描的规模化。

---

## 8. 2026-11-06 精简与优化实施记录

基于本报告与三路深度代码审查（核心管线 / Web·API 层 / UI·AI·运维），分五个阶段实施完毕，共 6 个提交（6165c45 → 2986e9b）。

### 8.1 代码规模变化

| 模块 | 精简前 | 精简后 | 变化 |
| --- | --- | --- | --- |
| app/ 全部（含静态资源） | 22,083 行 | 17,220 行 | **-22%** |
| admin.py | 3,323 | 2,462 | -861（含 975 处机器双倍空行规范化） |
| db.py | 2,254 | 1,754 | -500 |
| webapi.py | 1,490 | 1,288 | -202 |
| ai_classify.py | 880 | 707 | -173 |
| clip_model/（无引用模型文件） | 2.1 GB | 已删除 | 构建上下文 -2.1GB |

### 8.2 已实施内容

**死代码清理**：db.py 11 个零调用方法与 similar_dupes 表；ai_classify 视觉特征/兼容壳；webapi 5 个无引用端点（/api/version 等）；admin 死路由与死参数；similar_review.backup 等。

**正确性与安全**：SQLite 全部事务统一进程内锁（22 处）；/admin/logout 与 webapi cookie 写操作 CSRF 补口；API Key 读取 fail-closed 对齐；库文件同名冲突不再覆盖；AuthKeyDuplicated 显式上报；下载并发数支持热更新；数据库初始化改为「建表→补列迁移→建索引」顺序（修复老库无法打开）；AI 页 redis_conn.status 误删恢复。

**去重合并**：safe_notify（19 处）、interval_task/daily_task 调度器（4 处循环）、iter_image_records/iter_library_files（7 处）、render_shell/render_notice（8 个页面模板）、admin_web 数据源/会话验证/登录限速统一、AdminServer._update_config（6 个保存方法）、_score_and_decide（clip_analyze/_batch 共享）、ONNX 会话工厂统一 model_runtime、candidates/trash DDL 单一来源。

**UI/功能**：图库筛选状态 URL 同步（刷新/分享不丢）；toast 替换全部 8 处 alert；批量收藏/取消收藏；返回顶部；lightbox 内收藏（按钮 + F 键）与 aria-modal；图片卡片键盘可达；垃圾图检测页缩略图大图查看；主题切换收敛至 admin-theme.js 全局加载；admin_action 支持 from=aiclassify 回跳并修复 error 消息截断；门户页补 meta theme-color 与 skip-link。

### 8.3 验证

- 全量测试：**193 项通过**（3 项 Windows 环境性跳过），测试基线 195 项（删除 2 个钉死已移除特性的测试）。
- 浏览器实测（本地隔离数据）：/、/gallery、/admin 全部管理页 200；登录流程、URL 同步筛选、toast、主题切换、AI 页签、垃圾图大图查看、移动端 2 列布局无横向滚动，均验证通过。
- 第 6 节改进建议中「main.py/db.py 模块拆分」按决策留待下一轮（本轮精简后边界已更清晰）。

---

## 9. 2026-11-08 UI/布局/交互/正确性/性能优化实施记录

两路深度摸底（前端 UI 布局审查 + 后端逻辑审查，约 50 项发现）后分五个阶段实施，共 5 个提交（abaa1c4 → 6e7e862）+ 文档同步。

### 9.1 UI 与布局（阶段 1-3）

- **显性缺陷**：灯箱内 toast 被遮罩吞掉（z-index 120→1100）；移动端/键盘用户看不到标签编辑按钮；junk 页主题按钮因内联脚本与 admin-theme.js 双绑定而失效；图库 `--surface` 未定义致画框透明；概览页「监控频道」卡片死链；AI 页快捷键在非复核页签误触发提交；浅色主题 `.btn.danger` 对比度不达标；API 页保存成功提示永不显示。
- **布局与视觉**：`.page-main` 统一内容最大宽度；极窄屏网格溢出修复；侧栏 100dvh；选择模式动态底部 padding；两个登录页补主题引导与浅色变量；主题图标统一；死类名（.card/.stat-table/.data-table/.page-main）清理；admin.css 多层死规则与 `!important` 对轰合并。
- **交互与无障碍**：标签弹窗/灯箱/频道选择器补 dialog 语义与 Esc，并记录「焦点陷阱与归还」——**该记载当时不成立**：代码里没有任何 `Tab` 循环或 `inert` 处理（frontend.md H7 复核确认）。2026-11-25 批次 3 才由 `ui-dialog.js` 的 `window.uiTrapFocus` 统一实现，并接入统一弹窗、频道选择器、图库灯箱、标签弹窗与 junk 灯箱（`tests/test_ui_focus_trap.py` 钉死）。批量操作改 `allSettled` 如实汇报部分失败；图片加载失败保留卡片可点击重试；轮询补 `document.hidden`/超时/失败提示；标签规则删除二次确认；触控目标扩热区；假 tablist 改 aria-pressed、补 aria-expanded/label/aria-current。

### 9.2 后端正确性（阶段 4）

孤儿索引 created_at 改 UTC（原快 8 小时提前进清理窗口）；`mark_processed`/`set_favorite` 事务上下文统一；`reset_ai_classify` 单事务化；回收站过期加 `expiring` 意图先行状态（堵住删文件后中断永久卡死的窗口；trash INSERT OR REPLACE 覆盖审计行问题留待表结构调整）；junk 归档改走持锁 db 方法；限速字典加上限清理；三处静默吞异常补日志；webapi `_tag_counts`/`_media_sub` 重复合并；`_save_ai_classify` 单次读配置；`configure_conn` 统一每连接 PRAGMA。

### 9.3 异步与性能（阶段 5）

- **去重重构（用户确认 12/12）**：`hashes_match` band 召回从 8×8-bit（阈值≤7）扩展为 16×4-bit 表达式索引（鸽巢原理覆盖 dHash 阈值≤15），配置 19/19 恒走全表扫描的问题消除；入库比对挪 to_thread；4 项对拍测试保证与穷举等价；清理 24 个无引用旧 band 索引。
- **事件循环解堵**：管理台快照 10s TTL 缓存 + `/healthz` 复用；标签规则全库应用 heavy=True + to_thread；相似扫描候选规划 to_thread + `get_images_full` IN 查询；/api/random、/api/wallpaper 目录枚举 60s 缓存 + to_thread；DB 备份/quick_check、导出 CSV、junk 实时计数 to_thread。
- **查询合并**：`today_summary()` 两趟聚合替换五次往返；similar/list 候选信息 IN 查询。

### 9.4 验证

- 全量测试 **197 项通过**（新增 4 项 band 对拍，3 项 Windows 环境性跳过）；compileall 通过。
- 浏览器实测：junk 主题单击单切、375px 视口标签/收藏按钮可见、灯箱焦点移入/归还 + toast 浮于遮罩之上 + 大图失败提示、AI 快捷键概览页签隔离、登录页主题引导（静态核对）。
- 遗留：main.py/admin.py 模块拆分仍留待后续；trash 审计行覆盖需表结构调整；`TG_LOGIN_PROXY` 默认内网地址未改（需与部署环境核对）。

---

## 10. 2026-11-08 全站 UI 重设计实施记录（精致暗金 + 图库瀑布流）

用户决策：全站重设计、图库改瀑布流（原图比例不裁切）、视觉走精致暗金。6 个提交（56035d4 → aabf3fe）。

### 10.1 架构变化

- **设计令牌单一来源**：新增 `app/static/tokens.css`（/tokens.css 路由），深色默认 + `[data-theme=light]` 覆盖，admin 系（--primary/--surface/--hero 等）与前台系（--accent/--panel/--bg 等）双名同值映射；六个页面类型的内联变量副本全部删除。圆角令牌（卡 16/控件 10/chip 999）与两级阴影令牌落地。
- **图库瀑布流**：卡片按原始宽高比展示（`/api/gallery` 的 width/height 预留空间，DB 缺失回退 4/5 并在加载后校正）；`grid-auto-rows:1px` + JS row-span 保序布局（DOM 顺序=视觉顺序，时间序浏览/灯箱索引/框选命中不受影响）；卡片悬浮信息层统一尺寸/频道/标签。
- **管理台壳层**：hero/侧栏令牌化，导航激活态改金色左轨；删除 MP v3 侧栏中间层与 2026-09-20 light hero 修复层（令牌天然适配双主题）。

### 10.2 验证

- 197 项测试全绿；浏览器实测：登录流程（新登录页含主题切换按钮）、瀑布流 5 列 14 种比例 0 重叠、批量选择/收藏（allSettled）、灯箱、相册视图、筛选 URL 同步、双主题切换。
- 修复一个实际缺陷：标签页被遮挡时 Chromium 暂停 rAF 导致 span 缺失（queueMasonryLayout 改同步首排 + 200ms setTimeout 兜底）。
- 视觉验收（6 张截图：图库深色/移动 375px、管理台双主题、登录页、门户）：**accept**，打磨项（移动端搜索占位截断）已修复。

### 10.3 遗留

- ai-classify 页仍有少量布局类内联 style（width/flex 特定值，不影响主题）；similar 页 3 处零散内联。
- gallery/index/login 页各自的 <style> 仍为页内块（未抽独立 css 文件），如需进一步收敛可仿 admin.css 版本化外链。

---

## 11. 2026-11-28 重新分析（批次 0-7 收官后的现状盘点）

分析日期：2026-11-28 · 分析工具：源码审读 + 本地全量测试实跑 + git 历史对拍。核对范围：§10 记录（2026-11-08）之后的全部 42 个提交（批次 4 收尾 → 批次 7 → 发布门禁校准 → NAS 发布验收 → 两个 11-27 图库修复）。

### 11.1 自 §10 以来的主要演进

- **批次 0-7 全部销账**（IMPROVEMENT_PLAN.md §11-§31 共 19 轮实施记录）：批次 0 止血 → 批次 2-4 UI 专项（对比度/字号/断点/z-index/主题/品牌令牌化、无障碍焦点陷阱、ui.css 组件收敛、内联脚本外移）→ 批次 5 后端正确性与数据层 → 批次 6 安全加固（容器非 root `USER 1000:1000` + `cap_drop: [ALL]` + `pids_limit` + `memswap_limit` 显式钉住、botproxy fail-closed、CSRF 绑会话、CSP `script-src 'self'`、静态媒体扩展名白名单）→ 批次 7 测试与 CI（SIGTERM 优雅停机、路由级全栈 HTTP 测试并抓出一个长期 500、CI 四作业流水线、AST+exec 迁可导入模块、L14 传输压缩自写白名单重做）。
- **发布工程闭环**：候选镜像门禁成型（内存判据改 cgroup v2 `anon`、`VALIDATE_MEM=768 MiB`、model_check 四 stage 探针、DB 恢复演练）；NAS 生产发布 `release-20261126T091715` 全链路验收（门禁 1041 项、`pip-audit` 清白、GPU `['CPU','GPU']`、五条关键路由 200、线上 CSP 实测含 `script-src 'self'`）。
- **依赖 CVE 清零**：显式 pin 升至 `Pillow==13.0.0` / `fastapi==0.165.0` / `starlette==1.10.0` / `aiohttp==3.14.5`，CI 周期（每周一）复核。

### 11.2 当时规模（2026-11-28 历史快照，非当前）

| 项 | 数值 |
| --- | --- |
| app/ Python 模块 | 43 个，18,631 行（main.py 3,740 / admin.py 2,222 / db.py 1,943 / webapi.py 1,631 / admin_web.py 1,555） |
| 前端静态资源 | 3,095 行（JS + CSS，admin.css 615 / admin.js 570 / ui.css 488 / tokens.css 285） |
| tests/ | 98 个测试文件，17,635 行；CI 收集数下限 950 |
| 仓库体积 | pack 1.30 MiB；敏感文件零入库（data/ 下 24MB 本地运行数据全部 gitignore，仅 .gitkeep 入库） |

### 11.3 本次实测验证

- 全量 `unittest discover`：**Ran 1045 / FAILED (failures=3, skipped=5)**。3 项失败全部集中在 `tests/test_time_single_source.py`（TZ 环境驱动的偏移、local_stamp、上海零点边界）。
- **根因是本地环境而非代码**：本地测试 venv（Python 3.13.14）缺 `tzdata` 包 → `ZoneInfo('Asia/Shanghai')` 解析失败 → `common.local_tz()` 按设计 fail-safe 回退 UTC，测试期望 +8 故红。git 对拍 `a2e6135`（批次 5）与当前实现逐字相同，排除代码回归；生产容器（Linux 系统 zoneinfo）与 Linux CI 均绿，线上无影响。批次 5 时该模块本地 15 项全绿，说明当时环境里有 tzdata、后来丢失——典型的「本地环境漂移」。
- `uvx ruff check .` 通过；`tests/test_ci_collection_floor.py` 输出共收集 1045 / 下限 950 通过；`git status` 干净且与 `origin/main` 同步。

### 11.4 新发现的问题

1. **11-27 两个提交未回写任何文档**：`2dc8fba`（图库头部控件对齐）与 `017fc6a`（手机端图库图片加载失败——新增 `/api/gallery/media` 按需重签签名链接 + 客户端指数退避重试（上限 2 次）+ token 防并发覆盖 + `mediaUrl()` 归一化到页面源，修复签名链接过期后手机端图床 403）。IMPROVEMENT_PLAN.md 无对应轮次记录，这两个修复在 11-28 时**尚未发布 NAS**（线上仍是 2026-11-26 的 `release-20261126T091715`），已于 2026-11-29 随 `release-20261129T061534` 上线。
2. **本地测试基线红**（11.3 的 tzdata 事项）：建议把 `tzdata` 加进 requirements.txt（纯 Python 小包，Linux 上无害）或至少装进本地 venv 并记录最小测试依赖集——这正是 2026-09 分析 §6「缺 requirements-dev 说明」遗留项的实例。
3. **文档数字漂移（批次 8 D 组残留，2026-11-30 已收尾）**：README 与 ARCHITECTURE 的测试数、模块行数已对齐现行代码；本报告 §2 已标注历史口径。D-07 `config.example.yaml` 仍缺 `public_api/ai_classify/gallery_tags/notify.stall_alert` 等整段，属配置文件，按批次 8 文档收工令不在本次可改范围内。批次 8 其余文档项已随各批次落地（D-01 快照 60s TTL、D-02 镜像保留 3 release + 2 prev、D-06 admin.port 说明、H-01 gitignore 补齐均核实完成）。

### 11.5 遗留项全景（按依赖排序）

| # | 事项 | 状态 |
| --- | --- | --- |
| 1 | 浏览器交互复验：CSP 收紧后的确认弹窗、分类新增/删除、回收站交互（§31.5 本地 AX 点击 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE` 未完成） | 待 Browser 面板可用 |
| 2 | SIGTERM 优雅停机的 NAS 真实 `docker compose stop` 复验（§24） | 待下次发布授权，与 #4 同窗口 |
| 3 | 11-27 两个图库修复回写实施记录 + README/ARCHITECTURE/D-09 数字刷新 | 文档工作已完成；D-07 属配置边界 |
| 4 | 下次发布携带两个图库修复上线 | ✅ 2026-11-29 已随 `release-20261129T061534` 上线 |
| 5 | 批次 9 架构演进与旧批三 G4 整体迁移 | ✅ 已销账：不做，不在当前计划内 |

### 11.6 总体评价

相对 2026-09-29 首次分析，项目完成了一次系统性跃升：当时指出的「路由级测试为零」「发布门禁缺自动化」「依赖从未审计 CVE」三类结构性风险已全部关闭，安全姿态从「只读根文件系统 + 签名链接」升级到「非 root 零能力容器 + CSP 收紧 + CSRF 绑会话 + fail-closed 鉴权」；发布从手工脚本进化为带内存/DB 演练门禁的可审计流程。当前主要矛盾已从「补短板」转为「防漂移」：文档数字、本地测试环境、实施记录回写这三类小漂移若不定期对账，会重新侵蚀本轮建立的「文档可信」优势。批次 9 与旧批三 G4 已于 2026-11-30 销账，不做，不再作为后续计划。

### 11.7 2026-11-30 文档收尾补记

- **现行规模**：受版本控制的 `app/` Python 文件 49 个、18,322 行；`tests/` 文件 103 个、19,180 行。`main.py` 3,759 行、`admin.py` 689 行、`db.py` 1,943 行、`webapi.py` 1,689 行、`admin_web.py` 1,564 行。
- **现行验证**：`tests/test_ci_collection_floor.py` 实跑共收集 1128 项、导入失败 0、下限 950；全量 `python -m unittest discover -s tests -q` 输出 `Ran 1128 tests in 88.652s` / `OK (skipped=5)`；`uvx ruff check .` 通过。§11.3 的 1045 项与 3 项时区失败仅为 2026-11-28 历史环境记录。
- **现行发布**：2026-11-29 `tg-tgcollector:release-20261129T061534`，靛夜 2.0 R1-R4 已上线；2026-11-28 三阶段发布为 `release-20261128T154434`。权威回写见 `docs/OPERATIONS.md`。
- **批次状态**：批次 0-7 已完成；批次 8 本次仅做文档收尾并正式完成；批次 9 与旧批三 G4 已销账、不做。
- **范围边界**：本次未改代码、配置或测试。`config.example.yaml` 的 D-07 缺段与 `release.sh` 的 O-07/O-08/O-09 不属文档收尾范围，保持原样，不记作已完成。
