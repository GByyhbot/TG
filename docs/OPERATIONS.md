# 运维与配置手册

核对日期：2026-11-26。项目入口见 [README](../README.md)，实现逻辑见[架构说明](ARCHITECTURE.md)。服务器命令默认在 `/vol1/1000/TG` 执行；`release.py` 在本地项目目录执行。

## 配置边界

| 文件 | 用途 | 更新方式 |
| --- | --- | --- |
| `.env` | Telegram API、宿主端口及 Compose 变量 | 修改后重建容器 |
| `.env.admin` | 管理凭据及其他容器环境变量 | 修改后重建容器 |
| `config/config.yaml` | 频道、过滤、分类、通知和维护配置 | 管理后台保存，或外部编辑后等配置监听热更新 |
| `docker-compose.yml` | 资源限制、挂载、网络和端口 | 校验后重建容器 |
| `.env.deploy` | 本地发布 SSH 参数 | 仅由本地发布工具读取，不上传 |

模板为 `.env.example`、`.env.admin.example`、`config.example.yaml`。不要用模板覆盖已有安装。`config.yaml` 外部修改约每 10 秒检查一次；无效配置不会替换采集器当前运行快照。模板中的 `admin.port` 是旧配置遗留（无代码读取），当前管理台与 Web API 共用端口，不需要额外开放管理端口；监听地址仍读取 `admin.host`，端口读取 `webapi.port` / `botproxy.port`，而 Compose 把容器端口写死为 8090/8091——改端口必须同步改 Compose 映射。

配置以**目录**挂载：`./config:/app/config:rw` + `TG_CONFIG=/app/config/config.yaml`。这不是风格选择——容器 rootfs 只读，旧的单文件挂载 `./config.yaml:/app/config.yaml` 让 `app/admin.py:1817` 的 `_write_config` 连兄弟临时文件都建不出来（2026-11-26 NAS 实测 `errno=30 Read-only file system`，见 IMPROVEMENT_PLAN.md §19），管理台「保存并应用」与失效频道自动写回全部失效。挂目录之后临时文件与目标在同一个可写文件系统里，`os.replace` 才是原子的。三处口径（挂载目录、`TG_CONFIG`、`app/common.py` 的 `DEFAULT_CONFIG_PATH`）由 `tests/test_config_mount.py` 钉住。

存量安装迁移一次即可（需要重建容器；**2026-11-26 已在 NAS 执行完毕**，验收见下）：

```bash
mkdir -p config
mv config.yaml config/config.yaml   # 迁移后根目录的 config.yaml 不再被读取，别留第二份
# 同步 docker-compose.yml：TG_CONFIG 指向 /app/config/config.yaml，
# volumes 里的 ./config.yaml:/app/config.yaml:rw 换成 ./config:/app/config:rw
docker compose config -q && docker compose up -d --force-recreate tgcollector
```

迁移后必须实测一次真实落盘（补上 §19 的「端到端未验证」留白）。2026-11-26 迁移当天在 NAS 上跑的是生产同一段 `_update_config`（读 → 恒等修改 → `yaml.safe_dump` → 备份 → `tmp + os.replace`）：**没有 EROFS**，`config/*.tmp` 无残留，`/data/config-backups` 轮转到 10 份，随后按原始字节还原，sha256 与迁移前一致（`569b6806…`，6779 字节）。运行进程的闭环由 `app/main.py:1483` 的 `config_watch_task` 证明——写完约 10 秒后日志出现 `运行配置已热更新`。同一容器 `health=healthy restarts=0`，`/`、`/admin/login`、`/gallery`、`/healthz` 全 200，近 25 分钟日志 `traceback=0`、`read-only file system=0`、`配置热更新失败=0`，且 `/app/config.yaml` 已不存在（旧挂载点随 recreate 消失）。

管理台「保存」会用 `yaml.safe_dump` 重写整份文件，键序与注释不保证保留（实测线上这份含 1 行注释，落盘字节与读入不同）。要保留注释就改文件让 watcher 生效；走管理台则先确认 `/data/config-backups` 里有回退副本。`release.sh` 的发布校验对两种布局都兼容：先找 `config/config.yaml`，没有再回退根目录 `config.yaml`，两者都不存在就直接失败——否则 Docker 会把缺失的挂载源建成**空目录**，剩下的报错只会是 `IsADirectoryError`，看不出真问题是配置搬了家。

