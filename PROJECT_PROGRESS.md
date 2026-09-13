# TG Image Ingestor · 项目进度清单

> 维护时间：2026-09-13 ｜ 服务器：192.168.31.95:58231 ｜ 容器：tgcollector（healthy）
> 说明：本清单从会话历史检索整理，覆盖历轮已完成功能与当前待办。

## 最新（2026-09-12）：可靠性、安全与发布闭环完善

- 权限分层：公开密钥只读，图库写操作要求管理会话；原图和缩略图改为限时签名访问。
- 采集解耦：新图先可靠入库，AI 使用版本化独立队列处理，模型批量任务不再阻塞采集。
- 数据迁移：回收站合库改为逐行校验、冲突回滚、源库保留，并在发布前使用数据库副本预检。
- 前端一致性：修复快速切换筛选条件时旧响应覆盖新页面的问题。
- 安全发布：保留服务器频道配置和 GPU 挂载，构建前备份运行镜像，失败自动回滚。
- 验证：生产 Python 3.12 候选镜像完整执行 122 项测试全部通过；发布后源码哈希一致、数据库 quick_check 正常、容器 healthy。
- 工程收尾：媒体与运行时工具已从主入口拆分；60 个失效的一次性部署脚本已从本地和服务器清除。
- 凭据恢复：SSH、管理员与 Redis 密码已按用户要求恢复原值；本地部署配置与服务器配置一致，TG、Redis、MoviePilot 均为 healthy。
- 管理页反馈：标签规则、AI 验证和图库检测的表单错误统一返回原页面显示，不再跳到无关错误页；新增 3 项回归测试并部署，生产镜像共 119 项测试通过。
- 架构与文档：按当前入库、AI 队列、统一鉴权、主库审核和安全发布链重写架构文档；同步 README 与功能路线，并清理本地及服务器过期材料。
- TG 日志审计：修复 `orphan-*` 虚拟频道缺失文件被错误加入 Telegram 重试队列的问题；清理 1822 条历史无效错误，重建 1 个孤儿索引，图库与 DB 恢复一致。发布快照进入正式轮换备份目录，成功后自动清理暂存目录。
- 配置恢复：发现分类与 AI 配置被旧简化版本覆盖，已从 `config-20260910-125711-519596.yaml` 恢复完整配置并同步本地。9 个分类共 23 个来源全部解析；AI 为 11 标签、24 条关键词和 33 条提示词，NudeNet 启用。随后重建 `labels_emb.npy` 为 33×512，容器 healthy、无 OOM。
- 错误重试：查询会先限定为当前已启用且成功解析的频道，再应用每轮数量上限；历史已移除频道即使积累大量较新错误，也不会挤占有效频道的重试名额。空频道配置会直接返回，不产生无效查询。
- 当前镜像：`tg-tgcollector:release-20260913T113034`（`sha256:1a75a342844d87d2d1ea031724a9114936b9b685ba29933f59782be2fd559468`）；发布标识：`20260913T113020399358Z`；回滚标签：`tg-tgcollector:prev-20260913T113034`。

## 最新（2026-09-10）：AI 识别精准度优化（方案 ①③⑤）+ 全库扫描 Bug 修复

### 1. 识别引擎重写（app/ai_classify.py，802 行）
- **① 局部裁剪融合**：`crop_fusion=true` → 整图 + 上 1/3 + 下 1/3 各打一次分，逐标签取最大（4 crop 去掉与中段重叠度最高的中图，3 crop 精度反升且快 25%）。单张 1.37s（CPU 3 线程）。
- **③ 每标签多 prompt**：标签描述用 `|` 分隔，每条生成一行向量（11 标签 × 3 = 33 行），取该标签全部描述的最大相似度；`labels_emb.npy` 已重建。
- **⑤ GPU 实测结论**：Intel iGPU（AzureExecutionProvider/OpenVINO GPU）与 CPU 相同或更慢（1756 vs 1373ms/张），**无部署价值**，已定案 `device=cpu`（auto→GPU→CPU 回退保留）。GPU 驱动已 bind-mount 进容器（保留可用）。
- **配置更新**（服务器 config.yaml 权威，带 BOM）：11 标签 × 3 描述、`device: cpu`、`crop_fusion: true`、`negative_prompt: ""`。
- **验证**：8 分类样本命中 6/8（旧引擎 1/8）。

### 2. 全库扫描连续失败 Bug（关键）
- 现象：12:03 全库扫描"模型连续失败 30 张，已中止"。
- **根因**：逐 crop 推理改造时 `sess.run(...)[0]` 返回 `(1,512)` 未去 batch 维，`np.asarray` 后变成 `(3,1,512)`，`sim[s:e]` 切片为空 → `zero-size array to reduction` 异常，全部图片失败。
- **修复**：`embs.append(e[0])` 去 batch 维。实测待扫前 30 张 **30/30 全部通过**（修复前 0/30）。
- 附带优化：逐 crop 推理后内存峰值 1.06GB → **548MB**（1GiB 容器内安全，不再贴上限）。

### 3. 状态
- 已按用户指令：**暂停全库扫描**（stop 303 成功）+ **清理所有识别数据**（12789 张 active：tags 清空、ai_scanned=0；image_tag_sources 的 ai 记录删除；无 manual/rule 保护标签）。
- 当前为干净状态，等待用户指令后再触发"开始全库分类"（action=ai_classify 增量 / reset_ai_classify 清数据重扫，POST /admin/action）。
- 本轮全部本地/服务器临时脚本已清理。

---


## 最新修复（2026-09-08）

### 1. 人工验证集 ↔ 逐标签评估 ↔ 阈值建议 全链路修复（此前关联断裂）
- 根因 A：`_compute_metrics/_enrich_metric` 把“样本分布”绑定为“已复核且已有分数”，而历史复核数据无 score → 全标签 0 正 0 负。已改为：样本数 = 已复核且预期明确的数据；指标 = 已评分子集；无分数时提示“需重新计算指标”。
- 根因 B（关键）：`_preprocess_image` 已返回带 batch 维 (1,3,224,224)，`clip_analyze_batch` 又 `np.stack` → 5D 输入，ONNX 报 `Invalid rank Got 5 Expected 4` → 批量推理全失败 → 评估补分全 None、**历史“全库分类一个标签都没添加”亦由此而来**。已改为 `np.concatenate(..., axis=0)`。
- 验证：评估 301 张全部写回 score；页面显示真实指标（黑丝 90.3%/白丝 83.9%/jk 100% 精确率/旗袍 83.3%），“应用 2 个可靠建议”按钮可用；古装 0% 为识别词/样本问题，建议调整识别词后重评。

### 2. 图库选择删除（新增）
- 画廊新增选择模式（顶部“选择”按钮）：点击卡片勾选、底部“已选 N 张 / 删除选中 / 取消”。
- 后端 `/api/gallery/delete`（需 key 或 admin 会话）→ `similar_review.recycle` 移入回收站（7 天可在管理端恢复）+ 清理缩略图。前端 confirm 文案与后端一致。
- 实测：选择 2 张 → confirm 弹窗正常（含换行文案）→ 取消未删除。

### 3. 垃圾图历史决策迁移 + 页面修复
- junk_review 主库表空转问题：一次性迁移脚本将 junk_scan.json 历史 454 条决策（deleted 128 / kept 326）导入主库，计数恢复。
- 垃圾图列表接口改为主库 `junk_review` 表（/admin/junk/list），扫描进度/决策不再依赖 JSON 快照。

### 4. 其他修复
- gallery_html.py JS 内 `\n` 被 Python 三引号字符串解释为真实换行 → 渲染页 JS 语法错误（画廊白屏“正在加载分类...”）→ 改为 `\\n` 后渲染 JS 通过 node 校验。
- PWA（manifest/SW/icon.svg）已确认在线上生效（此前记录为未完成，实际已部署）。

### 验证范围
- 容器 healthy；/api/health 200；delete 路由 403（未带 key）→ 正常流程可用；AI 分类页/图库页/图库检测页均正常渲染。
- 清理：本轮全部本地诊断/部署脚本与服务器 /tmp 临时文件已删。

---
## 最新页面调整（2026-09-07）

- “垃圾图检测”统一更名为“图库检测”，兼容 `/admin/junk`。
- 相似图检测、状态、历史记录及磁盘自动清理从运行概览迁入该页。
- 审核入口改为“审核候选 / 回收站 →”，等高按钮、主题适配与手机纵向布局。
- 清理配置保存或任务提交后返回 `/admin/junk#disk-cleanup`；立即清理使用已保存条件。
- 106 项容器测试通过，1440/390 浏览器布局和页面入口验证通过；未触发生产磁盘清理。
- 当前页面操作以 [图库检测使用说明](docs/LIBRARY_DETECTION_GUIDE.md) 为准，下文保留历轮进度记录。

---

## 一、待办任务清单

### Tier 2（已全部完成 ✅ 2026-09-03）

| # | 任务 | 说明 | 状态 |
|---|------|------|------|
| 1 | 缩略图生成 + 画廊提速 | 新建 thumbs.py，WebP 长边 480px quality78，懒生成 + 后台批量预热；6560 张全部生成（123MB，压缩比约 20:1），画廊/相册墙加载缩略图，点击才看原图 | ✅ 完成 |
| 2 | 图库统计分析 | 新增 /api/stats/analytics + 管理台独立"图库统计"页（/admin/stats）：分类占比条形、每日入库趋势 SVG 折线柱状、频道热度 Top20；趋势天数 7/14/30 可切换 | ✅ 完成 |
| 3 | 画廊与 Admin 会话复用 | 后端 cookie 优先鉴权；画廊加载成功即显示绿色"会话已认证"徽标，admin 登录后免输 API Key 直接浏览；403 引导去 /admin 登录 | ✅ 完成 |
| 4 | 门户状态点集成 | 门户三卡片动态状态点：画廊"已登录可浏览"、TG 采集器"已连接/重连中"（绿/黄）、管理台"已登录/未登录"；补 warn 样式 | ✅ 完成 |
| 5 | 仪表盘刷新失败反馈 | 刷新失败时 dashboard.stale → 卡片变灰(opacity.55+grayscale)+右上角"状态刷新失败"提示+system-status"数据可能已过时"；指数退避 | ✅ 完成 |
| 6 | 后台任务进度可视化 | 管理台后台任务列表渲染进度条：解析"已处理 X/Y"→ 百分比进度条（running 动态条纹动画 + 完成 100%），label + 状态徽标 + 时间 | ✅ 完成 |

### 按序号推进（docx 18 项清单缺口 9/10/12，2026-09-04）

