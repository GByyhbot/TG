# TG 图库采集器架构

核对日期：2026-11-30。本文描述当前实现，操作命令见[运维手册](OPERATIONS.md)，项目入口见 [README](../README.md)。不记录密码、Token 或其他凭据。

## 1. 系统目标

系统从 Telegram 频道持续采集图片，经过限速、校验和去重后写入图库与 SQLite，再通过独立任务完成 AI 标签、OCR、缩略图和图库维护。门户、画廊、管理台及 API 由同一个 FastAPI 服务提供，管理业务对象不再启动第二套 HTTP 服务器。

当前是单进程、单 Telegram 用户账号、SQLite 加文件系统的部署结构，适合现有 NAS 和图库规模。Redis 承担共享下载配额计数，故障时自动降级；降级期间不保证跨服务配额统计一致。

## 2. 总体结构

```mermaid
flowchart LR
    TG[Telegram 频道] --> COLLECT[采集与历史补采]
    COLLECT --> FILTER[限速、校验、SHA256 与感知哈希去重]
    FILTER --> FS[图库文件系统]
    FILTER --> DB[(collector.db)]
    DB --> QUEUE[AI 持久任务队列]
    FS --> QUEUE
    QUEUE --> TAG[关键词 / Chinese-CLIP / 可选 NudeNet]
    TAG --> DB
    DB --> WEB[FastAPI 门户、画廊、管理台、API]
    FS --> WEB
    WEB --> USER[浏览器或只读 API 客户端]
    WEB --> JOBS[OCR、相似图、缩略图、维护任务]
    JOBS --> DB
    JOBS --> FS
    REDIS[(共享 Redis)] -. 配额计数 .-> COLLECT
```

## 3. 运行组件

| 组件 | 入口 | 职责 |
| --- | --- | --- |
| 主进程 | `app.main` | 装配数据库、Web、Telegram 客户端、后台任务和通知 |
| Web 服务 | `app.webapi` | 门户、画廊、API、Telegram 登录、图片访问和静态资源 |
| 管理路由 | `app.admin_web` | `/admin/*` 路由、会话、CSRF、管理动作与错误反馈 |
| 管理渲染 | `app.admin` | 管理页面 HTML、表单解析、配置和任务适配 |
| Bot 代理 | `app.botproxy` | 独立端口上的 Telegram Bot API 代理 |
| SQLite | `app.db` | 图片、处理状态、标签来源、游标、审核、删除哈希和 AI 状态 |
| Redis | `app.redis_conn` | 跨服务共享的下载配额计数，失败时降级到内存 |

容器的 `8090` 端口提供统一 Web 服务，`8091` 提供 Bot 代理。宿主机端口由 `.env` 决定。容器以只读根文件系统运行，持久数据写入 `/data`、图库及可写的 `/app/config` **目录**挂载（H-04：配置只能挂目录，单文件 bind 的父目录属于只读 rootfs，`admin._write_config` 的兄弟临时文件建不出来）；临时文件写入 `/tmp`。

## 4. 模块边界

### 4.1 采集与运行时

- `main.py`：实时监听、历史补采、失败重试、任务调度、连接监控和进程生命周期。
- `auth.py`：首次 Telegram 授权。
- `common.py`：配置、代理和路径等公共读取逻辑。
- `limiter.py`：分钟、小时、每日配额及随机延迟；另含 `SlotLimiter` 并发闸（T-04 从 `main.py` 迁来，为的是测试能真实 import 而不是 AST 抽副本）。
- `download_retry.py`：单条消息的下载重试、退避与半成品清理（T-04 从 `main.py` 迁来）。协作者全部显式注入：`tmp_dir`、`limiter`、`backup_session`、`logger`，模块自身不读配置、不碰全局状态。
- `runtime_utils.py`：运行时通用工具，含后台重任务的资源闸门 `wait_for_background_resources`（T-04 从 `main.py` 迁来，`main.py` 只保留把 `BACKGROUND_JOBS`/`PROCESS_INFLIGHT`/`_persist_background_jobs` 绑进去的同名薄封装）。
- `media_utils.py`：文件扩展名、图片元数据等媒体工具。