发布不会覆盖 `.env`、`.env.admin`、`config.yaml` 或 Compose。仓库根的 `config.example.yaml`、`docker-compose.yml`、`Dockerfile` 与 `docs/*.md` 会上传到发布暂存目录，并以只读方式挂进候选镜像供测试核对口径——它们既不会写回服务器源码目录，也不会替换线上 Compose。部署配置或文档变更仍需单独同步并核对，不能仅运行发布命令就认为已生效。

镜像门禁跑在候选镜像里（`release.sh` 的 `docker run … python -m unittest discover -s tests -q`），所以 `tests/` 只能用镜像装得下的依赖：`requirements.txt` 未 pin 的包（如 `httpx`，它只在 fastapi 未安装的 `standard` extra 里）在本地全绿也会在镜像里 `ModuleNotFoundError`。同理，核对依赖行为要以 pin 的版本为准，不能拿本机 site-packages 当依据。护栏 `tests/test_release_readiness.py` 会把这两条钉住。

## 频道与采集

管理后台设置分类名称、存储目录、启停和频道来源。每个分类的 `download` 可覆盖全局宽高、大小、像素数、感知哈希距离和历史补采量。`category` 对应图库目录；更改配置不是迁移已有图片。

感知哈希去重阈值 `phash_distance` / `dhash_distance` 推荐保持 12/12：两把哈希需同时达标才判重复，阈值越大误杀越少越宽松也越容易把不同图判重。dHash 距离 ≤15 内数据库按 band 索引召回、不会漏判；超过 15 回退全库逐行比对，大图库时明显变慢。阈值只影响新入库图片的判定，修改后立即热生效。

保存有效配置后刷新运行参数；频道变化会重新解析并触发补采。历史游标用于补齐消息，失败记录可重试；重试查询限定于当前启用且成功解析的来源。采集完成不等待 AI。

资源占用调优（1G / 1 核容器默认已保守）：`runtime.onnx_threads` 控制 CLIP/OCR 推理线程数（默认 2，降为 1 可再省 CPU 但推理变慢）；`runtime.thumb_workers` 控制缩略图工线程数（热更生效）；`download.concurrency` 控制下载并发槽（热更生效，峰值内存随并发上升）。下载并发槽与 ONNX 线程是内存峰值的主要旋钮；CLIP 会话闲置 5 分钟自动释放并 malloc_trim，OCR 在独立子进程运行、超时即杀。事件循环自动使用 uvloop（不可用时回退标准 asyncio）。

失效频道源自动清除：频道源（sources 中的条目）连续 3 轮解析失败（默认每 6 小时定时重检一轮，配置变化与手动「解析频道」也计数）后，将从 config.yaml 自动移除并推送通知；分组被删空时自动停用。判定带健康轮守卫——本轮至少 1 个来源解析成功才计数，全网解析失败视为网络故障不误删。被移除的来源可从 `data/config-backups` 恢复（保留最近 10 份）。开关与阈值在 `runtime.auto_prune_channels` / `auto_prune_threshold` / `channel_recheck_seconds`（0 = 关闭定时重检）。

代理地址以实际 `config.yaml` 为准，不把某台服务器的地址作为所有安装的默认值。`download.limit` 的分钟、小时、日限额设为 `0` 表示关闭对应限制；其他尺寸和像素过滤仍生效。

## AI 分类与持久队列

自动分类主链路是关键词规则与可选 Chinese-CLIP；NudeNet 可为 CLIP 标签提供检测分数。OCR 属于独立的文字广告检测，不是每条 AI 队列记录的必经步骤。

配置层级如下（参数都在 `ai_classify` 内）：