| # | 任务 | 说明 | 状态 |
|---|------|------|------|
| 9 | 相似图增强 | pHash + dHash 双通道；dHash 索引重建（6560 张）；相似图扫描 15 对；**自动删除较次一张并记录**（similar_dupes 表 + 状态快照，被删图 status=duplicate_similar 不进画廊）；被删图哈希仍参与后续去重判定 → **防止再次下载**；截图类图片同样纳入检测（photo/image/* 均走 SHA256+pHash/dHash 去重）；管理页"最近删除的相似图"记录表 | ✅ 完成 2026-09-04（实测删除 15 张，图库 6560→6545） |
| 10 | 速率/配额保护 + Redis 加速 | 复用服务器 Redis（redis stack 8.10，tg_default 网络别名 redis，redis==5.2.1 入 requirements）；redis_conn.py 惰性连接 + 每日下载计数（Redis 失败降级内存）；DownloadLimiter 加 record_download/today_count/window_usage；状态快照加 quota 字段（today_downloads/daily/hour/minute 限额 + 窗口用量 + dc_id + redis_ok）；入库成功后计数 | ✅ 完成 2026-09-04（redis_ok=true，quota 面板上线） |
| 12 | AI 自动分类 | `ai_classify.py` 提供关键词、Chinese-CLIP 与可选 VLM；`ai_jobs.py` 在图片事务入库后执行持久、可重试的后处理，记录配置指纹、结果状态和重试时间。管理台支持启停、阈值、标签、单图诊断、人工验证和全库任务；画廊支持 AI 标签筛选。 | ✅ 已完成并部署；全库运行由管理台显式控制 |

### Tier 3（进行中，依据《Telegram图库项目对比分析与改进建议.docx》18 项清单第 13-18 项）

| # | 任务 | 说明 | 状态 |
|---|------|------|------|
| 13a | 收藏 + 标签系统（规则引擎前置） | db.py：images 表加 favorite/tags 列（幂等迁移）+ 索引 + set_favorite/set_tags/get_image + gallery 筛选；webapi.py：/api/gallery 加 favorite/tag 参数 + POST /api/gallery/favorite + POST /api/gallery/tags；画廊前端：卡片收藏按钮 ★/☆、标签 chips 点击搜索、顶部"★收藏"筛选 chip | ✅ 完成 2026-09-04 |
| 13 | 自动化规则引擎 | config.yaml 新增 tag_rules 段；app/tag_rules.py 匹配引擎（分类/频道/宽高/体积/日期 → 标签）；入库自动打标（get_tag_rules TTL 缓存 10s 热更新免重启）；管理台独立"标签规则"页（/admin/tag-rules）增删改 + 一键应用全库；实测 jk 宽≥2000 → "高清,精选" 命中 7 张 | ✅ 完成 2026-09-04 |
| 14 | PWA 支持 | 画廊离线缓存、手机加主屏像 App | ✅ 完成 2026-09-04 |
| 16 | 登录失败锁定 / 接口限流 | 登录连续失败 5 次锁定该 IP 15 分钟（429）；公开 /api/random 每分钟 120 次/IP 滑动窗口限流 | ✅ 完成 2026-09-04 |
| 17 | 磁盘自动清理策略 | 按「入库超过 N 天」删除旧图（可加体积/宽度上限），后台周期执行 + 管理页一键立即清理；实测删 0 张（keep_days=3650 保护值） | ✅ 完成 2026-09-04 |
| 18 | 元数据导出 | 独立「数据导出」页（/admin/export）：分类清单表格 + 下载 CSV（6560 行）/ JSON（2.6MB） | ✅ 完成 2026-09-04 |
| 15 | 多账号采集 | 架构改动大，评估后决定 | ⏳ 待评估 |

### 遗留问题（已绕过，非阻塞）

| # | 问题 | 现状 |
|---|------|------|
| L1 | 扫码登录 QR 反复失败 | 已改用手机号验证码登录成功，QR 登录保留但未启用 |

### 2026-09-04 垃圾图检测专项修复

| # | 修复 | 说明 | 状态 |
|---|------|------|------|
| J1 | OCR 超时保护 | detect_text 的 engine 推理包线程池 + 30s 超时，异常大图/坏图卡死时自动跳过该图继续扫描（_OCR_POOL max_workers=2）；全库 6497 张扫描全程无卡死完成 | ✅ 已部署 |
| J2 | 删除计数封顶 | deleted_count 原取 junk_log_lines(limit=50) 最近 50 行 → 封顶 50 不再增加；新增 junk_deleted_count() 读日志总行数；admin_web.py /admin/junk/list 与 render_junk_page 初次渲染均改用总数 | ✅ 已部署 |
| J3 | 删除后图片刷新重现 + 缩略图 404 | 历史删除未落盘 scan 状态（日志 129 行 vs scan 仅 42 条 deleted）；对齐脚本将删除日志中 id 标为 deleted（69 条补齐，现 deleted 111 / pending 343）；删除时同步清理 thumbs 缩略图缓存 | ✅ 已部署 |
| J4 | 扫描断点续传全量完成 | 容器重启后 SCAN_STATE 归零，重新触发扫描从 cursor 续传；21:34:27 全库扫描完成：扫 6530 张、发现疑似 405 张（pending 343 / deleted 111 / 其余 kept 或非疑似） | ✅ 已验证 |
| J5 | 图库数量显示错误 | 垃圾图页 total 原为扫描启动快照（6441），删除后与图库实际（6423）不符且 pct 超 100%；改为实时 DB 统计（/admin/junk/list 与 render 均取 count_active_images），pct 上限 100% | ✅ 已部署 |

### 2026-09-04 垃圾图分批工作流（增量扫描 + 完成归档 + 自动扫描）

| # | 功能 | 说明 | 状态 |
|---|------|------|------|
| B1 | 已扫图不再重复扫描 | images 表新增 junk_scanned 列（幂等迁移 + 索引）；scan_all_images 改增量模式：只扫 `junk_scanned=0` 且 active 的新图（image_records_unscanned 分页），扫过即批量标记（每 24 张 + 收尾 flush），已扫描/已确认（kept/deleted）不再重扫；历史图初始化全部标记（unscanned=0） | ✅ 已部署验证 |
| B2 | 「完成本轮」按钮 | 垃圾图页新增"完成本轮"按钮：把当前所有待确认(pending)标记为保留(kept)归档（complete_batch），本轮结束；归档后不再列出、下次不再扫描；新入库图自动开始新一轮累计 | ✅ 已部署验证（326 张归档测试通过） |
| B3 | 新图下载后自动扫描 | 采集入库（save_image_and_mark_processed 后）调 maybe_auto_scan_junk()：未扫描新图>0 且无扫描在跑时自动启动后台增量扫描（_AUTO_SCAN_FLAG 防抖 + SCAN_STATE running 双保险）；未点「完成」前 pending 持续累计 | ✅ 已部署（待真实新图入库自然验证） |
| B4 | 页面状态显示 | 疑似行显示"待确认 N · 已归档 M · 已删除 K · 待扫新图 X"；list 接口加 kept_count/unscanned；完成按钮实时禁用/计数（updateProgress） | ✅ 已部署 |

### 2026-09-04 其他修复

| # | 修复 | 说明 | 状态 |
|---|------|------|------|
| F1 | junk_complete 白名单缺失 | AdminServer._action 的 allowed 集合漏 junk_complete → 报"不支持的操作"；补入 | ✅ 已部署 |

---

## 二、已完成功能清单（含历轮全部）

### A. 核心架构 / 部署
- [x] 三入口统一门户：门户 / 管理台 / API 合并到 webapi 58231
- [x] botproxy 独立冷门端口 59311
- [x] 取消独立管理端口（原 54732），统一走门户端口
- [x] 端口全部改用冷门端口
- [x] 网页版 TG 登录（手机号登录成功）
- [x] botproxy 代理鉴权开关（可关闭）
- [x] 管理页登录页美化
- [x] 统一门户页（桌面 + 移动端）

### B. 采集 / 数据处理
- [x] Telegram 图片采集、分类入库
- [x] 多频道管理、历史补采 + 实时监听 + 游标断点续采
- [x] 图片尺寸/文件大小/最大像素过滤
- [x] 下载限速、随机延迟、失败重试
- [x] SHA256 精确去重 + 低内存 pHash 相似去重
- [x] SQLite 记录处理状态，重启不重复采集
- [x] 失败消息自动重试，单事务写入
- [x] 每日 03:30 自动去重
- [x] 孤儿索引重建（orphan 分类）
- [x] 重复清理
- [x] 私房分类
- [x] 分类独立过滤规则，保存后热更新并补采

### C. API
- [x] 公开随机图 API（`/api/random`，API Key 可在管理页设置）
- [x] 图片 API 批量获取（5/10/15/20 / 单个 / 自定义，适配 tpzx.js）
- [x] 图库私房命令
- [x] /api/random 支持 tag 参数：按 AI 标签随机出图（count 批量 / exclude 排除 / json+302 两种模式，2026-09-04）
- [x] /api/tags 热门标签接口（按 images.tags 统计 top N，供画廊菜单/命令，2026-09-04）
- [x] 标签数据合并（数据层）：汉服/和服→古装(429)、JK制服→jk(960)，405 行更新+去重，2026-09-04
- [x] /api/tags 支持 config.yaml gallery_tags.hide 过滤（画廊菜单隐藏项，2026-09-04）
- [x] /api/types 支持 ?tag= 过滤（返回含该标签的分类目录，2026-09-04）
- [x] Tier 1 新增：/api/gallery（列表）、/api/gallery/groups（相册分组）、/api/gallery/meta（元数据）
- [x] /api/status（管理台状态）、/api/health（健康检查）

### D. 画廊（Tier 1 完成 + 历轮）
- [x] 照片墙可滚动浏览
- [x] 灯箱全屏查看 + 幻灯片自动播放（▶/❚❚、4 秒切换、计数器、←/→/ESC 键盘）
- [x] 画廊搜索（文件名/来源频道/采集日期，防抖 + chips）
- [x] 高级筛选（频道/宽高/宽高比/日期范围）
- [x] 分类相册视图（按来源频道分组，封面 + 数量，点击进入）
- [x] 背景随机切换（可暂停/跳过）
- [x] URL 直达分类（?category=）
- [x] AI 标签菜单（✨ AI 标签 chips 区，从 /api/tags 拉取热门标签，点击筛选 /?tag= 直达，2026-09-04）
- [x] 标签菜单精简：服务端 gallery_tags.hide 驱动，只显示前 12 个有意义标签（2026-09-04）
- [x] 深浅主题切换
- [x] Tier 2：缩略图生成 + 后台批量预热（画廊/相册墙加载缩略图提速）
- [x] Tier 2：会话认证徽标（admin 登录后免输 API Key 直接浏览）

### E. 管理台
- [x] 运行状态仪表盘（今日新增/失败/重复/跳过、图库总量/容量、磁盘/内存/数据库）
- [x] 分类配置独立页 + 双列布局
- [x] 随机图 API 独立配置页（导航栏入口，独立页面）
- [x] 快捷操作移顶、从运行状态栏独立
- [x] Tier 1：最近处理记录面板（失败/跳过/重复，时间 + 徽标 + 原因）
- [x] Tier 1：频道健康监控（最后更新 + 掉线标红，warn/idle/empty 状态）
- [x] 批量启用/停用分类
- [x] 配置备份 / 恢复（二次确认）
- [x] 深浅主题切换（含浅色模式错误修复）
- [x] 统计卡点击交互、仪表盘卡片交互
- [x] 手机端导航栏修复（560px 断点显示换行按钮）
- [x] 统计卡竖排幽灵修复、登录页按钮间距、主题图标修复
- [x] Tier 2：图库统计独立页（/admin/stats，分类占比/入库趋势/频道排行，7/14/30 天）
- [x] Tier 2：门户状态点集成（三卡片动态绿/黄状态点）
- [x] Tier 2：仪表盘刷新失败反馈（卡片变灰 + "数据可能已过时"提示）
- [x] Tier 2：后台任务进度条可视化（running 动态条纹 / 完成 100%）
- [x] OCR 垃圾图检测独立页（/admin/junk）：rapidocr_onnxruntime 识别聊天截屏/文字广告，判定=文字框≥8 或 面积占比≥8%，疑似清单缩略图预览 + 批量删除（删 DB+文件+日志+Bot 通知）（2026-09-04）
- [x] 管理台导航统一：运行概览/分类配置/标签规则/AI分类/API管理/图库统计/数据导出/垃圾图检测/图库画廊/返回门户（8 页全部补齐）

### F. 通知 / 运维
- [x] Bot 通知全量告警（tgbot-token.txt，发往指定群）
- [x] 测试通知 / 发送日报
- [x] 同类错误通知冷却合并，避免刷屏
- [x] 连接守卫
- [x] 每日 SQLite 完整性检查、在线备份、轻量优化

### G. 工程 / 其他
- [x] 管理页 CSS/JS 拆分独立静态文件
- [x] 深浅主题统一（门户/登录/画廊/admin）
- [x] 测试文件清理（本地 + 服务器）
- [x] 备份下载到本地保留、删除服务器备份
- [x] 桌面版 TG 登录验证（网页登录相关）
- [x] Tier 3-13a：图片收藏系统（画廊 ★收藏 按钮 + 收藏夹筛选）
- [x] Tier 3-13a：图片标签系统（卡片标签 chips + 点击搜索 + 标签筛选 API）
- [x] Tier 3-13：自动化标签规则引擎（入库自动打标 + 全库应用 + 管理页配置）
- [x] Tier 3-14：PWA 支持（manifest + Service Worker 离线缓存 + SVG 图标 + 画廊可加主屏）
- [x] Tier 3-16：登录失败锁定（5 次锁 IP 15 分钟）+ /api/random 接口限流（每分钟 120 次）
- [x] Tier 3-17：磁盘自动清理（入库超 N 天删旧图，可加体积/宽度上限，后台周期 + 一键立即清理）
- [x] Tier 3-18：元数据导出（分类清单页 + CSV/JSON 下载，含标签/收藏/尺寸等全字段）
- [x] sillygirl 自动适配（2026-09-04）：TG 新增 /api/categories（目录分类 + AI 标签分类统一清单，api_key 鉴权）；tpzx.js 动态化——loadApi 清 require 缓存（gallery_api.js 热加载）+ fetchAiTags 拉取 AI 标签合并为分类 + menu 动态分组（本库/外部 + AI标签）；sillygirl 文件替换即自动注册（免重启），AI 标签增删后 API 分类 / 插件命令 / 菜单自动同步

---

## 三、关键 Bug 修复记录（近轮）

- [x] 相册默认分类 bug：首次进入默认选中 anime(0) 空分类 → 改为默认"全部"
- [x] 灯箱播放按钮失效：内联 onclick 无法访问 IIFE 作用域函数 → 暴露到 window
- [x] 管理台频道健康全"暂无入库"：recent_processed 键名 time/created_at 不一致导致整个快照异常 → 修正键名
- [x] 相册分组 key 用 channel_title 而非 channel_key → 修正
- [x] 日期筛选 ISO8601 比较 bug → 用 substr 截取日期比较
- [x] 画廊默认分类渲染、albumLoading 竞态

---

## 四、关键信息备忘

- 管理凭据、API Key 与 SSH 凭据：仅保存在本地环境文件或密码管理器，不在项目文档记录明文
- 部署目录：/vol1/1000/TG（代码 app/，静态 data/static/）
- 端口：webapi 58231 ｜ botproxy 59311
- 数据（2026-09-07 晚 DB 实测口径）：有效图片 **5318** 张（active）、相似重复/已删哈希 **1142**（deleted_hashes 与 duplicate_similar 一致）；16 频道；全部已 AI 扫描（ai_scanned=1），其中 **3060** 张带标签（古装 895 / jk 729 / cosplay 448 / 美乳 222 / 黑丝 186 / 美臀 149 / 白丝 76 / 涩涩 34）；AI 分类当前暂停（.ai_classify_paused 存在，启用标记缺失，重启不自动续跑）
- 注意：早期记录"6383 张（09-07 10:00 相似清理后）"为当时快照；15:35 之后人工审核又清理约 1065 张（计入 deleted_hashes/duplicate_similar），故最新 active=5318。历史操作记录保留原值，后续一律以 DB 实测为准
- 编码铁律：gallery_html.py=noBOM+CRLF，webapi.py=BOM+CRLF，main.py=BOM+LF，admin.py=noBOM+LF，db.py=noBOM+LF
- 重建：`cd /vol1/1000/TG && docker compose up -d --build --force-recreate tgcollector`

---

## 五、代码审查修复（2026-09-04，全库 22 模块通读）

> 起因：用户要求"从头到尾梳理代码找隐藏 bug"。已通读 common/auth/limiter/redis_conn/phash/db/main/ai_classify/junk_detect/tag_rules/notify/botproxy/indexer/thumbs/healthcheck/login_html/index_html/webapi/admin_web/admin/gallery_html。以下为确认并已修复的 bug。

| # | Bug | 修复 | 状态 |
|---|-----|------|------|
| B1 | **删除后"不再下载"未实现**：垃圾图/手动删除用 `delete_image_record` 物理删行，`sha_exists`/`phash_candidates`/`dhash_candidates` 查不到 → 同图跨频道/消息会再次下载入库 | db.py 新增 `deleted_hashes` 表（sha256/phash/dhash + 幂等建表索引）+ `record_deleted_hash()`；三个去重查询 UNION 联合查该表；junk_detect.delete_junk_items 删除前用 `get_image_full` 取哈希写入 | ✅ 已部署验证 |
| B2 | **鉴权口径分裂**：`_check_api_key`/`_check_auth` 曾使用固定默认值，管理台修改 public_api.api_key 后部分接口仍读取旧值 | 两处改用 `_public_api_key()`（读取当前配置并回退默认值） | ✅ 已部署验证（错误 key 403、正确 key 200） |
| B3 | **入库钩子 ai_scanned 语义错误**：`enabled=True` 但无 CLIP、关键词为空时也标 `ai_scanned=1`，新图永久跳过后续 CLIP 全量分类 | 仅当确实跑过 CLIP 或命中关键词才 `_ai_inline_done=1`，否则留给全量分类 | ✅ 已部署 |
| B4 | **tag 筛选 LIKE 子串误匹配**：db.gallery_query 与 webapi._random_by_tag 用 `tags LIKE %tag%`，筛"美"误命中"美女"、短词误命中 | 改为 `(','||tags||',') LIKE ? ESCAPE '\'` 精确段匹配（转义 % _） | ✅ 已部署 |
| B5 | **CLIP labels_emb.npy 行序对齐**（疑点） | 服务器实测 npy shape=(26,512)，与 CLIP_LABELS 26 类行数完全一致 → 排除 | ✅ 验证排除 |
| B6 | **AI 分类进度数字越界**：total 为启动快照，扫描期间新入库图使 scanned>total，detail 显示"已分类 X/total"越界 | `_touch_progress` 用 min(scanned,total) 显示 | ✅ 已部署 |
| B7 | set_favorite 用 `total_changes>0` 判断成功（隔离场景下基本正确但脆弱） | 保留（影响面仅收藏接口 200/404 判断，实际隔离连接下正确），未改 | ⏸ 低危 |
| B8 | 相似图 `_decide_keep` 默认只按文件大小选择 | 已改为依次优先收藏、分辨率、文件大小和较早入库；清理时同步删除缩略图并写入永久哈希墓碑 | ✅ 已修复 2026-09-07 |
| B9 | tag_rules 频道字段：管理页自由文本 vs 匹配用 channel_key（数字）语义不明确 | 已在规则页提示"频道=频道 key（管理台频道列表可见）"，未改代码 | ⏸ 待用户确认 |
| B10 | 登录状态 `_LOGIN_STATES` 内存表只增不减 | 低危（重启即清），未改 | ⏸ 低危 |
| B11 | **全量分类容器重启后不续跑**：`run_ai_classify_all` 是点按钮触发的一次性后台任务，进程死亡即停，用户反馈"没有继续跑分类" | main() 启动时若 ai_classify.enabled 且 `unclassified_count()>0` 自动 `start_background(run_ai_classify_all())` 断点续传；实测日志"启动续跑 AI 全量分类：剩余 2924 张未分类"、进度 200/2924、unclassified 2924→2874→2724 持续下降 | ✅ 已部署验证 |
| B12 | **CLIP 阈值过高导致零命中**：用户设全局 0.35/美女 0.45，但 CLIP ViT-B/32 相似度实测普遍 0.22~0.30（涩涩图最高 0.296），全库任何图都达不到 0.35 → 全量分类跑 1800 张一个标签都没加（现有 jk/古装/cosplay 全来自关键词规则） | 实测 5 张样本相似度分布后，按用户确认改为全局 **0.26**、美女 **0.30**（config `ai_classify.model.threshold` + 新增 `strict_thresholds`，ai_classify.py 支持 config 覆盖）；清空全库 ai_scanned+tags 重新全量。实测 300 张命中 339 张：涩涩258/白丝168/黑丝144/美乳133/美臀131/cosplay121…美女2（严格阈值生效） | ✅ 已部署验证 |
| B13 | **黑丝/白丝大量误标**：0.26 阈值下 97% 命中集中在 0.26~0.30 擦边区（黑丝/白丝被打图 217/250 张全来自 CLIP，样本文件名/频道零关键词命中，涩涩频道图大量被误判为穿丝袜） | 实测 300 张样本 26 标签分数分布（p90/max），按用户要求"每个标签按最高可设置的阈值设置"：**26 个标签全部写入 strict_thresholds（各自 P90 档位）**，如涩涩0.30/黑丝0.29/白丝0.29/美乳0.29/美臀0.28/美女0.28/cosplay0.28…判别力弱的皮衣0.22/外套0.21 单独定档防止失效；停容器→宿主清空（修复 root-owned 属主 1000:1000）→启动自动续跑。实测重扫 50 张标签均衡：职场装15/古装14/瑜伽服12/女仆装10/美臀10/黑丝9/白丝8/美女7…黑丝白丝不再霸榜 | ✅ 已部署验证 |


## 2026-09-05 维护部署

- 已核对：变更前本地与服务器应用代码、测试、依赖一致，Compose 不同；已将本地同步为服务器的 1GB 内存、2 CPU 配置。
- 修复 set_favorite 与 reset_ai_classify 使用连接累计更新计数的问题，改为当前语句 rowcount。
- Telegram 临时登录会话增加 10 分钟过期、30 秒周期回收、退出清理；取消登录等待断连后清理临时文件。应用 session 失败时保留临时文件。
- 修复两步验证提示不能触发前端密码输入、密码提交仍重复发送验证码的问题；二维码轮询检查登录类型和过期状态。
- 更新过时的分类页面、dHash 测试；新增数据库与登录生命周期回归测试。服务器 Python 3.12 镜像中 44 项测试全部通过，无跳过。
- 已部署到 /vol1/1000/TG；容器 healthy，重启计数 0；门户、画廊、管理登录页、健康接口均 HTTP 200；修改代码和 Compose 两端 SHA256 一致。
- 回滚备份：/vol1/1000/TG-backup-20260905-211127（原代码、配置、在线数据库备份、旧镜像 ID）；旧镜像标签 tgcollector-rollback:20260905。
- 多账号采集：用户明确本次不实施，另做。未重新运行全库分类或删除图片。


## 2026-09-05 提示词同步与模型优化

- 16 项豆包英文提示词已同步，Chinese-CLIP 标签向量已重建。
- 24 张样本全部推理成功，新提示词 10 张命中；此数不是准确率。
- 已部署 ONNX 线程限制、分类/重建互斥、缓存自动失效、向量原子写入及错误日志。
- 49 项测试全部通过；优化前后 24 张样本输出一致，容器 healthy。
- 整体方向及备份位置详见 docs/optimization-and-model-test-20260905.md。

## 2026-09-06 文档与 UI 优化

- 新增 `docs/FEATURES_AND_ROADMAP.md`，按采集、处理、AI、画廊、管理台、API 与运维列出现有能力，并给出 P0–P2 完善方案和验收标准。
- README 补充功能索引、当前画廊/AI/运维能力，并修正登录锁定时长；项目文档不再记录明文凭据。
- 画廊增加可见搜索与清除操作，取消嵌套滚动，人物图片卡改为 4:5，优化桌面间距和手机双列布局。
- 管理台导航改为单行横向滚动，内容区域加宽，状态卡与详情区自适应；手机快捷操作和配置操作固定两列。
- 修正登录锁定响应的 `Retry-After` 为实际 900 秒。
- 服务器源码补齐 `app/static/admin.js`；53 项测试通过，门户、画廊、登录页与健康接口均返回 200，桌面/手机截图检查通过。
- 回滚目录：`/vol1/1000/TG-ui-backup-20260906`；镜像标签：`tgcollector-rollback:ui-20260906`。

## 2026-09-06 AI 人工验证第一轮与第二阶段优化

- 第一轮 960 张已全部复核：人工正样本 143，负样本 817。
- 评估建议增加最低样本量、最低精确率和 F1 提升门槛，避免少量正样本导致阈值过拟合。
- 已应用 5 个可靠阈值：黑丝 0.3733、古装 0.3236、美乳 0.3614、美臀 0.3562、涩涩 0.3296；美女等低可信建议保持不变。
- 候选生成由覆盖旧结果改为按轮次追加，旧人工结果完整保留；新候选在图库范围内均匀抽样。
- 第二轮只补充 11 个正样本不足的标签，每类 20 张，共 220 张；当前总计 1180、已复核 960、待复核 220。
- 验证区、过期令牌自动更新、桌面和手机布局均通过真实 Edge 测试；68 项容器测试通过。
- 详细报告：`docs/ai-validation-round1-analysis-20260906.md`。

## 2026-09-06 AI 人工验证第二轮完成

- 两轮累计 1180 张全部复核，正样本 162、负样本 1018；第二轮新增 19 个正样本。
- 合并评估完成：第一轮应用的黑丝、古装、美乳、美臀、涩涩阈值全部保持，没有新的建议达到安全应用条件。
- JK 正样本增加到 9；美女增加到 12，但低阈值建议精确率仅 18.8%，保持严格阈值 0.42。
- 修复 `reset_ai_classify()` 清空所有标签的问题：重分类现在只移除当前 AI 标签，保留人工标签和标签规则结果，并增加回归测试。
- 第二轮验证集与重分类前 SQLite 均已独立备份；全库 6451 张使用稳定阈值重新分类。
- 全库重分类完成：6451/6451 已扫描、未分类 0；6293 张至少命中一个标签，158 张无标签，4727 张为多标签。
- 清理服务器生产目录中的临时/失效备份文件，以及 `/vol1/1000` 顶层 30 个历史 TG 测试与阶段备份目录，共释放约 635.1 MiB；保留生产数据、当前模型、验证结果、数据库安全备份与最新代码回滚目录。
- 服务器端 69 项回归测试通过，健康检查正常，容器重启次数 0。
- 真实 Edge 验收通过：人工验证 1180/1180、待复核 0，页面与导航无横向溢出、无浏览器脚本错误。
- 详细报告：`docs/ai-validation-round2-analysis-20260906.md`。

## 2026-09-07 AI 人工验证第三轮优化

- 验证候选改为高分、阈值附近、阈值下方难例分层抽样，后台生成并由验证区域自动轮询进度。
- 阈值目标改为 F0.5；可靠建议要求正负样本各至少 10、精确率至少 80%、召回率至少 25%、真阳性至少 5、F0.5 提升至少 3 个百分点。
- 黑丝/白丝互斥改为比较各自超过阈值的余量，单图诊断保留排除原因。
- 第三轮生成 270 张：15 个目标标签各 18 张；高分 77、边界 90、难负样本 90、发现样本 13；三轮累计 1450、已复核 1180、待复核 270。
- 用户继续完成第 3–6 轮；删除标签前六轮累计 1756 张已全部复核，正样本 414、负样本 1342、待复核 0。
- 用户随后删除校服、职场装、泳装、婚纱，配置中女仆装也已不存在；已清除数据库标签、验证记录、相关关键词和阈值，并重建 11×512 标签向量。有效验证集现为 1230 条，全部已复核（正 386、负 844）。
- 隔离环境与生产容器 73 项测试均通过；真实 Edge 页面验收通过；服务器配置未被部署覆盖。
- Docker 清理旧回滚和悬空镜像释放 1.131 GB，只保留当前镜像和最新回滚镜像。
- 新互斥逻辑的全库重分类运行至 1077/6460 后按用户要求暂停；随后已清除 6460 张有效图片的 AI 标签结果并将识别状态全部重置为未识别，暂停文件继续生效，新图入库也不运行 AI。清除前数据库备份：`data/db-backups/collector-before-ai-tag-clear-20260907-094934.db`。
- 删除标签后的六轮评估已延期且当前未运行，待恢复识别并完成全库分类后再评估。
- 相似图全库扫描不再只看 dHash 首段：严格阈值使用全部 8 个分段召回，80% 阈值使用全量比较，并以 pHash+dHash 双阈值确认；清理优先保留收藏、高分辨率及较大文件，删除缩略图并保存 SHA256/pHash/dHash 永久墓碑，防止再次入库。
- 相似图阈值按用户要求改为至少 80%：64 位 pHash、dHash 均采用距离 ≤12（位一致率至少 81.25%），两项同时命中才自动清理；新图入库使用相同双重确认。
- 生产全库实扫 6460 张、比较 20,862,570 个候选，确认 88 个相似关系并清理 77 张，当前有效图片 6383 张；原图/缩略图残留 0、有效图缺失 0、哈希墓碑 77/77、数据库 quick_check=ok。清理前备份：`data/db-backups/collector-before-similar-clean-20260907-100323.db`。
- 详细记录：`docs/ai-validation-round3-optimization-20260907.md`。

## 2026-09-07 全项目逻辑审计

- 修复跨图片哈希误匹配、已清理图片被维护重新排队、清理失败死循环和垃圾图删除误报成功。
- 主动删除在数据库事务中保存防重复哈希；同名后台任务去重；缩略图原子发布，生成移至线程；全库哈希预转换减少重复计算。
- 全部模块职责、回归范围和下一阶段限制见 docs/CODE_LOGIC_AUDIT.md。AI 保持暂停，80% 阈值保持不变。


## 2026-09-07 优先级优化上线验收

- OCR 状态传播与人工决策并发保存修复；相似图改成人工预览确认，增加 7 天回收站与跨挂载点恢复。
- 标签来源分离，重任务队列覆盖实时 CLIP；审核页局部刷新、固定图片框、桌面与手机布局。
- 106 项容器测试通过；1440/390 浏览器无横向溢出、无脚本错误，审核操作无整页导航。
- 首次上线时服务器缺失暂停标记，触发一轮 AI 自动分类。已暂停并改为默认暂停、明确启用后才允许续跑；产生结果保留。最终重启确认未自动识别。
- 清理 5 套旧部署备份及其镜像标签、2 份超额配置备份、1 个遗留发布目录；文件合计 4,041,208 字节，不含 Docker 层空间。
- 保留 2 套部署回滚、7 份数据库备份、10 份配置备份和 3 份审核备份。
- 最终服务健康、数据库 quick_check=ok、pHash/dHash 距离均 19、暂停标记存在、启用标记不存在。
- 详细行为与边界见 docs/PRIORITY_OPTIMIZATION.md。磁盘自动清理仍按原规则直接释放空间，历史已物理删除的图片不能恢复。

## 2026-09-07 晚：清理 + 文档口径修正 + P0-2 VLM 费用显示

- 本地清理过期文件 60 项：全部 `_*.py` 探查/测试脚本、调试截图（_a1/_a2/_s1-3）、`_norm/ _rule1/ _tmp/ .oc_backup_20260903/`、9/3 过期 app 备份（backup/app.bak_*）、一次性运行脚本（dry_run2/scan_status/start_scan/wait_scan*/ui_fix_nav）与历史 UI 截图。保留 deploy*/rebuild*.py/verify_syntax.py、tests/、_verify 验证基线、clip_model 模型素材与 backup/ 下 9/5 审计备份。
- 服务器根目录已再次清理；正式测试套件只保留在本地，发布时临时挂载到候选容器，生产目录不保存测试源码。
- 文档口径修正（PROJECT_PROGRESS「关键信息备忘」）：以 2026-09-07 晚 DB 实测为准——active **5318**、deleted_hashes/duplicate_similar **1142**、全部 ai_scanned=1、**3060** 张带标签（古装 895/jk 729/cosplay 448/美乳 222/黑丝 186/美臀 149/白丝 76/涩涩 34）、AI 暂停中；早期"6383（10:00 相似清理后）"为当时快照，15:35 后人工审核又清理约 1065 张计入墓碑，最新以 DB 为准。文档已同步服务器（SHA e18a3723…）。
- P0-2 完成：VLM 费用估算显示。ai_classify.py `_update_vlm_usage` 用量记录新增 `cost`（calls × price_per_call）与 `remaining`（每日剩余额度）字段，原子写入保留；admin.py 配置表单新增"单次单价（元）"输入框（保存到 vlm.price_per_call，范围 0-100 元），AI 分类页调用行显示"今日调用 X / 上限 · 估算费用 ¥Y · 剩余 Z"；已部署，容器 healthy，页面 200 且新字段全部出现。
- P1-1 完成：后台任务统一取消。main.py 新增 `CANCEL_HOOKS`/`request_cancel(label)`（优先任务自带优雅取消钩子：AI 分类走 `_AI_CLASSIFY_CANCEL`、垃圾扫描走 `SCAN_STATE`，其余直接取消 asyncio task）；`start_background` 支持 `cancel_hook` 参数；AdminServer 注入 `request_cancel_callback`；admin_web 新增 POST /admin/tasks/cancel（CSRF 保护）；管理页任务列表对 running/queued/cancelling 任务显示"取消"按钮（确认弹窗），状态新增"排队中/取消中/已中断"映射；CSS v=17。实测：启动"AI 验证集评估"→ 按钮出现 → 取消 303 → 状态"已取消"。关键坑：`_request_cancel` 最初走 `_run_async`（仅接受 async 回调）导致 POST 400，已改为同步直接调用。
- P1-2 完成：可观测性增强。ai_metrics.summary 新增 `p50_ms`（各次运行 avg_ms 中位数）与 `hourly`（近 24 小时逐小时扫描/VLM 量）；redis_conn 新增降级统计（`_mark_degraded` + `status()`：ok/degraded_count/last_degraded）；AI 分类页展示"P50/P95"与 Redis 状态徽标（正常/降级 N 次）+ 24 小时扫描量柱条图；CSS v=17。实测：P50 616ms、Redis 正常、hour-bars 渲染。
- P1-3 完成：发布流程自动化。新增 `release.sh`（服务器）+ `release.py`（本地驱动）固定八步链：compose 校验 → 代码语法+config 校验（旧镜像容器内 ast.parse+yaml）→ 单元测试（unittest 挂载新代码）→ 镜像构建（不影响运行容器）→ 备份镜像 `prev-<TS>` → 切换 → 健康检查（/healthz 最长 60s）→ 四页冒烟（/ /admin/login /gallery /healthz）；任一失败即终止，切换后不健康**自动回滚 prev 镜像**；`release.py --rollback [tag]` 一键回滚（自动取最新 prev-*）。首次发布实测：同步 48 文件 → 八步全过 → EXIT 0；回滚实测：prev tag 切换 → 健康 200 → EXIT 0。
- 遗留提示：早期记录 6383/6451/6460 均为历史快照；docs/ 内 round*/audit 文档保留原值，以 PROJECT_PROGRESS 关键信息备忘与 DB 为准。

