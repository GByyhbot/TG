# TG 图库采集器架构

核对日期：2026-09-29。本文描述当前实现，操作命令见[运维手册](OPERATIONS.md)，项目入口见 [README](../README.md)。不记录密码、Token 或其他凭据。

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

容器的 `8090` 端口提供统一 Web 服务，`8091` 提供 Bot 代理。宿主机端口由 `.env` 决定。容器以只读根文件系统运行，持久数据写入 `/data`、图库及可写的 `/app/config.yaml` 挂载；临时文件写入 `/tmp`。

## 4. 模块边界

### 4.1 采集与运行时

- `main.py`：实时监听、历史补采、失败重试、任务调度、连接监控和进程生命周期。
- `auth.py`：首次 Telegram 授权。
- `common.py`：配置、代理和路径等公共读取逻辑。
- `limiter.py`：分钟、小时、每日配额及随机延迟。
- `runtime_utils.py`：运行时通用工具。
- `media_utils.py`：文件扩展名、图片元数据等媒体工具。

### 4.2 数据与图片处理

- `db.py`：主要业务数据库访问层，写操作使用事务和进程内锁；部分查询和 AI 队列 SQL 位于对应业务模块。
- `migrations.py`：旧相似审核数据库到 `collector.db` 的幂等迁移。
- `phash.py`：pHash、dHash 和近似匹配。
- `thumbs.py`：WebP 缩略图生成与路径映射。
- `indexer.py`：基于数据库聚合生成图库统计索引。
- `similar_review.py`：相似候选审核、回收与恢复。
- `junk_detect.py`：OCR 垃圾图扫描及人工审核状态。
- `tag_rules.py`：基于频道、分类、日期和尺寸的规则标签。

### 4.3 AI 分类

- `ai_classify.py`：关键词、Chinese-CLIP、阈值和互斥标签规则（视觉特征启发式标签已于 2026-11 清理移除）。
- `ai_jobs.py`：可重试的持久 AI 后处理队列。
- `ai_validation.py`：人工样本、逐标签指标和阈值建议。
- `ai_metrics.py`：任务耗时、失败、无命中和 VLM 用量汇总。
- `nude_detect.py`：独立的图像检测能力，按配置调用。

### 4.4 展示与运维

- `webapi.py`：API 和页面路由，以及资源访问控制。
- `gallery_html.py`、`index_html.py`、`login_html.py`：页面模板。
- `admin_web.py`、`admin.py`：管理路由与页面渲染。
- `notify.py`：启动、恢复、错误和日报通知。
- `healthcheck.py`：Docker 健康检查入口。
- `preflight.py`：发布前数据库副本迁移检查。
- `version.py`、`build_info.json`：运行版本和源码清单。

## 5. 核心数据流

### 5.1 图片采集

1. 实时事件或历史补采取得消息。
2. `processed` 表判断频道与消息 ID 是否已经处理。
3. 用消息键登记进程内任务并进入有界处理槽；限速器检查配额，并在可用时使用 Redis 共享计数。不同频道可并行处理，同一消息不会重复执行。
4. 下载到 `/data/tmp`，检查文件大小、像素、宽高和图片可解码性。
5. 计算 SHA256、pHash 和 dHash；与有效图片及已删除哈希共同去重。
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

相似图和垃圾图人工确认后进入 7 天回收站。数据库保留被删图片的 SHA256、pHash 和 dHash，避免相同内容再次采集。回收记录已合入 `collector.db`；迁移按行合并，冲突时整体回滚且保留源库。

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
    review-backups/            审核数据备份
    ai-validation.json         当前人工验证集
    ai-metrics.jsonl           AI 运行指标
    background-jobs.json       后台任务状态

/vol2/1000/TG图库/             实际原图，对应容器 /data/library
```

测试源码只保留在本地 `tests/`。发布时临时挂载到候选容器执行，生产镜像和服务器运行目录不保存测试源码或测试日志。

## 7. 后台任务与资源控制

主进程维护配置监听、历史补采、索引、连接监控、数据库维护、磁盘告警、去重、清理、日报和停滞监控任务。管理后台保存或外部修改有效配置后，运行快照、下载限速、规则与 AI 缓存会自动刷新；频道变化会重新解析并补采。所有常驻任务都纳入关闭流程。OCR、CLIP、向量重建、缩略图批处理、相似扫描和数据库维护通过统一重任务锁限制资源争用；任务状态写入 `background-jobs.json`，支持去重提交、取消和重启后标记中断。

当前 Compose 限制物理内存 512 MiB、CPU 配额 3 核；最近服务器的 RAM 加 swap 总上限为 1 GiB。Compose 未显式设置 swap，实际额度需用 Docker inspect 核对。512 MiB 禁用 swap 的隔离测试已通过真实 CLIP 单张推理，不代表所有并行任务或模型组合都能在该额度运行。

当前服务器使用 CPU 推理。2026-09-28 在 1 GiB 隔离容器中测试：原始 CLIP、FP16 固定单张输入/单流/单编译线程，以及仅含 ReLU 的微型模型，均在 GPU 编译时报 `CL_OUT_OF_HOST_MEMORY`。微型模型也失败，因此不能归因于模型太大，当前宿主驱动与容器运行时组合未通过验证，具体根因尚未确定。Compose 不直通 `/dev/dri`，不挂载宿主 OpenCL/Intel 动态库；如要恢复 GPU，先验证微型模型，再测真实模型性能和输出一致性。

CLIP 固定使用 CPUExecutionProvider，2 个计算线程并关闭线程空转；移除错误的 Azure GPU 回退逻辑和镜像 OpenCL 系统依赖。OpenVINO 仍用于 OCR 的 CPU 推理，限制为 2 个计算线程、1 个流。缩略图默认并发从 4 降为 2，减少同时解码大图的内存峰值，可通过 `THUMB_WORKERS` 调整。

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

脚本会保留带时间戳的发布/回滚镜像，并不自动只保留两个；本次发布目录在成功验收后清理。镜像回滚不恢复数据库、原图或配置。文档与 Compose 不在发布清单内，需单独同步。

## 9. 当前边界

- 单 Telegram 用户账号；多账号需要独立会话、频道归属、配额和故障隔离设计。
- SQLite 适合当前单进程规模；没有并发写入或跨主机需求时无需迁移 PostgreSQL。
- 相似图全库扫描仍随图库规模增长，应在规模明显上升后再引入经过穷举校验的分段索引。
- AI 阈值应以独立人工留出集评估；没有足够正负样本时保持保守阈值。
- `main.py`（约 3,400 行）与 `admin.py`（约 2,400 行）仍较大；2026-11 已完成死代码清除与重复逻辑合并（main.py 3394 行 / admin.py 2462 行 / db.py 1754 行），后续拆分应围绕稳定边界进行，并保持现有接口和回归测试。

## 10. 维护原则

- 运行配置和凭据不进入镜像、发布包或文档。
- 新图入库优先于可重试的后处理。
- 所有删除保留去重依据；可恢复操作优先使用回收站。
- 发布先验证候选，再切换生产。
- 生产目录只保存运行需要的源码、配置和数据；测试、日志快照和一次性脚本按需生成并及时清理。