| 路径 | 用途 |
| --- | --- |
| `enabled` | 分类总开关；后台启停状态也需允许运行 |
| `labels`、`keywords` | 标签提示词和关键词规则 |
| `model.enabled` | 是否启用本地 CLIP |
| `model.model_path`、`model.labels_emb` | 视觉模型和标签向量路径 |
| `model.threshold`、`model.strict_thresholds` | 默认及逐标签阈值 |
| `model.crop_fusion` | 整图与局部裁剪融合 |
| `model.auto_tag_high_confidence_only`、`model.high_conf_margin` | 自动标签的置信要求 |
| `model.exclusive_groups`、`model.max_tags_per_image` | 互斥标签与标签数上限 |
| `model.negative_prompt`、`model.negative_scale` | 可选负面提示及扣分系数 |
| `nudenet` | 检测模型、开关、置信阈值与标签映射 |

同一标签的多条提示词用 `|` 分隔。修改标签或提示词后重建标签向量；向量行数为全部提示词数，启用负面提示时还包含额外一行。不要把模型文件和标签向量独立替换成不匹配的版本。阈值调整优先使用后台验证集评估。

队列保存在 `collector.db` 的 `image_ai_results`，不是需要单独部署的消息服务，也不依赖 Redis。它负责：

- 新图片分类、成功和无命中记录，避免同版本重复推理。
- 失败或原图缺失重试，等待时间从 60 秒递增，上限 3600 秒。
- 配置或模型版本变化后重新入队，并保留人工与规则标签。

调度器每 30 秒检查一次。连续推理失败 5 次会结束本轮，保留到期重试。配置变化会停止旧配置任务，结果提交前再次检查。普通“暂停”保留队列；“重置分类”会重新建立分类状态，应区分使用。

## 资源限制与模型

当前 Compose 使用 `mem_limit: 1g`（2026-11-20 由 512m 上调至 640m 配合 OCR 迁移，2026-11-21 核显推理上线再调至 1g）、`cpus: 1`（2026-11-21 由 3 核压制，= 宿主 4 核的 25%，线上经 `docker update` 热生效）、只读根文件系统、160 MiB `/tmp` tmpfs，并直通 `/dev/dri/renderD128` 与 `/dev/dri/card0`（宿主组 44/105）供核显推理。物理内存限制不等于 RAM 加 swap 的总限制：Compose 未设 `memswap_limit` 时默认 `MemorySwap = 2× mem_limit`，即额外约 1 GiB swap，具体以 Docker inspect 为准。若需禁止 swap，需显式设置 `memswap_limit: 1g` 并重新验证，本项目当前未设置该项。

代码注释里的容器内存额度以本节为准（L-13）：写当前值就跟着 `mem_limit` 改，写历史实测必须标成历史，否则容量评估（例如 M-18 的 OOM 推算）会按早已作废的 512/640 MiB 计算。常驻模型的实测峰值：视觉会话约 345 MiB、文本编码器约 408 MiB（两者同时常驻有 OOM 风险，分类空闲 300 秒后整体卸载），OCR 子进程用 onnxruntime 时峰值约 362 MiB；这些数字来自特定测试条件，改额度时按上面的口径重新实测，不要直接抄用。`PRAGMA mmap_size` 保持默认关闭——库文件在 SMB 挂载上，mmap 遇网络中断以 SIGBUS 直接打死进程。

读取密钥的传递方式（L-14）：`X-API-Key` 请求头优先，查询串 `?key=` 只为 `<img src>` 这类带不上请求头的场景与既有外链保留；查询串会进 uvicorn/反向代理访问日志和浏览器历史，新接口不要再把密钥做成 Query 参数（`tests/test_comments_and_api_key.py` 钉住现有清单）。对外分享优先用已实现的短期签名媒体链接（`sig` + `expires`，15 分钟内有效），而不是公开 `api_key` 本身。写操作只认管理会话 Cookie，并额外要求同源与 `X-Requested-With`。

CLIP 使用 2 个计算线程，禁用线程空转及内存 arena；闲置 300 秒后释放会话和标签向量引用，下次使用重新加载。OCR 使用 2 个计算线程、1 个推理流，只允许一个未完成任务。缩略图默认 2 个工作线程，每批最多提交工作线程数两倍的任务，路径锁使用结束后回收。`THUMB_WORKERS` 是容器环境变量；仅写入未被 Compose 传入的 `.env` 项不会生效。