## 2026-09-07 晚 · 人工验证集/评估关联 + 分类任务框重构（用户两问）

**问题①原理（已诊断）**：人工验证集（ai-validation.json，1320 条全复核、pending=0）→ 逐标签评估（EVALUATION 区块）→ 阈值建议，链路本身未断。用户看到"评估中 21/1320"后长时间无结果，是因为旧 `_evaluate` 对 1320 条样本**逐张整图解码跑 CLIP**（约 617ms~8s/张，全量约 30 分钟），期间指标区为空，观感上"关联不上"。

**问题②原理（已诊断）**：分类任务框将两个独立数据源同框：①`AI_CLASSIFY_RESULT`（最近一次分类任务单次状态，初始 detail="尚未运行"）②`ai_metrics.summary()` 24h 聚合（3 次任务·9996 张·平均 617ms）。"尚未运行"与"24小时 9996 张"并存造成矛盾观感。

**已实施优化（本轮部署，发布链 EXIT 0）**：
- `ai_classify.py`：新增 `_preprocess_image()`（PIL `Image.draft('RGB',(512,512))` 低分辨率解码，4K JPEG 免全解码）+ `clip_analyze_batch()`（8 张/批单次 forward）；`clip_analyze` 单张复用 `_preprocess_image`。
- `ai_validation.py`：`_evaluate` 改为**复用已有分数**（模型未变时跳过重算，EVAL_STATE.reused/computed 计数）+ 缺分数样本批量推理 + `EVAL_STATE.cancelled/force_rescore` 字段；取消时不再写 metrics。
- `main.py`：AI 验证集评估任务注册增加 `cancel_hook`（置 cancelled，to_thread 线程可优雅中断，不再"取消后仍跑完写库"）。
- `admin_web.py`：评估路由支持 `force=1`（强制全量重算）。
- `admin.py`：分类任务框空态文案重构——无任务时显示"暂无运行中任务/时间:-/本次任务暂无统计（下方为近 24 小时汇总）"，排除 AI_CLASSIFY_RESULT 占位值 detail="尚未运行"、time="-"; 24h 柱条 0 值加 dim 样式；EVALUATION 区块加关联说明文案 + 复选框"强制重新识别全部样本分数" + 评估完成显示复用/重算统计。
- `admin.css`：`.hour-cell.dim` 样式，v=17→18（2 处引用）。
- **实测**：触发评估 POST 后 8 秒完成（复用 1117 条 + 跳过 203 条文件已删样本），metrics 保持 11 条；页面 TASK 区块与 EVALUATION 区块浏览器实测 UI 正确（"暂无运行中任务"、应用 5 个可靠建议、指标表 11 行）。