### 4.2 数据与图片处理

- `db.py`：主要业务数据库访问层，写操作使用事务和进程内锁；部分查询和 AI 队列 SQL 位于对应业务模块。
- `migrations.py`：旧相似审核数据库到 `collector.db` 的幂等迁移。
- `phash.py`：pHash、dHash 和近似匹配。
- `thumbs.py`：WebP 缩略图生成与路径映射。
- `indexer.py`：基于数据库聚合生成图库统计索引。
- `similar_review.py`：相似候选审核、回收与恢复。
- `junk_detect.py`：OCR 垃圾图扫描及人工审核状态。

### 4.3 AI 分类

- `ai_classify.py`：关键词、Chinese-CLIP、阈值和互斥标签规则（视觉特征启发式标签已于 2026-11 清理移除）。
- `ai_jobs.py`：可重试的持久 AI 后处理队列。
- `ai_validation.py`：人工样本、逐标签指标和阈值建议。
- `ai_metrics.py`：任务耗时、失败、无命中和 VLM 用量汇总。
- `nude_detect.py`：独立的图像检测能力，按配置调用。

### 4.4 展示与运维

- `webapi.py`：API 和页面路由，以及资源访问控制。
- `frontend/`：Vue 3 + Vite + TypeScript 前端工程（4 个入口：`portal.html` 门户 / `gallery.html` 图库 / `admin.html` 控制台 SPA / `tg-login.html` TG 登录）。产物 `dist/` 由 `app/webapi.py::_serve_dist_html` 与 `_serve_dist_asset` 经 `/`、`/gallery`、`/tg/login`、`/assets/*` 提供，文件名带内容 hash → immutable 缓存。控制台 9 页 + 2 登录页由 `admin_web.py` 统一回 `admin.html` 壳（`data-auth="anonymous"|"session"`），业务数据走 JSON API（契约见 [docs/frontend-admin-contract.md](frontend-admin-contract.md)）。批次 1/2 起旧 `gallery_html.py` / `index_html.py` / `login_html.py` 与 `app/views/*` 渲染层已下线，仅 `app/views/tools.py` 保留 `_read_public_api_key` 供管理台展示公开图 API 密钥。
- `admin_web.py`：管理路由 + 认证门禁 + 双模 JSON API（读接口 GET JSON；写接口 urlencoded + `csrf` 字段，带 `X-Requested-With: fetch` 返回 JSON，否则 303）。
- `ui_nav.py`：主导航与控制台分组侧边栏唯一来源（`ADMIN_NAV_GROUPS` / `render_admin_sidebar` / `inject_admin_subnav`，靛夜 2.0 R1）；管理台外壳为 `.ui-admin-layout` 双栏（桌面侧边栏 / ≤1100 胶囊横栏 / ≤760 静态）。
- `admin.py`：管理台业务层（AdminServer、`parse_channel_form`、配置读写与备份、AI/清洗配置、动作分发）。
- `model_runtime.py`：会话工厂之外含 GPU 诊断接口 `probe_gpu_status` / `reset_gpu_cooldown`（按模型隔离冷却 + 设备级冷却两级），`POST /admin/gpu/retry` 为管理台重探入口。
- `notify.py`：启动、恢复、错误和日报通知。
- `healthcheck.py`：Docker 健康检查入口。
- `preflight.py`：发布前数据库副本迁移检查。
- `version.py`：运行版本；`build_info.json` 是发布时由 `release.py` 生成的源码清单产物，不是仓库源码（`release.py:38-45`、`:228-229`）。
- `frontend/src/styles/tokens.css`：全站设计令牌唯一来源（深色 `--bg-base:#0e1024` + 浅色双主题，品牌渐变 `--grad` 靛→紫→青）；`ui.css` 为共享组件层（`.ui-card`/`.ui-toast`/`.ui-progress`/`.ui-skeleton`/`.ui-dialog-*` 等）；其余 `admin/gallery/portal/review/auth.css` 为页面专属样式（原样搬运自旧 `app/static`，视觉冻结；新增动效规则追加在 `admin.css`/`gallery.css` 末尾，只用 tokens 令牌）。图库卡片为瀑布流（按原始宽高比，grid row-span 保序布局，宽高缺失回退 4/5 并在加载后校正）。`app/static/` 只剩 `sw.js` 与 `ui-theme.js`（首帧防闪色，唯一来源，`static_rev` 版本化）。
- 静态资源经 `static_rev` 按内容 hash 加 `?v=` 并以 `immutable` 缓存；`/sw.js` 例外——Service Worker 注册 URL 固定、不能用内容 hash 做版本，故用 `no-cache` 每次导航重新校验。传输压缩（L14）由 `app/http_compress.py` 承担：**自写 content-type 白名单**（`text/*`、`application/javascript`、`application/json`、`image/svg+xml` 等，另排除 `text/event-stream`）的纯 ASGI 中间件，判定只依赖本模块的名单，不引用 starlette 的 `DEFAULT_EXCLUDED_CONTENT_TYPES`——批次 4 撤回时实测的旧 pin `fastapi==0.115.12` → starlette 0.46.x 的排除表只有 `text/event-stream`，挂 `GZipMiddleware` 会让 1 核容器压缩图片流（批次 4 撤回原因，见 IMPROVEMENT_PLAN §16，重做记录见 §27）。图片走 passthrough 分支，一次拷贝都不做；缓冲上限 256 KiB。护栏 `tests/test_http_compress.py`（真实 HTTP 打 `image/jpeg` 无 `content-encoding`）+ `tests/test_release_readiness.py::GZipDeferralTests`。
- `protect_media` 中间件对 `/admin*`、`/api/*`、`/images/*`、`/assets/*` 兜底 `Cache-Control: private, no-store`，但**不覆盖路由自己声明过的缓存头**：`/assets/*`（Vite 产物，文件名自带 hash）与 `/admin` 下带 `.css`/`.js` 扩展名的静态资源放行 `immutable`，页面与 API 语义不变。