画廊懒生成的缩略图与批量预热共用同一规模（`runtime.thumb_workers`，默认 2），但走一条独立线程通道，上限为该值 + 8 个排队槽，不再占用事件循环的默认执行器（下载、AI、维护任务共用那一批线程）。超出上限或单张解码超过 20 秒时接口直接回 `503` 并带 `Retry-After`（忙 2 秒、超时 5 秒），浏览器稍后重试即可，请求不会挂在队列里；`app.thumbs.lazy_lane_stats()` 是通道规模与在途数的只读口径（供排查时在容器内调用，未挂到管理台接口）。N100 一核容器上，这条通道的作用是把首屏几十张 480px 解码的峰值挡在采集与接口延迟之外，而不是让它们把容器推到 OOM。

```bash
# 查看实际生效额度、健康、OOM 与重启次数
docker inspect -f 'memory={{.HostConfig.Memory}} memory_swap={{.HostConfig.MemorySwap}} health={{.State.Health.Status}} oom={{.State.OOMKilled}} restarts={{.RestartCount}}' tgcollector
docker stats --no-stream tgcollector

# 修改 Compose 后，使设置生效
docker compose config -q
docker compose up -d --no-build --force-recreate tgcollector
```

历史验证：512 MiB、禁用 swap 的隔离容器中真实 CLIP 单张推理成功；另一次 1 GiB 隔离测试中 CLIP 释放前后 RSS 约为 380.1 → 51.6 MiB。这些是特定测试条件的结果，不是生产峰值保证。生产同时缓存模型、解码大图或重建向量时仍需观察内存与 swap。

GPU 已于 2026-11-21 上线：Compose 直通 `/dev/dri`，镜像内置 compute-runtime 26.35.39758.10 + IGC 2.41.5（宿主自带 26.27 在容器内设备枚举段错误，升级后解决，见 openvino#38101；deb 缺失时用 `scripts/fetch_gpu_debs.sh` 按 sha256 清单拉取）。CLIP / NudeNet 推理默认核显 GPU，失败进入 10 分钟冷却后自动重试，冷却期回退 onnxruntime CPU（管理台 AI 队列卡片显示当前推理后端）；JIT 编译缓存在持久卷 `/data/ov_cache`（实测约 201 MB，重启不失效）。历史记录：2026-09-28 宿主驱动 26.27 下原始 CLIP、FP16 与微型 ReLU 模型均报 GPU 编译错误。OCR 仍为 CPU 子进程（2026-11-20 由 OpenVINO 迁出，内存余量考虑）。

## 图库检测与删除

`/admin/junk` 集中提供相似图、文字广告检测和磁盘清理；`/admin/similar` 提供候选审核和回收站操作。

- 相似图与文字广告候选需要人工审核；不要把低置信候选当成确定重复或垃圾。
- 普通审核回收保留 7 天恢复窗口；原图与审核状态需一起保留。
- 磁盘自动清理用于释放空间，直接清理不保证可恢复。
- OCR 超时会中止扫描，不将该图片标记为已完成；底层推理实际结束前拒绝新推理。持续卡住时查看日志并重启服务后重试。

## 数据与备份

| 位置 | 内容 |
| --- | --- |
| `data/collector.db` | 主数据库，运行时使用 WAL |
| `data/db-backups/` | SQLite 在线备份 |
| `data/config-backups/` | 配置保存前备份 |
| `data/sessions/` | Telegram 登录会话 |
| `data/model/` | 模型和标签向量 |
| `data/thumbs/`、`data/tmp/` | 缩略图、下载临时文件 |
| `data/recycle-bin/` | 可恢复原图 |
| `/vol2/1000/TG图库/` | 原图库，独立于项目目录 |

默认维护间隔 86400 秒，执行完整性检查、checkpoint、优化和在线备份，备份保留数由 `maintenance.backup_keep` 控制，模板为 7。配置备份与数据库备份不能替代原图、模型和会话备份。

恢复数据库前停止容器，保留当前数据库及 WAL/SHM 文件，再选择经过完整性检查的在线备份恢复。不要运行中只复制 `collector.db` 当作一致性备份；不要让旧 WAL 与恢复后的数据库混用。数据库恢复不会自动回滚原图删除或配置变化。

## 发布与回滚