## 2026-09-07 深夜 · 人工验证集"从第一轮重新开始"

**功能**：`ai_validation.reset()`（备份旧数据为 `ai-validation.archive-<TS>.json` 保留 3 份自动轮换 → 清空 items/metrics/round_history → 调 `generate_candidates` 重新生成第一轮候选）；`main.py` 新增 action `ai_validation_reset`（评估/候选生成运行中拒绝）；`admin_web.py` 新增 POST `/admin/ai-classify/validation/reset`；`admin.py` 验证区工具栏新增红色"重置验证集重新开始"按钮（confirm 提示将删除全部复核记录，生成中禁用）；admin.css 新增 `.btn.danger` 样式，v=18→19。

**实测**：发布链 EXIT 0；备份旧 1320 条复核数据到本地 `backup/ai-validation-before-reset-20260907.json` + 服务器 archive（387KB）后触发重置 → 新验证集 660 条（11 标签 × 30 正 + 30 负 = 每标签 60）、全部 round 1、pending=660、metrics 清空、round_history=[1]；页面实测：复核进度 0%、候选 660、按钮正常显示、pending>0 时"生成第 8 轮"按钮变"先完成当前 660 张"。

## 2026-09-08 · P1 合并 SQLite + AI 页拆 Tab + P2 缩略图自愈/正则关键词（发布链 20260908-005017）