## 5. 核心数据流

### 5.1 图片采集

1. 实时事件或历史补采取得消息。
2. `processed` 表判断频道与消息 ID 是否已经处理。
3. 用消息键登记进程内任务并进入有界处理槽；限速器检查配额，并在可用时使用 Redis 共享计数。不同频道可并行处理，同一消息不会重复执行。
4. 下载到 `/data/tmp`，检查文件大小、像素、宽高和图片可解码性。
5. 计算 SHA256、pHash 和 dHash；与有效图片及已删除哈希共同去重。dHash 距离 ≤15 时按 16 个 4-bit band 表达式索引在 SQL 层召回候选（鸽巢原理保证不漏判），再对少量候选做双哈希精确确认；阈值超过 15 回退全表比对。比对在线程池执行，不阻塞采集事件循环。推荐阈值 ≤12（配置过宽会误杀不同图片）。
6. 原子移动到 `/data/library/<category>/`。
7. 在一个 SQLite 事务中写入图片、处理状态、初始规则标签和标签来源。
8. 提交 AI 后处理状态，并触发增量 OCR 等后续任务。

采集完成不等待模型推理。模型故障或全库分类不会阻塞新消息入库。

### 5.2 AI 后处理

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> succeeded: 推理成功且有标签
    pending --> no_hit: 推理成功但无标签
    pending --> failed: 推理失败
    pending --> missing: 原图缺失或路径无效
    failed --> succeeded: 到期重试成功
    failed --> no_hit: 到期重试无标签
    missing --> succeeded: 文件恢复后重试成功
    missing --> no_hit: 文件恢复后重试无标签
    succeeded --> pending: 分类版本变化
    no_hit --> pending: 分类版本变化
    failed --> pending: 分类版本变化
    missing --> pending: 分类版本变化