在本地准备 Python、Paramiko 及已有 SSH 发布配置。`release.py` 读取被忽略的 `.env.deploy`，使用 `TG_DEPLOY_HOST`、`TG_DEPLOY_USER`、`TG_DEPLOY_PASSWORD`、`TG_DEPLOY_ROOT`；不要把密码写入命令行或文档。

```bash
python -m unittest discover -s tests -q
python release.py

# 恢复最近保留的回滚镜像
python release.py --rollback

# 或指定已存在的镜像标签
python release.py --rollback tg-tgcollector:prev-实际时间戳
```

发布上传 `app/`、`tests/`、构建脚本，以及 `tests/` 口径护栏要读的仓库根工件（`config.example.yaml`、`docker-compose.yml`、`Dockerfile`、`requirements.txt`、`docs/*.md`），构建候选镜像后运行完整测试、配置解析及数据库副本迁移预检，然后备份当前镜像、切换服务、检查健康与页面。镜像里只有 `/app/app`，仓库根文件必须显式挂载才能让门禁与本地读到同一份内容（`tests/test_release_readiness.py` 钉住这条对应关系）。切换后验证失败会尝试恢复原镜像；数据库与原图不会随镜像回滚恢复。以命令退出状态和最终健康结果为准。

验收成功后同步服务器源码并删除本次发布暂存目录。脚本会生成带时间戳的发布和回滚镜像，切换成功后调用 `app/release_images.py --apply`（不带参数为 dry-run）自动保留最近 3 个 `release-*` 与 2 个 `prev-*`，保护正在运行的镜像与 `latest`，不强制删除、不做全局 prune；更早镜像需手动清理。失败暂存目录可能保留用于排障。

最近完整候选镜像验收：2026-11-26 `tg-tgcollector:release-20261126T021425`，Python 3.12，镜像门禁 `Ran 847 tests`（共收集 847，容器内跳过 1，通过 846；本地同一份代码为跳过 5、通过 842，差额是 posix/图形环境相关的条件跳过），切换后 `health=healthy`、`OOMKilled=false`、`RestartCount=0`，`/`、`/admin/login`、`/gallery`、`/healthz` 均 200。更早：2026-11-26 `release-20261126T012459`（`Ran 830`）；2026-09-28 180 项通过；2026-11-06 本地精简后 193 项通过（3 项 Windows 环境性跳过）。

镜像门禁与本地不一致时按两类排查：一是「仓库根工件没挂进镜像」（见上节），二是**本地被条件跳过的模块**——`tests/test_release_flow.py` 整类要求 `os.name == 'posix'`，Windows 上永远是跳过，改了 `release.sh` 只有镜像会真跑它（`release-20261126T020934` 就是因此红过一次）。单独核对那几行 shell 时可以直接跑片段，别指望本地全量。另外 `release.sh` 的 `model_check` 步骤没有 `--device /dev/dri`，它在验证容器里只会以 CPU 通过——**模型门禁不等于 GPU 门禁**，GPU 可用性要在运行中的容器里 `docker exec tgcollector python -c "from openvino import Core; print(Core().available_devices)"` 看。单独修改文档不需要重建生产镜像。

## 常见排障

| 现象 | 优先检查 |
| --- | --- |
| 页面能打开但不采集 | Telegram 授权、代理、频道启停/解析、限额及最近错误 |
| AI 队列不动 | 总开关、后台暂停状态、模型和向量是否匹配、重试时间 |
| AI 设置显示旧内容 | 后台保存是否成功、实际配置挂载、运行快照是否热更新 |
| OCR 停止或繁忙 | 超时任务是否仍运行、错误日志；不要反复提交全库任务 |
| 内存接近上限/重启 | `docker stats`、OOM 标记、模型组合、大图尺寸和 swap |
| 删除后图片再次出现 | 删除哈希记录、还原行为、是否恢复过旧数据库 |
| 发布后配置没变化 | 发布刻意保留服务器 Compose 和业务配置，需单独同步 |

```bash
docker logs --tail 200 tgcollector
curl -fsS http://127.0.0.1:58231/healthz
```

健康接口正常只表示检查项通过，不证明 Telegram 所有频道和每个 AI 模型都可用。分享日志前去除凭据、会话和私人内容。