**1) 合并 similar-review.db → collector.db（消除双库割裂）**：db.py SCHEMA 追加 `candidates`（drop_id/keep_id/phash_distance/dhash_distance/state + idx_candidates_state）与 `trash`（image_id/file_path/previous_status/state/created + idx_trash_state）两表；`similar_review.connect()` 改为直连主库 collector.db（独立备份调用已从 main.py 移除，主库 backup_to 已覆盖全部）；服务器执行一次性迁移脚本 migrate_sr.py（源库无数据，0 行搬迁；源库改名 `similar-review.db.merged-backup` 保留，绝不删用户数据）；发布后宿主 python3 核验 candidates/trash 表存在且计数为 0。

**2) AI 分类页拆 4 子 Tab（概览/标签配置/VLM 配置/验证评估）+ 主题 JS 外置**：admin.py render_ai_classify_page 插入 `.ai-tabs` 四按钮与 `.ai-pane[data-pane=overview|labels|vlm|validation]` 分区（overview 默认激活；URL hash 记忆子 Tab，`#ai-validation` 兼容锚点）；内联主题 IIFE 外置为 `app/static/admin-theme.js`（主题切换 + 子 Tab 切换，DOM 判空无副作用）；admin.css 追加 `.ai-tabs/.ai-tab-btn/.ai-pane` 样式并 bump `?v=20`；webapi.py 新增 `/admin-theme.js` 路由（镜像内 static 服务，同 admin.js 模式）。

**3) 缩略图自愈 + 关键词规则支持正则**：thumbs.py `ensure_thumbnail(force=)` 与 `scan_for_thumbnails(repair=True)` （校验已有缩略图非空且 Pillow 可打开，损坏强制重建）；main.py `generate_thumbnails(repair=False)` 透传 + 新 action `repair_thumbs` （“缩略图修复”后台任务）；admin.py 主控台新增“修复缩略图”按钮 + 白名单；ai_classify.py `_kw_match` 支持关键词以 `~` 开头按正则匹配（re.search，非法正则静默跳过，不中断分类）。