```

图中为持久状态；没有持久化的 `running` 状态。失败/缺失项到期后直接参加重试，不先写回 `pending`。推理期间记录保留原状态，重启可重新处理；后台任务面板另有运行状态。

`image_ai_results` 同时作为持久 AI 队列，保存图片 ID、配置版本、状态、尝试次数、错误和下次重试时间。新图片由数据库触发器直接入队；分类配置或模型指纹变化时只执行一次版本重排，日常轮询通过队列索引读取待处理或到期重试项，不扫描图片全表。重任务锁只覆盖单张推理，不覆盖等待期或整批扫描。`image_tag_sources` 是标签筛选的规范化数据源，旧版仅有逗号标签的记录会在启动时补齐来源；人工和规则标签与 AI 标签按来源区分，重新分类不会删除同名人工标签。

### 5.3 图库查询与图片访问

画廊从 SQLite 按分类、精确标签、收藏、频道、尺寸、比例、日期和关键词分页查询。常用的状态、分类、时间和标签组合均有复合索引。浏览器切换筛选条件时会取消旧请求并校验请求序号，避免旧结果覆盖新页面。

- 管理会话可访问管理和写操作。
- API Key 只允许读取。
- 收藏、标签和删除要求管理会话并校验跨站请求。
- `/images` 与 `/thumbs` 使用绑定路径、带过期时间的签名链接。
- 受保护资源返回 `private, no-store`。

### 5.4 删除与恢复

相似图和垃圾图人工确认后进入 7 天回收站。数据库保留被删图片的 SHA256、pHash 和 dHash，避免相同内容再次采集。回收记录已合入 `collector.db`；迁移按行合并，冲突时整体回滚且保留源库。回收站过期清理采用意图先行：先持久化 `expiring` 状态再删除文件，中断后由维护任务按「文件已删」收敛为 `expired`，不会永久卡在回收中。

磁盘自动清理按已保存条件执行直接清理。每条记录先进入 `cleanup_pending`，文件删除后再提交数据库删除；进程中断后会根据文件是否存在恢复为有效记录或完成删除，以弥补图库文件与 SQLite 之间没有跨系统事务的问题。

## 6. 数据布局

```text
/vol1/1000/TG/                 服务器项目与运行配置
  app/                         当前服务器源码副本
  config.yaml                  频道与业务配置
  .env / .env.admin            运行环境与管理凭据
  data/
    collector.db               主数据库（WAL）
    sessions/                  Telegram 会话
    model/                     AI 模型与标签向量
    tmp/                       下载临时目录
    thumbs/                    缩略图缓存
    recycle-bin/               7 天回收站
    db-backups/                数据库在线备份
    config-backups/            配置备份
    ai-validation.json         当前人工验证集
    ai-metrics.jsonl           AI 运行指标
    background-jobs.json       后台任务状态