**4) 发布链修正（重要）**：release.py collect() 此前把 app/static/* 只同步到 data/static，而 webapi 默认读镜像内 static（webapi.py:128 注释），导致新 CSS/JS 不生效、admin-theme.js 404 —— 已改为同时同步 `app/static`（镜像构建源）与 `data/static`（外部副本），此后每次发布构建镜像自动携带最新静态文件。

**验证**：发布链 EXIT 0（AST OK 25 files、unittest 106、构建、healthz 200、四页冒烟 200）；服务器 curl 核验 `/admin.css?v=20` 48074B 含 ai-tabs、`/admin-theme.js?v=1` 200（2237B）；浏览器实测（bu）：AI 页 4 Tab 渲染、默认 overview、点击标签配置/VLM/验证评估均正确切换（hash 同步）、主题切换 data-theme=light 正常、主控台 repair_thumbs 按钮在位；本地单测：正则命中/坏正则不抛、缩略图损坏修复、force 重建、similar_review 直写 collector.db 全部通过。

**清理**：迁移完成并经过后续数据库备份验证后，旧 `similar-review.db.merged-backup` 已于 2026-09-13 清理。

## 2026-09-08 11:45 — 数据修复 + 增量 AI 分类重启（恢复误标/清无效标签/OOM 修复）

**背景**：全库扫描显示图库数量缩水（active 5321）且"已分类无标签" 2261 张、1142 张被旧版相似检测自动误标。

**1) 数据修复（服务器 db，uid 1000 执行）**
- `UPDATE images SET status='active' WHERE status='duplicate_similar'`：恢复 **1142** 张旧版相似检测自动误标图（similar_dupes 表记录保留，可追溯）→ active=**6463**。
- 清理旧版遗留无效标签：扫描 active 图 tags，凡命中当前 AI labels（11 个）但 `image_tag_sources` 无记录（旧版在 CLIP 修复前标记的无效标签）→ 移除，共清理 **1794** 张。
- 被清理的图 `ai_scanned=0` 重置 → 待增量分类 = **2939**（1794 + 恢复的 1142 中未扫部分 + 原有 3）。

**2) 古装识别词重写（config.yaml）**
- 旧：`女性穿着中国古代服饰或汉服，具有传统古风造型` → 新：`汉服，中国古代传统服饰，古风女性，襦裙长袍，发簪头饰`（评估古装 P=0/R=0，识别词为根因；改后需重建标签向量 + 重评估验证）。

**3) ONNX OOM 修复（ai_classify.py `_create_onnx_session`）**
- 症状：重建标签向量触发容器重启（mem_limit 1g），任务 interrupted。
- 根因：onnxruntime 默认 CPU arena 预分配大内存，text encoder（408MB）+ 应用在 1GiB 限制下 OOM。
- 修复：`enable_cpu_mem_arena=False` + `enable_mem_pattern=False` + `session.intra_op.allow_spinning=0`（按需分配内存）。部署后 docker stats：分类时 524MB/1GiB，不再 OOM；重建标签向量 **ok**（11 个标签）。

**4) 当前状态**：垃圾图扫描已停止（11:17 起全量扫描，cancelled，进度可续）；`AI 自动分类` running（11:43:01 起，2939 张增量，使用新向量）；完成后待执行：验证集重评估（force=1，新向量重算 301 条）→ 应用阈值建议。

**待办**：分类完成 → evaluate(force) → apply-thresholds → 核实画廊标签/数量 → 更新本文档。

## 2026-09-08 12:10 — 全链路完成 + 全量重分类 + 全新验证集

**1) 分类/评估/阈值链路完成（11:43-12:05）**
- 增量分类完成（12:01 ok）：2939 张（含恢复图）处理完毕，AI 标签 1413 → **2986** 张。
- 重评估（force，新向量）：黑丝 P=90.3%/R=93.3%、白丝 83.9%、旗袍 83.3%、jk P=100%/R=12.5%（建议 0.395 降阈提召回）、古装 P=0/R=0 → 建议 0.3625（0.45 全漏，0.3625 处 P/R 达标）。
- **应用可靠阈值建议**（12:05）：jk 0.44→**0.395**、古装 0.45→**0.3625**；其余保持。

**2) 1142 张"消失"真相（重要，已查明）**
- 9-07 旧版相似自动去重：**已删除 1142 张重复副本的文件** + 写入 deleted_hashes（防重下）+ 行标记 duplicate_similar。
- 今日 11:32 我恢复行（active）→ 11:42 容器启动 repair_missing 检测到**文件缺失**（processed 今日 1122 条 'library file missing'）→ 清行。
- **最终 5321 active = 去重后正确数量**；deleted_hashes 1142 条保证"重复不再下载"（今日 20 条重复下载被拒）。
- 教训：**恢复 duplicate_similar 行前必须先确认文件存在**（本地 similar_review.restore 无文件校验，待改进）。

**3) main.py 服务器同步（12:06）**
- 上传本地 main.py（on_new_message 加固：event.chat_id 优先免网络 get_chat；md5 62adbef4→3ab2911f 与本地一致）→ 重建容器（服务器备份 main.py.bak0908）。

**4) 全量重分类（用户指令"全部的分类识别数据全部删除重新识别"，12:06:58 起 running）**
- `reset_ai_classify`：清 source='ai' 标签（保留 rule/manual）+ ai_scanned=0 → 全量分类（5321 张，**新阈值** jk 0.395/古装 0.3625）。

**5) 全新人工验证（用户指令，分类完成后执行）**
- `ai_validation_reset`：清空 ai-validation.json（旧 660 条 items/评估状态）→ 后台重新生成全新第一轮分层候选 → 用户标注 → 评估。

**6) ONNX OOM 修复（复用记录）**：`_create_onnx_session` 加 `enable_cpu_mem_arena=False` + `enable_mem_pattern=False`（1GiB 容器内分类内存 534MB 稳定）。

## 2026-09-08 15:40 — 「从我的频道选择」功能（完成并验证）

**需求**：分类配置"频道来源"可从已登录账号的频道/群列表直接选择或多选（参考 TGfetch/TG Harvest 思路）。

**实现**：
- 后端 `GET /admin/api/account-channels`（admin_web.py）：`client.iter_dialogs(500)` 拉取账号全部对话（标题/用户名/ID/类型 channel|supergroup|group|bot|user/成员数）；**TTL 300s 缓存** + `?refresh=1` 强制刷新；失败降级 DB `channel_health`（图库已有频道）。
- **关键坑**：Telethon 客户端绑定主事件循环，FastAPI 路由直接 await 报 `The asyncio event loop must not change after connection` → 改为 `asyncio.run_coroutine_threadsafe(collect(), server.loop)` + `fut.result(30)`，路由改同步 def。
- 前端（admin.js/admin.css）：分类配置行"频道来源"旁加"从我的频道选择"按钮 → 弹窗（搜索框 + 多选 checkbox + 类型徽章 + 成员数 + 刷新/取消/确定）→ 确定后**合并写回** textarea（保留原有无匹配行）。addRow 动态行同支持。版本 bump css v=23 / js v=12。
- **关键坑**：admin.css/admin.js 由 webapi 从**镜像内 app/static/** 服务（非 data/static）——需上传到 app/static + 重建。

**验证**（浏览器实测）：API 返回 266 个真实频道/群（@QukanMovie/频道/30079 成员等）；弹窗渲染正常；勾选 @QukanMovie → 确定 → textarea 填入并与原有 @gbyyhgf/@hanfufenxiang 合并保留；弹窗关闭。部署脚本 deploy_picker*.py 保留。

## 2026-09-08 16:20 — 低样本标签评估优化 + 统计口径统一（完成并验证）

**低样本标签评估优化**（针对 P=0/R=0 但样本不足的标签）：
- ai_validation.py：`generate_stratified_candidates` 加 `explicit` 参数——指定标签时只对目标标签生成，每标签配额提升至 30（自动分层取高分/阈值附近/难例），解决"每类正样本凑不够 10 条、永远样本不足"的死循环。
- main.py：`handle_admin_action(action, label="")` + ai_validation_generate 支持按标签生成（`explicit=True, per_label=30`）。
- admin.py：`_action(action, label="")` 透传；评估表 `_metric_row_short`——**collect（样本不足）标签的精确率/召回率/F1/F0.5 显示 "—"**（不再误导为 0%），阈值列显示"样本不足，不应用"，**行内新增"补充正负样本"按钮**（POST generate + label）。
- admin_web.py：generate 路由透传 label；admin.css 加 `.btn.small`。
- **关键修复**：main.py 存在 3651 处 `\r\r\n` 行尾污染（历史写回脚本 CRLF 双叠），已全部规范化；BOM 一并恢复（之前被剥除）。

**统计口径统一**（db.py analytics）：
- 分类占比、每日趋势、频道热度三个查询统一加 `WHERE status='active'`（此前仅标签统计有过滤）——与图库/画廊口径一致，未来出现 trash/duplicate 行时统计不虚高。
- 实测：库 5403 张全 active；统计页"共 5403 张 · 分类 8 个 · 频道 18 个"；分类占比/AI 标签占比/频道排行正常，无图分类（二次元 0 张）正确不显示。

## 2026-09-08 17:00 — 修复「新增分类保存成功但列表不显示」

**根因（admin.js renumber 正则 bug）**：
- `addRow()` 动态插入的新行所有输入 name 硬编码为 `name_0/category_0/...`，依赖 `renumber()` 重编号。
- `renumber()` 内 `el.name.replace(/_\\d+$/, '_' + i)`——**JS 正则字面量里 `\\d` 匹配的是字面反斜杠+d，永远不命中**（应为 `/\d+$/`）→ 新行保持 `name_0` 与首行重复 → 表单提交时浏览器对重复 name 取第一个 → **新分类数据丢失，保存"成功"但列表不显示**。
- 修复：`/_\\d+$/` → `/_\d+$/`。浏览器实测：新增分类 → 保存 → 显示在列表末尾（#08），删除后恢复。

**顺带验证与优化**：
- AI 分类页"新增标签"实际无此 bug（保存写 config 成功、DOM 列表含新标签；`get_page_text` 只抓可见 pane 造成"不显示"假象）。
- 体验优化：AI 分类保存/删除标签后重定向改为 `?saved=1#labels` / `?deleted=1#labels`——直接停在标签配置 tab，避免跳回概览看不到结果。

## 2026-09-08 18:50 — 日志全面分析（隐藏 bug）+ 修复

**分析**：拉取容器日志 3200 行（7 ERROR / 13 WARNING / 5 Traceback），分类如下：

### 真 bug（已修复并部署）
1. **botproxy 错误日志丢失原因**：`log.error("Bot API 代理请求失败: %s", exc)` 在 `aiohttp.ClientError` 无 str 时日志为空串，排查无头绪 → 改为 `%s: %r` 打异常类名+repr。
2. **缩略图生成扫全磁盘（不查 DB）**：`scan_for_thumbnails` 对孤儿文件/已删文件也生成缩略图（浪费 + 对已删文件反复报 Errno2）→ 加 `known` 参数，main.py 传入 `DB.all_file_paths()` 过滤，只处理 DB 已知文件。

### 数据问题（需用户决策）
3. **孤儿文件 1291 个（148MB）**：实证为 `rutun` 分类磁盘 1290 个文件 **DB 0 条记录**（历史遗留旧分类，画廊不显示、纯占空间）+ 1 个同图双份（`古风_2801` 短 hash 版与 DB 长 hash 版 sha256 完全相同，可安全删）。**建议**：提供"清理孤儿"入口（用户拍板删或重新入库）。

### 环境噪音（无害，观察）
4. `openvino_telemetry` 写 /root 失败（非 root 运行，纯遥测禁用，无害）。
5. telethon `Server closed the connection`（socks5 代理波动，自动重连 3 次/2h）。
6. `In-memory entity cache limit reached`（Telethon 正常 flush）。

### 正确行为但提示体验差
7. 分类保存 4 次失败：`第 8 行与第 6 行使用了相同频道来源`——校验正确，但整页替换为错误页，用户易困惑 → 建议后续改为页面内顶部提示。

## 2026-09-08 19:10 — rutun 旧图库批量导入（用户确认）

**背景**：磁盘 `rutun/` 目录 1307 个文件（150.5MB）是旧 naizi 图库（分类改名遗留），DB 仅 17 条记录。用户确认"rutun 就是之前的 naizi"，选择**批量导入 rutun 分类**。

**执行**：容器内脚本（-u 1000:1000 防 root WAL）——sha256 + PIL 尺寸 + `INSERT OR IGNORE` 分批提交：
- 导入 **1273 条**（0 失败）；34 个已在 DB（17 乳臀 file_path + 17 sha 命中）跳过；**47 个同内容文件（不同文件名同 sha）被 UNIQUE 自动去重跳过**
- 字段：category=rutun、channel_key=`legacy-naizi`、channel_title=`旧naizi图库`、message_id 从文件名解析、message_date=NULL、phash/dhash=NULL（后续相似检测可补）
- 结果：rutun 分类 DB 1243 张；画廊 API 实测可见（`/api/gallery?category=rutun` 返回图片，channel 显示"旧naizi图库"）

**后续自动处理（机制确认）**：
- 垃圾扫描：入库钩子 `maybe_auto_scan_junk()` 在下次新图入库时自动扫描全部 `junk_scanned=0`（含新导入）✅
- AI 分类：当前 config `ai_classify.enabled: false`（用户此前暂停）——新记录 `ai_scanned=0` 排队，**启用后点"AI 自动分类"或重启容器自动续跑拾取**（断点续传，跑过的跳过）

## 2026-09-08 19:40 — 全面 bug 复查（两处修复 + 验证）

**修复 1：画廊分类计数口径不一致**（磁盘 vs DB）
- 现象：画廊分类 tab / 背景分类下拉用 `/api/stats`（**磁盘文件数**，rutun 显示 1307），实际浏览 `/api/gallery`（**DB active**，1243）——差 64（重复文件）
- 修复：gallery_html.py `loadCategories` 改用 `/api/stats/analytics`（DB active 口径），字段 `size`→`size_bytes`
- 验证：analytics 返回 rutun 1243 ✅；部署后容器 healthy

**修复 2：分类保存失败整页错误 → 页内红条**
- 现象：`parse_channel_form` 校验失败（如重复频道来源/非法目录名）→ `_render_error` 整页替换，用户困惑
- 修复：admin_web.py `admin_save` catch → 303 重定向 `/admin/categories?error=...`；GET 页读取 error 传 `render_categories_page(error=...)`（已有红条 UI）
- 验证：curl 实测 `status=303 loc=?error=第 1 行目录名无效...`；GET ?error= 渲染 `notice error` ✅

**复查确认无 bug**：on_new_message（chat_id 本地解析加固）、thumbs.py known 过滤（total-=1 正确）、admin.js renumber（`/_\d+$/` 修复正确）、gallery_query（日期 COALESCE 兼容 NULL、tag 精确匹配）、parse_channel_form（校验完善）、缩略图懒生成、AI 分类/垃圾扫描任务状态机。

**状态说明**：
- Redis：代码接入但**无实际业务使用**（仅管理页状态徽标 redis_ok；下载限额 limiter.py 未挂载——用户不需要下载功能）
- 导入数据：64 个磁盘文件 DB 无记录 = **内容重复**（sha256 已在库），非缺失；message_date NULL（日期筛选 COALESCE 兼容）、phash/dhash NULL（相似图检测不覆盖，可补 dHash）
- 待改进（未做）：其他 8 处 POST（标签规则/AI 配置/API 管理等）失败仍整页错误——可后续统一改页内提示


## 2026-09-08 22:00 统一改进 + 日志扫描（两真 bug 修复）

**改进（已部署验证）**：
- admin_web.py 13 处 POST 失败从整页错误改为回源页红条提示（admin_action/task_cancel/restore/api-key/tag-rules add+save+delete/ai test/evaluate/apply-thresholds/save/label-delete/apply_tag_rules），统一 `?error=<quote(具体错误)>` 模式；GET 页（/admin、/admin/api、/admin/tag-rules、/admin/ai-classify）读 error 参数渲染红条。
- 验证：API 秘钥保存非法 → 303 `?error=API 秘钥仅支持字母/数字...` + 页面红条 ✅

**日志扫描（docker logs）发现 2 个真 bug，均已修复部署**：
1. **channels 被清空（采集停摆）**：config.yaml `channels: []`（20:32 分类保存写入空列表覆盖）→ 启动警告"没有启用的频道"，采集器不监听任何频道。从 config-backups 备份（20:32 写入前）+ DB 反推恢复 9 分类 24 频道（gufeng×2/coser×3/jk×1/sese×3/sifang×3/rutun×6/meinv×1/yujia×3/swmt×1），备份保留在 data/config-backups/config-before-restore-*.yaml。
   - 根因：分类保存表单在无行时提交 count=0 → parse_channel_form 返回 [] → _save_channels([]) 覆盖。
   - 防再发：admin.js 新增 confirmEmptySave（空列表保存前确认）。
   - 验证：重启后日志 24 频道全部解析，0 ERROR/WARNING ✅
2. **database is locked**：similar_review.maintain 写库与采集写库冲突（DELETE journal 独占锁、无 busy_timeout）→ db.py 连接加 timeout=30 + PRAGMA journal_mode=WAL + busy_timeout=30000 + synchronous=NORMAL。
   - 验证：PRAGMA journal_mode=wal、busy_timeout=30000（应用连接）✅；维护任务 86400s 触发时不再锁（下次触发日观察）

**环境噪音（非 bug）**：botproxy 502（socks5 代理波动，独立服务不影响采集/通知——通知走 bot/userbot 双通道）；telethon 每 5 秒重连（代理 192.168.31.96:7891 不稳，建议检查代理服务器）；单图 AI 诊断测试请求预期校验拒绝。

**清理**：本地/服务器临时脚本全清；config 备份保留。


## 2026-09-08 22:30 AI 分类标签消失修复

**现象**：管理台 AI 分类页所有标签消失（用户报告"AI 自动分类也有问题，所有标签全部消失"）。

**排查**：
- DB 标签数据完好（3075 张图有 tags、image_tag_sources 3891 行、10 种标签：黑丝/白丝/jk/古装/旗袍/瑜伽服/cosplay/美乳/美臀/涩涩）
- 根因：config.yaml `ai_classify.labels: []` + `keywords: []`（17:25 一次保存时表单未提交 label_name/keywords 字段，_save_ai_classify 用空列表整体覆盖 config["ai_classify"]）——与 channels 被清空同一类覆盖 bug
- 数据来源：config-backups/config-20260908-171632-857275.yaml（17:16 最后完整配置）

**修复（已部署验证）**：
1. **恢复 config**：labels 11 个（黑丝/白丝/jk/古装/旗袍/瑜伽服/cosplay/美乳/美臀/涩涩/美女，含 name+prompt）+ keywords 24 条（cos→cosplay/jk→jk/汉服·和服→古装 等）；enabled 恢复 false（暂停识别）
2. **防再发**：admin.py `_save_ai_classify` 增加字段缺失保护——`"keywords" not in values` 或 `"label_name" not in values` 时保留旧配置，不覆盖（删除标签请用页面"删除"按钮，会显式提交）
3. 验证：页面渲染 11 个标签行 + keywords textarea；POST 保存（不带 label_name）后 config labels 仍 11 个 ✅

**连带修复**：similar_review.connect 加 timeout=30 + PRAGMA busy_timeout=30000（21:40 启动时维护任务仍报 database is locked，根因是临时连接无 busy_timeout）——部署后重启观察。


## 2026-09-08 22:30 30分钟观测结论（22:00-22:28）

**背景**：AI 标签恢复 + similar_review 自锁修复部署后（容器 22:00 重建），连续观测 28 分钟。

**结果**：
- ERROR=0、database is locked=0（修复前 21:55 一次，修复后 0）
- 采集正常：30 分钟内入库 81 张，垃圾扫描/去重 hash/相似检测全链路无异常
- 数据库维护任务 22:00:43 正常完成并生成备份（修复前维护一直失败）
- WARNING 5 条全无害：孤儿文件 65 个（18 重复副本+47 真缺失，历史命名遗留，用户未拍板处理）、openvino telemetry 写 /root 失败（环境噪音）、代理断连 5 次自动重连（网络波动）

**本次修复清单**：
1. AI 分类标签消失（config labels/keywords 被空覆盖）→ 恢复 11 标签+24 关键词 + _save_ai_classify 防覆盖保护
2. similar_review 自锁（con 事务内 db.conn 跨连接等锁）→ 三处统一 con.execute，维护任务恢复

**遗留**：孤儿文件 65 个待用户决定；db.py:955 备份/恢复裸连接未加 timeout（低优先）；PostgreSQL 迁移未拍板。


## 2026-09-08 23:15 缩略图多线程 + 孤儿清理

**多线程生成（thumbs.py + main.py）**：
- scan_for_thumbnails 增加 workers 参数（默认 1 兼容），main.py generate_thumbnails 传 THUMB_WORKERS（默认 4，可环境变量覆盖）
- 全局生成锁改为按目标路径细粒度锁（不同路径并行、同路径串行）
- 实测（容器内 8 张 force）：串行 109ms/张 → 并行 4 线程 28ms/张，**加速比 3.90x**；全库 7215 张约 18 分钟 → **约 3.5 分钟**

**孤儿缩略图清理**：
- 遍历 thumbs，用 original_from_thumb 反推原图路径，原图不存在则删除
- 结果：**删除 1415 个孤儿，保留 6821 个，0 错误**（删除前 8235 个，含历史遗留与已删图片残留）
- 安全兜底：懒生成机制下误删会自动重建

**验证**：
- 维护任务正常（23:09 数据库维护完成）
- 懒生成路由正常：删除缩略图后请求 /thumbs/... 现场生成返回 200 image/webp
- 容器 healthy


## 2026-09-08 23:25 孤儿文件清理

**清单**（图库目录中 DB 无路径记录的文件共 65 个）：
- 重复副本 18 个（2.3MB）：gufeng/古风_2801 短hash旧命名 1 个 + rutun/奶子_2xx 17 个——sha256 与库中已有图相同 → **直接删除**（内容不丢）
- 无记录唯一副本 47 个（5.5MB）：全部 rutun/奶子_13xx-14xx 旧命名（含 12 位/20 位 hash 两种）——sha256 库中无 → **移到 /data/orphan-backup-20260908-232257/**（可恢复，未彻底删）

**结果**：孤儿文件 0（验证通过）；图库目录已干净，下次维护任务告警将显示 0。

**说明**：47 个唯一副本是 naizi→rutun 改名/导入时的历史残留（导入 1273 张时这批未覆盖），备份保留以防误删唯一内容；确认无用后可删备份目录。


## 2026-09-08 23:40 图库数据一致性核验（用户删除图片后）

**结果：DB 与磁盘 1:1 对齐，数据正确。**

- DB：active 7119 + trashed 156 = 7275 记录
- 磁盘：7119 个文件（按分类与 DB active 完全一致）
- DB active 但文件缺失：0；磁盘孤儿：0；trashed 残留图库目录：0
- 分类：coser 1769 / rutun 1241 / gufeng 1127 / meinv 791 / jk 783 / swmt 725 / sese 437 / sifang 246（合计 7119）
- 删除留痕：deleted_hashes 1142 行（防重复下载）、junk_review 638 行（垃圾审查）
- API 验证：画廊页 200、随机图 API 200、分类 API 200
- 已知噪音：botproxy 代理波动 ERROR（sillygirl 访问，非本项目）

**小发现**：磁盘有 yujia 空目录（0 文件，分类配置遗留），无害可忽略。


## 2026-09-09 11:10 批量完善（日志/通知/告警/资源/收尾）

**完成项**：
1. **通知失败重试**：notify.py BotNotifier 发送失败自动重试 1 次（延时 2s），应对 botproxy/socks 瞬时抖动；业务失败（!ok）也重试一次。
2. **采集停滞告警**：新增 stall_monitor_task（main.py）+ db.py count_since(cutoff_utc)；连续 2 小时无新入库 → bot 通知告警（含图库总量/可能原因），冷却 6 小时防刷屏，恢复后自动重置冷却；config notify 段新增 stall_alert/stall_hours/stall_cooldown_seconds（服务器 config 已原地 patch，保留 BOM 与其余配置）。
3. **容器 CPU**：docker-compose cpus 2→3（N100 4 核留 1 核给系统/sillygirl）；mem_limit 1g 保持用户设定；容器重建 healthy。
4. **孤儿备份收尾**：/data/orphan-backup-20260908-232257/（47 个唯一副本）已删除。

**确认已存在无需改动**：日志轮转（compose logging max-size 10m×3 已有）、画廊 PWA（manifest link + /icon.svg + serviceWorker.register('/sw.js') 已在 gallery_html.py head 完整存在）、yujia 空目录（用户说不处理）。

**验证**：容器 healthy；cpus=3 / mem=1G；日志显示"采集停滞监控启动：连续 2 小时无入库告警，检查间隔 3600s"；孤儿备份目录不存在；画廊页 HTTP 200；无 ERROR/WARNING。


## 2026-09-10 识别更精准：方案2 NudeNet + 方案4 校准曲线 + GPU 定论

**GPU 探查结论（已定论）**：飞牛更新后宿主 Debian 12 / N100（4 核 24EU 核显），驱动栈完整；容器 openvino 可用 ['CPU','GPU']，但 GPU 编译报 CL_OUT_OF_HOST_MEMORY（宿主仅 7.5Gi 内存、已用 4.0Gi），1g→2g 重测依旧。**N100 内存不足，维持 device=cpu 是硬件限制下的正确选择**（飞牛 AI 的 GPU 路径同样依赖充足内存，本机不具备）。

**方案2 NudeNet 部位检测（完成并部署验证）**：
- app/nude_detect.py 新增：懒加载 320n.onnx（GitHub API 资产端点下载，11.6MB，v3.4 权重，18 类部位 sigmoid），单张 31-62ms。
- ai_classify.py 融合：_nude_boost/_apply_nude_boost 在 clip_analyze 单张/批量两处决策前把部位分 max 进对应标签（涩涩/美乳/美臀映射，conf_threshold 0.6，忽略 MALE_*/face/limbs 防误报）。
- 实测：sese 图正确命中 美臀/涩涩/涩涩；jk 图 美乳；白丝未达阈不增补。代价约 +40ms/张。
- config.yaml 新增 ai_classify.nudenet 段（已同步服务器）。

**方案4 校准曲线（完成并部署验证）**：
- ai_validation.py：CURVE_STEPS 0.30→0.60 步长 0.02（16 点），_curve_points/_compute_metrics/_enrich_metric 均带 curve。
- admin.py：_render_calib_curve 内联 SVG（620x132，蓝=精确率/橙=召回率/紫=当前与建议阈值虚线/网格刻度），_metric_row_short 每行下追加 metric-curve-row；admin.css v=24。
- **部署后暴露 500**：_render_calib_curve 刻度循环 x = px(t) 覆盖了函数参数 x（dict→float），x.get('threshold') 崩 → 已修复为 xv，重建后浏览器实测 11 条曲线正常渲染（黑丝/白丝等标签曲线+当前建议阈值标注可见）。
- 验证集已恢复：198 候选 / 0 复核 / 0% 进度（注入假数据已清除，克隆 40 条已删，metrics 清空）。

**收尾**：本地与服务器 _ 开头临时脚本全部清理（保留 deploy*/rebuild.py/verify_syntax.py 与正式源码）。

## 2026-09-10 精准识别才自动打标（新功能）

**需求**：只有精准识别的图才自动添加标签；临界/歧义/未识别的图不自动打标，由用户手动添加（画廊已有手动标签接口）。

**实现**（app/ai_classify.py 单张+批量两处决策后统一过滤）：
- 配置 ai_classify.model：
  - auto_tag_high_confidence_only: true（总开关）
  - high_conf_margin: 0.06（命中分数需超过标签阈值至少 0.06 才算精准）