/vol2/1000/TG图库/             实际原图，对应容器 /data/library
```

测试源码只保留在本地 `tests/`。发布时临时挂载到候选容器执行，生产镜像和服务器运行目录不保存测试源码或测试日志。

## 7. 后台任务与资源控制

主进程维护配置监听、历史补采、索引、连接监控、数据库维护、磁盘告警、去重、清理、日报、停滞监控和频道重检任务。频道重检（默认每 6 小时）重跑频道解析：连续 3 轮解析失败的来源经管理台安全写回路径（备份 + dump 回验）从 config.yaml 自动移除并通知，判定带健康轮守卫（本轮至少一个来源成功才计数），防止网络故障误删。管理后台保存或外部修改有效配置后，运行快照、下载限速、规则与 AI 缓存会自动刷新；频道变化会重新解析并补采。所有常驻任务都纳入关闭流程。每日任务（日报、全库去重等）按「已过当日计划时刻且当天没跑成」触发，事件循环被卡过窗口后当天会补跑；已跑日期写入 `data/daily-last-run.json`，因此补跑去重跨容器重启生效，失败则按 10 分钟节流重试而不是每 30 秒刷一次。频道重检的 `channel_recheck_seconds=0` 只表示禁用，任务不再整体退出，热改回非 0 即恢复；启用后最低 600 秒，启用判定与间隔共用同一个钳制函数。数据库维护窗口里审核数据维护（候选清理）单独兜底：NAS 只读或权限导致删除失败时告警并跳过该步，`quick_check`、孤儿统计与每日备份照常执行。OCR、CLIP、向量重建、缩略图批处理、相似扫描和数据库维护通过统一重任务锁限制资源争用；任务状态写入 `background-jobs.json`，支持去重提交、取消和重启后标记中断。管理台运行快照带 60 秒 TTL 缓存并复用于 `/healthz`（`/healthz` 只复用 60 秒内的快照，超龄时向主循环重新探测，主循环无响应则报 unhealthy），避免每渲染一页都在 webapi 事件循环上等待主循环的全图库扫描；数据库备份同样在线程池执行。快照读缓存意味着保存配置后页面数据最多延迟 60 秒刷新。

进程启动后执行 gc.freeze（启动期长命对象移出 GC 回收集）并调高 GC 阈值，降低常驻 GC 开销；事件循环优先使用 uvloop（依赖缺失时回退标准 asyncio）。ONNX 推理线程与缩略图工线程可经 runtime 配置（onnx_threads / thumb_workers）。当前 Compose 限制物理内存 1 GiB、CPU 配额 1 核（2026-11-21 由 3 核压制）。Compose 显式设置 `memswap_limit: 2g`（与 `mem_limit: 1g` 合计允许 2 GiB），实际额度需用 Docker inspect 核对。512 MiB 禁用 swap 的隔离测试已通过真实 CLIP 单张推理（历史条件），不代表所有并行任务或模型组合都能在当前额度运行。

推理后端由 `runtime.inference_device` 控制（auto 默认 / gpu / cpu）：auto 与 gpu 经 `model_runtime.create_cpu_session` 统一工厂优先创建 OpenVINO GPU 会话，失败按模型隔离冷却 10 分钟并回退 onnxruntime CPU，到期自动重试（成功即复位）；仅设备级故障才全模型冷却并重建 Core；`cpu` 直达 CPU。`320n.onnx` 在 GPU 排除名单中，始终使用 onnxruntime CPU。2026-11-21 核显推理上线：Compose 直通 `/dev/dri`（video/render 组），镜像内置 compute-runtime 26.35.39758.10 + IGC 2.41.5，deb 由 `scripts/fetch_gpu_debs.sh` 按 sha256 清单拉取校验。历史根因：2026-09-28 在宿主自带 26.27 驱动的容器中，原始 CLIP、FP16 与仅含 ReLU 的微型模型编译均报 `CL_OUT_OF_HOST_MEMORY`，微型模型也失败说明与模型大小无关；后定位为 26.27 在 Gen12 核显容器内设备枚举段错误的驱动 bug（openvino#38101），升级 compute-runtime ≥ 26.35 解决。GPU JIT 编译缓存在持久卷 `/data/ov_cache`（实测约 201 MB，重启不失效）。

compile 配置选型（2026-11-21 实测，`scripts/gpu_config_bench.py`，100 张真实库图 + 生产同款预处理，P50 为主）：

| 配置 | 编译 | 单图延迟 mean/p50/max | 对 (a) 分数漂移 | 结论 |
| --- | --- | --- | --- | --- |
| (a) 仅 CACHE_DIR（现状） | 11.05s | 116.4 / 113.7 / 150.1 ms | — | 维持 |
| (b) INFERENCE_PRECISION_HINT=f16 | 7.59s | 116.1 / 113.9 / 143.3 ms | 0（阈值/argmax/top3 零翻转） | 不采纳：GPU 插件默认已按 FP16 执行，hint 无增益 |
| (c) PERFORMANCE_HINT=THROUGHPUT + NUM_STREAMS=2 | 9.54s | 118.4 / 114.6 / 165.3 ms | 0 | 不采纳：队列串行喂数，流式无收益且尾部更差 |

核显 CLIP 单张延迟锚点：项目自测 ~140ms，本次 100 样本 p50 ~114ms（CPU 650-950ms）。

CLIP 在 GPU 上经 `OVSession` 适配器执行（兼容 onnxruntime 会话的 run/get_inputs 接口），CPU 路径 2 个计算线程并关闭线程空转；NudeNet 的 `320n.onnx` 因动态输入在 OpenVINO GPU run 期崩溃，固定走 onnxruntime CPU；移除错误的 Azure GPU 回退逻辑。OCR 的 CPU 推理走 onnxruntime 子进程（2026-11-20 由 OpenVINO 迁出：OV 运行时内存地板 ~460MB，在 512 MiB 容器内叠加主进程必触发 memcg OOM 击杀 OCR 子进程；ORT 峰值 362MB、检出框数一致），2 个计算线程、1 个流，cv2/OMP 线程同步限为 2。缩略图默认并发从 4 降为 2，减少同时解码大图的内存峰值，可通过 `THUMB_WORKERS` 调整。

AI 队列保留：持久化新图片分类、失败重试及分类版本状态，避免已完成图片重复推理。空队列每 30 秒检查一次，不会持续执行模型。

队列查询只读取图片 ID、路径和频道名。CLIP 的完整单图/批量推理与向量重建共用锁，避免推理期间缓存被替换。模型闲置 5 分钟后由队列调度器释放会话和标签向量引用；检查不等待正在执行的推理，下次分类自动重新加载。实际 RSS 回落受运行库内存回收影响，首次重新分类会增加模型加载时间。

运行保护：分类任务检测到 AI 配置变化时停止旧配置的处理，推理返回后再次检查，避免提交过时标签。OCR 运行在独立子进程中，仅允许一个未完成推理；超时终止子进程并释放其内存，下次请求重新加载，被超时的图片不标记完成、留待重扫。CLIP 与 NudeNet 通过 `model_runtime.select` 单模型族互斥：切到 CLIP 时停止 OCR 子进程，切到 OCR 时释放 CLIP 与 NudeNet 会话，避免多模型同时驻留；闲置由调度器释放并执行 `malloc_trim`。缩略图路径锁随使用结束回收，线程池每批最多提交并发数的两倍任务，避免为整库积累 Future 对象。

## 8. 发布与回滚

`release.py` 只上传 `app/`、本地测试和构建脚本到一次性发布目录，不上传 `.env`、`.env.admin`、`config.yaml` 或 `docker-compose.yml`。

`release.sh` 执行：

1. 校验 Compose。
2. 构建候选镜像。
3. 在无网络、只读、无生产凭据的候选容器中运行完整测试。
4. 用真实配置做只读解析检查。
5. 在线备份数据库，并在副本上执行迁移预检。
6. 备份当前运行镜像。
7. 切换容器并等待健康。
8. 冒烟检查门户、管理登录、画廊和健康接口。
9. 失败自动恢复上一镜像。

脚本会保留带时间戳的发布/回滚镜像，切换成功后由 `app/release_images.py --apply` 自动清理，只保留最近 3 个 `release-*` 与 2 个 `prev-*`（保护正在运行的镜像与 `latest`，不加 `--force`、不做全局 prune；不带 `--apply` 为 dry-run）；更早的镜像需手动清理。本次发布目录在成功验收后清理。镜像回滚不恢复数据库、原图或配置。文档与 Compose 不在发布清单内，需单独同步。

## 9. 当前边界

- 单 Telegram 用户账号；多账号需要独立会话、频道归属、配额和故障隔离设计。
- SQLite 适合当前单进程规模；没有并发写入或跨主机需求时无需迁移 PostgreSQL。
- 相似图全库扫描仍随图库规模增长，应在规模明显上升后再引入经过穷举校验的分段索引。
- AI 阈值应以独立人工留出集评估；没有足够正负样本时保持保守阈值。
- `main.py`（3,759 行）仍较大；`admin.py` 已于 2026-11-28 完成视图层拆分（业务层 689 行 + `views/` 包约 1,710 行，REFACTOR_AND_GPU_PLAN.md Phase 3 §5.1）。当前实测：main.py 3759 / admin.py 689 / db.py 1943 / webapi.py 1689 / admin_web.py 1564。main.py 的拆分已随批次 9 销账，不在当前计划内；docs/review/2026-11-24/backend.md §3 仅保留为历史架构建议。

## 10. 维护原则

- 运行配置和凭据不进入镜像、发布包或文档。
- 新图入库优先于可重试的后处理。
- 所有删除保留去重依据；可恢复操作优先使用回收站。
- 发布先验证候选，再切换生产。
- 生产目录只保存运行需要的源码、配置和数据；测试、日志快照和一次性脚本按需生成并及时清理。