- 逻辑：命中标签中分数-阈值差 >= margin 才保留；uncertain（near_threshold 临界 / close_pair 歧义）一律不自动打标。
- 已验证：150 张抽样仅 2 张自动打标（jk 0.483 / 瑜伽服 0.49，均差 >= 0.06）；临界图全部留空待手动。
- 生效方式：config 挂载卷 TTL 10s 热加载 + ai_classify.py 重建容器（已重建）。

## 2026-09-10 画廊手动标注入口 + 写库连接修复

**需求**：未标注/低置信度图片由用户手动添加标签（此前只有接口无界面）。

**实现**：
- gallery_html.py 卡片新增 ✎ 编辑标签按钮（右上角、hover 显示，与收藏按钮并排）→ 点击弹出标注弹层（输入逗号分隔标签）→ 保存调 POST /api/gallery/tags → 成功后卡片标签区即时刷新 + 顶部 AI 标签栏同步出现新标签。
- 已实测：UI 保存 id=15623 '测试标签B,黑丝' → DB 写入 manual 来源 ✓；API key 直调 id=15624 ✓；测试后已清空恢复。

**修复的隐藏 bug（db 写连接）**：webapi.py 此前用 Database.__new__(Database) + 只设 conn 拼凑实例，set_tags 引用 self._lock 报 AttributeError 500（delete 接口曾单独补过 _lock，tags/favorite 漏了）。统一修复：db.py 新增 Database.from_conn(conn) 类方法（自动补 _lock），webapi.py 7 处 __new__ 拼凑全部替换。编码：db.py noBOM+LF、webapi.py BOM+CRLF，已重建容器验证。

**识别现状（2026-09-10 核实）**：全库 12793 张；带标签 1649 张（旧逻辑 09-10 01:59 全库 11701 轮产出，不含 4 组互斥/NudeNet/精准过滤）；互斥+精准过滤新逻辑部署后未全库重跑。新图入库自动识别走新逻辑。

## 2026-09-10 未标注分类 + 批量添加标签

**需求**：画廊增加「未标注」分类（筛选所有无标签图片），并在该分类中批量选中、一次输入标签批量添加。

**实现**：
- 后端：db.py gallery_query 新增 untagged 参数（tags IS NULL OR TRIM(tags)=''）；webapi.py /api/gallery 新增 untagged Query 透传。
- 前端（gallery_html.py）：分类栏「★收藏」旁新增「未标注」chip（untaggedTab，点击切换 untagged 筛选）；选择模式操作栏新增「添加标签」按钮（selTag）→ 弹层显示「批量添加标签（已选 N 张）」→ 输入逗号分隔标签 → 对选中全部 id 逐个 POST /api/gallery/tags（Promise.all）→ 成功后退出选择模式并刷新列表（已标注的图从「未标注」中消失）。
- 单图 ✎ 标注与批量标注共用弹层（_batch 标志分支）。

**验证（实测）**：/api/gallery?untagged=1 total=10262；UI：点「未标注」→ 请求带 untagged=1 → 选择模式选 2 张 → 添加标签「测试批量,黑丝」→ DB 写入 2 条 manual 来源、列表刷新、未标注计数减 2。测试数据已清空。

**途中修复**：首次部署 untagged 参数误加到 api_types 函数（第一个匹配 tag: str = Query("") 处），api_gallery 调用处引用未定义变量 500 → 精确定位 api_gallery 签名段修复。

## 2026-09-10 多标签筛选 + 删除美女 AI 识别（用户确认方案）

**需求（用户原话）**：①"想涩涩，黑丝等可以多标签选择，将逻辑理清楚"；②"直接将美女标签的识别删除由我本人自己添加，不要设置排除逻辑"。

**实现 A：画廊标签多选筛选（OR 语义）**
- db.py gallery_query tag 参数支持逗号分隔多值：每个值一个 (','||tags||',') LIKE ? ESCAPE '\' 精确段匹配，多个标签用 OR 组合（任一命中即入选）。
- gallery_html.py currentTag 单值改为 currentTags 数组：switchTag 点击 toggle 增删、buildTagTabs 用 indexOf 判 active、currentFilters f.tag=currentTags.join(',')、URL 参数初值 split(',')。
- 验证（实测）：API /api/gallery?tag=涩涩,黑丝 total=210 = 涩涩197 + 黑丝13（并集）；UI 点「涩涩」再点「黑丝」→ 请求带 tag=涩涩,黑丝、两个 chip 同时高亮（active chips: ['涩涩202','黑丝13']）。

**实现 B：删除「美女」AI 自动识别（不做排除逻辑）**
- config.yaml：ai_classify.labels 删「美女」（11→10，剩黑丝/白丝/jk/古装/旗袍/瑜伽服/cosplay/美乳/美臀/涩涩）；exclusive_groups 移除含美女的组（4→3：黑丝-白丝/美乳-美臀/古装-旗袍-cosplay）；strict_thresholds 删 美女。
- DB 清理：容器内删 image_tag_sources 中 source='ai' 且 tag='美女' 的 3 条记录 + images.tags 同步移除 → 清理后美女标签 0（含手动来源 0）；chown 修复 WAL 属主。
- 重建标签向量：rebuild_label_embeddings(cfg) → 10 labels / 10 prompts → /data/model/labels_emb.npy（否则 _clip_load 行数不一致直接失败）；chown 修复。
- 手动标注保留：画廊 ✎ 自由输入「美女」仍可添加（manual 来源），标签栏正常显示可筛选。
- 验证（实测）：/api/gallery?tag=美女 total=0；标签栏剩 10 个（古装/cosplay/jk/涩涩/旗袍/白丝/黑丝/美乳/瑜伽服/美臀）；容器日志无 CLIP 错误。

**途中**：solo_tags 排除方案先实现后按用户否决撤销（补丁未写盘，文件保持干净）；db.py/gallery_html.py 部署后重建容器。

## 2026-09-10 清理失效频道源（用户确认"这几个频道已删除"）

**背景**：重启日志报 5 个源解析失败（gbyyhjk/gbyyhse/gbyyhsf/gbyyhnz/gbyyhmn），用户确认这些 TG 频道已删除。
**排查**：config.yaml channels 段（9 分类）中 gbyyh* 系源共 8 个；查 DB 无独立频道表（channel_cursors 无残留）。
**处理**（服务器 config.yaml 直改 + 重建容器）：
- 移除已失效源：JK 删 @gbyyhjk（留 @EnjoyJK）、涩涩删 @gbyyhse（留 @bkyss2333pic）、私房删 @gbyyhsf（留 @sdtajcwx666）、奶子删 @gbyyhnz（留 @FuLiJiHJ/@killerbody）、美女删 @gbyyhmn（留 @meizitu3）、古风删 @gbyyhgf（留 @hanfufenxiang）、COS 删 @gbyyhcos（**sources 变空，分类保留待补充新源**）。
- 保留有效：@gbyyhcy（二次元）、@gbyyhtz（notify 通知目标）。
**验证**：重启后 10 个源全部解析成功、零"无法解析频道"错误；COS 空源分类无异常。
