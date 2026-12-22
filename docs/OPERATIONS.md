# 运维与配置手册

核对日期：2026-11-30。项目入口见 [README](../README.md)，实现逻辑见[架构说明](ARCHITECTURE.md)。服务器命令默认在 `/vol1/1000/TG` 执行；`release.py` 在本地项目目录执行。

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

镜像门禁跑在候选镜像里（`release.sh` 的 `docker run … python -m unittest discover -s tests -q`），所以 `tests/` 只能用镜像装得下的依赖：`requirements.txt` 未 pin 的包（如 `httpx`）在本地全绿也会在镜像里 `ModuleNotFoundError`。同理，核对依赖行为要以 pin 的版本为准，不能拿本机 site-packages 当依据。护栏 `tests/test_release_readiness.py` 会把这两条钉住。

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

当前 Compose 使用 `mem_limit: 1g`（2026-11-20 由 512m 上调至 640m 配合 OCR 迁移，2026-11-21 核显推理上线再调至 1g）、`memswap_limit: 2g`、`pids_limit: 256`、`cpus: 1`（2026-11-21 由 3 核压制，= 宿主 4 核的 25%，线上经 `docker update` 热生效）、`stop_grace_period: 30s`、只读根文件系统、`user: "1000:1000"`、`cap_drop: [ALL]`、160 MiB `/tmp` tmpfs，并直通 `/dev/dri/renderD128` 与 `/dev/dri/card0`（宿主组 44/105）供核显推理。

这三个数字来自 2026-11-26 在 NAS 上的实测，不是估算（内核 6.18.18 + cgroup v2 直接暴露高水位计数，比采样可靠）：

- `memswap_limit: 2g`——物理内存限制不等于 RAM 加 swap 的总限制：不设 `memswap_limit` 时 Docker 默认 `MemorySwap = 2× mem_limit`。实测一次批量分类会把 `memory.max` 顶满 1 GiB 并把约 398 MiB 溢进 swap（`memory.swap.peak`），因此把 memswap 收成与 mem 相等（等价于禁用 swap）会让 CLIP 在模型加载阶段就被杀：隔离容器 `--memory 1g --memory-swap 1g` 实测退出码 137。这里显式写出 2g，是把原先依赖的隐式默认钉成声明，而不是收紧。
- `pids_limit: 256`——容器内无 `ps`，线程数只能读 `pids.current`/`pids.peak`。实测单进程 GPU 推理叠加 32 路并发解码的峰值为 `pids.peak=52`，空闲服务约 20；256 留了近 5 倍余量。它确实还拦得住失控：容器内一次性起 400 个并发子进程时只放出 236 个，其余抛 `BlockingIOError [Errno 11]`。
- `stop_grace_period: 30s`——用一个故意忽略 `SIGTERM` 的容器对比实测：配 `30s` 时 `docker stop` 耗时约 30 秒，不配时约 10 秒（Docker 默认），两者最后都在超时点被 `SIGKILL` 收走（退出码 137）。注意 Docker 28.5.2 的 `docker inspect` 已不再导出这个字段（Go 模板报 `map has no entry`），只能靠 Compose 声明和实测行为确认，写不出回读断言。

实际停机行为（2026-11-26 同一容器实测的历史基线）：`docker compose stop` 只用掉 0.643s，退出码 143——即 SIGTERM 的默认处置。原因是应用侧无人接信号：compose 第 20 行 `init: true` 让 docker-init 占住 PID 1 并把 SIGTERM 转发给主进程，而 python 主线程对该信号仍是 `SIG_DFL`，于是当场死亡，在途推理/备份没有任何收尾机会，30s 宽限期是"用不满的上限"。

批次 7 第 1 项已补上优雅停机处理器（状态机在 `app/shutdown.py`，接线在 `app/main.py:main`），顺序为：置位闸门（停止接受新的后台任务，排队中的 heavy 任务在取锁前后各查一次并标记 `cancelled`）→ 取消具名任务 → 停 admin 服务 → 等在途重任务释放 `HEAVY_TASK_LOCK`（预算 `DRAIN_SECONDS = 12s`，护栏钉住 `12×2 < stop_grace_period`）→ 取消常驻/动态任务 → `CLIENT.disconnect()` → `await asyncio.to_thread(DB.checkpoint, "TRUNCATE")` → `DB.close()` → 退出码 0。护栏 `tests/test_graceful_shutdown.py` 14 项，其中包含一次真信号端到端：子进程内装好处理器、起一个 1.5s 的重任务、发 SIGTERM，断言 `heavy-finished`、`primary-released`、`drain:idle` 与退出码 0；另有 5/5 变异核对（把接线改回旧写法逐条判红）。中断安全仍有 WAL + fsync + `.partial`/`os.replace` 兜底——闸门只保证"能收尾"，不保证"必须收尾"（预算超时即继续停机，下次启动由 M-03 的 `interrupted` 标记兜住）。

**NAS 侧尚未复验**：真实 `docker compose stop` 的耗时与退出码要在下次发布/recreate 后才能回写（重启线上容器需单独授权），本段记录的 0.643s/143 是加固前的实测基线，不要当当前值引用。

`cap_drop: [ALL]` 与 `user:` 有一个镜像侧前提：stage 里的源码经 SFTP+ZFS 落盘后模式位是 `000`，`COPY` 只带模式位不带 ACL，所以镜像内 `/app/app/*.py` 原本全是 `----------`。root 时代靠 `CAP_DAC_OVERRIDE` 读得通，收紧后会在 import 阶段直接 `PermissionError`（实测带/不带其他能力都失败，与 GPU 驱动无关）。Dockerfile 因此在 `COPY app` 之后补了一层 `chmod -R a+rX,u+w /app/app /app/requirements.txt`，`tests/test_container_hardening.py` 把「收紧权限 ⇒ 代码树可读且 chmod 在 COPY 之后」钉成护栏。

非 root 的可行性同样以实测写为准，不看模式位：uid 1000 + `CapEff=0000000000000000` 下，`/data` 的全部写点（`tmp`/`thumbs`/`sessions`/`ov_cache`/`recycle-bin`/`config-backups`/`db-backups`/`static`/`library`）、`collector.db` 读写、`tgcollector.session` 打开、`/app/config` 的临时文件 + `os.replace` 原子替换、OpenVINO `available_devices=['CPU','GPU']` 与一次真实 CLIP 推理全部通过。NAS 上这些数据目录的 `ls -ld` 显示 `d---------`，但 ZFS ACL 已授予 uid 1000，模式位是假信号——因此**不需要批量 chown**，也不要用 `os.access`/模式位判断非 root 是否可行。`HOME` 固定在构建期预置的 `/home/tgapp`（根文件系统只读，运行期写不了 HOME），OpenVINO 的 JIT 缓存仍在 `/data/ov_cache`，由 `TG_DATA_DIR` 推出，与 HOME 无关。

`/images`、`X-API-Key` 之类的读权限不受影响：图库是 bind 挂载，读取走 ACL，uid 1000 与原先的 root 在同一批可访问集合内。

代码注释里的容器内存额度以本节为准（L-13）：写当前值就跟着 `mem_limit` 改，写历史实测必须标成历史，否则容量评估（例如 M-18 的 OOM 推算）会按早已作废的 512/640 MiB 计算。常驻模型的实测峰值：视觉会话约 345 MiB、文本编码器约 408 MiB（两者同时常驻有 OOM 风险，分类空闲 300 秒后整体卸载），OCR 子进程用 onnxruntime 时峰值约 362 MiB；这些数字来自特定测试条件，改额度时按上面的口径重新实测，不要直接抄用。`PRAGMA mmap_size` 保持默认关闭——库文件在 SMB 挂载上，mmap 遇网络中断以 SIGBUS 直接打死进程。

发布校验容器的内存（`release.sh` 的 `VALIDATE_MEM`）是独立参数，与线上 `mem_limit` 不同口径：门禁测试套件的 Python 进程 RSS 实测约 500–520 MiB，贴着限额会被 cgroup OOM 杀掉（表现为退出码 137 中断发布），所以校验侧单独放宽到 768 MiB 且不给 swap；这条只影响验证环境，运行时的 1g + 2g 仍由 Compose 强制。`model_check` 的匿名内存高水位实测 453–507 MiB（含自留的 64 MiB reserve），768 MiB 够用——余量口径见「发布与回滚」节：看 anon，别看 `memory.peak`。同一个 768 MiB 也是 `model_check` 不直通核显的原因（GPU 无缓存 JIT 编译峰值 1,953 MiB，见「发布与回滚」节的 model_check 口径）。

读取密钥的传递方式（L-14）：`X-API-Key` 请求头优先，查询串 `?key=` 只为 `<img src>` 这类带不上请求头的场景与既有外链保留；查询串会进 uvicorn/反向代理访问日志和浏览器历史，新接口不要再把密钥做成 Query 参数（`tests/test_comments_and_api_key.py` 钉住现有清单）。对外分享优先用已实现的短期签名媒体链接（`sig` + `expires`，15 分钟内有效），而不是公开 `api_key` 本身。写操作只认管理会话 Cookie，并额外要求同源与 `X-Requested-With`。

Bot 代理端口（容器 8091）的访问密钥只走 `X-TG-Proxy-Key` 请求头，查询串 `?proxy_key=` 已取消（`tests/test_botproxy_auth.py`）。`botproxy.auth_token` 缺失或为空时代理直接回 `503`——fail-closed，避免「忘填密钥」在局域网里变成一个谁都能用的 `api.telegram.org` 跳板。确实要在可信网段无鉴权跑，就显式写 `botproxy.auth_enabled: false`，此时日志会留一条 WARN。密钥也可以只放在容器环境变量 `TG_BOTPROXY_AUTH` 里。改完 `auth_token` 下一次请求即生效（配置读取按文件签名缓存，没有 TTL 窗口）。

管理台写操作的 CSRF 令牌由当前会话凭据派生（M-09，`tests/test_csrf_session_bound.py`），不再是进程内所有页面共用的同一个字符串：重新登录、会话过期或容器重启都会换令牌，泄露出去的旧令牌不能再发写请求。服务端仍不保存 session→token 表，因此无需清理任务。页面上出现「页面已过期，请刷新后重试」通常就是会话换了，刷新页面重新取令牌即可，不需要动配置。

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

GPU 已于 2026-11-21 上线：Compose 直通 `/dev/dri`，镜像内置 compute-runtime 26.35.39758.10 + IGC 2.41.5（宿主自带 26.27 在容器内设备枚举段错误，升级后解决，见 openvino#38101；deb 缺失时用 `scripts/fetch_gpu_debs.sh` 按 sha256 清单拉取）。CLIP / NudeNet 推理默认核显 GPU，失败进入 10 分钟冷却后自动重试，冷却期回退 onnxruntime CPU（管理台 AI 队列卡片显示当前推理后端）；JIT 编译缓存在持久卷 `/data/ov_cache`（实测约 201 MB，重启不失效）。历史记录：2026-09-28 宿主驱动 26.27 下原始 CLIP、FP16 与微型 ReLU 模型均报 GPU 编译错误。OCR 仍为 CPU 子进程（2026-11-20 由 OpenVINO 迁出，内存余量考虑）。2026-11-28 起的运行期口径（REFACTOR_AND_GPU_PLAN.md Phase 1）：冷却按模型文件隔离——单个模型编译失败只冷却它自己 600 秒，不影响其它模型继续走 GPU；只有设备级故障（Core 创建失败、available_devices 无 GPU）才全模型冷却并重建 Core。NEO/IGC 编译缓存经 `NEO_CACHE_DIR=/data/ov_cache/neo`、`XDG_CACHE_HOME=/data/ov_cache/xdg` 指到持久卷，目录不可写时进程内自动降级 /tmp，缓存问题不再升级成 GPU 故障；管理台概览卡的「推理设备」三态显示（ov-gpu 带型号 / 空闲待机「核显 GPU 就绪」/ 回退计数），回退或冷却期提供「重新探测 GPU」按钮（`POST /admin/gpu/retry`：清冷却 + 重建 Core + 立即重探，鉴权 + CSRF + 同源校验），AI 分类页展示各模型实时后端（`status.inference_models`）。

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

发布上传 `app/`、`tests/`、构建脚本，以及 `tests/` 口径护栏要读的仓库根工件（`config.example.yaml`、`docker-compose.yml`、`Dockerfile`、`requirements.txt`、`docs/*.md`），构建候选镜像后运行完整测试、配置解析及数据库副本迁移预检，然后备份当前镜像、切换服务、检查健康与页面。镜像里只有 `/app/app`，仓库根文件必须显式挂载才能让门禁与本地读到同一份内容（`tests/test_release_readiness.py` 钉住这条对应关系）。切换后验证失败会尝试恢复原镜像；数据库与原图不会随镜像回滚恢复。`release.py` 的退出码不可信，必须读取日志正文中的 validate/switch 结果、候选镜像 ID 与最终健康状态，不能只看命令是否返回 0。

验收成功后同步服务器源码并删除本次发布暂存目录。脚本会生成带时间戳的发布和回滚镜像，切换成功后调用 `app/release_images.py --apply`（不带参数为 dry-run）自动保留最近 3 个 `release-*` 与 2 个 `prev-*`，保护正在运行的镜像与 `latest`，不强制删除、不做全局 prune；更早镜像需手动清理。失败暂存目录可能保留用于排障。

最近完整候选镜像验收：2026-11-29 `tg-tgcollector:release-20261129T061534`（靛夜 2.0 UI 布局重构 R1-R4：管理台分组侧边栏外壳、图库沉浸式吸顶与灯箱手势、门户 Bento 与概览三层 KPI、相似对比台/回收站/双登录统一，及复审修补 8 项与灯箱加载态勘误）。候选门禁独立收集 1128 项，全量输出 `Ran 1128 tests in 44.387s` / `OK (skipped=2)`；`model_check` 四个 stage 全 `state: ok`（anon 210-529 MiB，cgroup 峰值 805 MiB，`oom=0`），`model_check devices: CPU,GPU`，DB 预检 `restore_drill: passed`（`images=15591`、`processed=26075`）。切换后 `health=healthy`、`user=1000:1000`、`OOMKilled=false`、`RestartCount=0`；线上抽查：`/`、`/gallery`、`/tg/login` 三公开页维持严格 CSP（`script-src 'self'`），`/gallery.css`、`/gallery.js`、`/review.css`、`/admin.css` 均 200 + `immutable` + `gzip`，图库页含新吸顶簇与灯箱结构（`gallery-sticky-secondary` / `lightbox-top`）、门户含访客登录 CTA；启动日志无错误行。旧镜像按保留策略清理 `release-20261126T105401` 与 `prev-20261127T022904`。GitHub CI 于 `7c820ee..4798e57` 推送时同步执行。
最近完整候选镜像验收：2026-11-28 `tg-tgcollector:release-20261128T154434`（三阶段实施：Phase 1 运行期 GPU 修复 + Phase 2 前端资产外移与全站严格 CSP + Phase 3 管理台拆层与 GPU 诊断 UI；含复审修补与 320n GPU 排除）。发布前 §6.1 现场采样发现 **320n.onnx（NudeNet，输入全动态 [batch,3,height,width]）在 OpenVINO GPU 上 compile 能过、run 期必炸**（"to_shape was called on a dynamic shape"）——生产 `inference_device: gpu` 下其失败被 `_detect_nude` 静默吞掉，融合标签自 2026-11-21 起静默失效；同机实测 OpenVINO CPU 318ms OK、onnxruntime CPU 169ms OK，故以 `_GPU_EXCLUDED_MODELS` 让 320n 固定走 onnxruntime CPU（CLIP 双模型 GPU 保持，生产已验证）。候选门禁独立收集 1101 项，全量输出 `Ran 1101 tests in 43.069s` / `OK (skipped=2)`；`model_check` 四个 stage 全 `state: ok`（anon 210-529 MiB，cgroup 峰值 805 MiB，`oom=0`），`model_check devices: CPU,GPU`，DB 预检 `restore_drill: passed`（`images=15525`、`processed=26007`）。切换后 `health=healthy`、`user=1000:1000`、`OOMKilled=false`、`RestartCount=0`；容器内 `NEO_CACHE_DIR=/data/ov_cache/neo`、`XDG_CACHE_HOME=/data/ov_cache/xdg` 已随 Compose 生效，`probe_gpu_status(force=True)` 返回 `['CPU','GPU']` + `Intel(R) UHD Graphics (iGPU)`，加载 CLIP 后 `backend_info().models` 登记 `cn_clip_visual.onnx: ov-gpu`、加载 NudeNet 后登记 `320n.onnx: ort-cpu`（排除名单生效）。`/`、`/gallery`、`/tg/login` 三个公开页线上实测携带严格 CSP（`script-src 'self'` + `frame-ancestors 'none'`，Phase 2 新增）；`/admin/login`、`/healthz` 维持管理台 CSP 与 no-store；`/tokens.css`、`/gallery.css`、`/gallery.js`、`/tg-login.js`、`/admin.css`、`/review.css` 均 200 + `immutable` + `gzip`。发布同时把线上 `docker-compose.yml` 的 environment 补齐三个缓存变量（备份 `docker-compose.yml.bak-gpu-cache-20261128-234412`，`compose config -q` 验证）。旧镜像按保留策略清理 `release-20261126T091715` 与 `prev-20261126T105401`。真实 `docker compose stop` 的耗时与退出码本轮仍未复验（需要单独授权重启）。
最近完整候选镜像验收：2026-11-26 `tg-tgcollector:release-20261126T091715`（CSP 收紧、依赖 CVE pin 升级、测试隔离与 anon 内存口径）。候选门禁独立收集 1041 项，全量输出 `Ran 1041 tests in 42.777s` / `OK (skipped=1)`，失败 0，不另行推算通过数；`model_check` 四个 stage 全 `state: ok`，`model_check devices: CPU,GPU`，DB 预检 `restore_drill: passed`（`images=15436`、`processed=25913`）。切换后镜像 ID `sha256:f1876c39584d24b4b0775c8a15e8fb6def31c7c229bd5282e41eccf04e8b19e5` 与候选一致，`health=healthy`、`RestartCount=0`、`OOMKilled=false`、`user=1000:1000`；容器内 FastAPI 0.165.0 / Starlette 1.10.0 / aiohttp 3.14.5 / Pillow 13.0.0，OpenVINO 设备 `['CPU','GPU']`，`/`、`/admin/login`、`/gallery`、`/healthz`、`/trash.js` 均 200；线上登录页 CSP 实测含 `script-src 'self';`，`/admin.css` 与 `/trash.js` 的 gzip 请求均返回 `Content-Encoding: gzip`。真实 `docker compose stop` 的耗时与退出码本轮仍未复验（需要单独授权重启）。候选镜像完整 `pip-audit` 已用 OSV 服务补审通过，结果见「持续集成」节。

权限侧的回滚分两层，先确认属于哪一层再动手。镜像层（非 root 的代码树读不到、uid 1000 写点报错）用 `python release.py --rollback` 回到上一个 `prev-*` 镜像即可，那批镜像仍是 root + 默认能力。Compose 层（`cap_drop: [ALL]`、`pids_limit`、`memswap_limit`、`stop_grace_period`、`user:`）不在发布同步范围内——发布只同步 `app/`、`Dockerfile`、`requirements.txt`，线上 Compose 改动要单独编辑并先留 `.bak`，回滚就是把那几行删掉后 `docker compose up -d --no-build --force-recreate tgcollector`，不需要重新构建镜像。反过来，`cap_drop`/`user` 配在新镜像还没上线时会让服务起不来（老镜像的代码树是 `000`），所以这两层必须按「先镜像、后 Compose」的顺序推进，回滚则相反。

最近完整候选镜像验收：2026-11-26 `tg-tgcollector:release-20261126T073922`（T-04 模块迁移 + 发布门禁退回 CPU 口径），镜像门禁 `Ran 1037 tests in 41.656s` + `OK (skipped=1)`（共收集 1037、容器内跳过 1、通过 1036；本地同一份代码为共收集 1037、跳过 5、通过 1032，差额是 posix/图形环境相关的条件跳过），`model_check` 四个 stage 全 `state: ok`、`model_check devices: CPU,GPU`、DB 预检 `restore_drill: passed`（`images=15413`、`processed=25890`）；切换后 `docker inspect` 的镜像 ID = `sha256:79d9a9c29573c34f3ccba8d2e396e257789daa051f14568c43d7dc221484553d`（与 `docker image inspect release-20261126T073922` 一致）、`health=healthy`、`user=1000:1000`、`RestartCount=0`、`OOMKilled=false`，容器内 `available_devices=['CPU','GPU']`，`/`、`/admin/login`、`/gallery`、`/healthz` 均 200。`docker compose stop` 的真实耗时与退出码**本轮仍未复验**（SIGTERM 处理器上线后的停机需要单独授权重启）。上一次：2026-11-26 `tg-tgcollector:release-20261126T034103`（O-01/O-02 容器加固），镜像门禁 `Ran 948 tests`（共收集 948，容器内跳过 1，通过 947；本地同一份代码为共收集 948、跳过 5、通过 943，差额是 posix/图形环境相关的条件跳过），切换后 `user=1000:1000`、`CapEff=0000000000000000`、`NoNewPrivs=1`、`pids.max=256`、`memory.max=1073741824` 且 `memory.swap.max=1073741824`（合计 2 GiB）、`health=healthy`、`OOMKilled=false`、`RestartCount=0`，容器内 `available_devices=['CPU','GPU']`，`/`、`/admin/login`、`/gallery`、`/healthz` 均 200。停机实测：`docker compose stop` 0.643s、退出码 143（SIGTERM 默认处置，应用没有优雅停机处理器，30s 宽限期目前用不满），`--force-recreate` 全程 1.006s。更早：2026-11-26 `release-20261126T021425`（`Ran 847`，共收集 847、跳过 1、通过 846）；2026-11-26 `release-20261126T012459`（`Ran 830`）；2026-09-28 180 项通过；2026-11-06 本地精简后 193 项通过（3 项 Windows 环境性跳过）。

镜像门禁与本地不一致时按两类排查：一是「仓库根工件没挂进镜像」（见上节），二是**本地被条件跳过的模块**——`tests/test_release_flow.py` 整类要求 `os.name == 'posix'`，Windows 上永远是跳过，改了 `release.sh` 只有镜像会真跑它（`release-20261126T020934` 就是因此红过一次）。单独核对那几行 shell 时可以直接跑片段，别指望本地全量。

`model_check` 步骤**刻意只跑 CPU 口径**（2026-11-26 实测后定的边界，别再往这条命令上加 `--device`）：给门禁容器直通 `/dev/dri` 会让发布必挂——判据是**匿名内存高水位**，带设备、不挂 JIT 缓存卷时 `memory.stat` 的 anon 峰值 = 783 MiB（821,166,080 B），已经超过 `VALIDATE_MEM=768 MiB` 且不给 swap，容器直接被 OOM 杀掉（真实发布里连两次 exit 137，隔离复现 rc=137）。宿主总共 7.5 GiB、发布时可用约 3.6 GiB，不值得为一次纯数值验证把验证容器抬到 1 GiB 以上。CPU 口径的 anon 峰值只有 453–507 MiB（含它自留的 64 MiB `reserve`），768 MiB 有约 250 MiB 真实余量。

**量这一步的余量只能看 anon 高水位，不能看 `memory.peak`**：`model_check` 每个成功 stage 现在分别输出 `memory_bytes`（当前进程口径）、`anon_bytes`（cgroup 匿名内存）与 `cgroup_peak_bytes`（含可回收页缓存的高水位），三项不得混用。768 MiB 下 `memory.peak` 正好等于限额（805,306,368 B）、`memory_events.max` 累计撞顶 2,107–3,957 次，看着像「贴顶危险」，但同一时刻 `oom=0`、`oom_kill=0`、768/1024/1536 MiB 三档复跑全 rc=0——peak 里大半是读模型文件产生的**可回收页缓存**，限额越小它越会被挤到顶（1,024 MiB 档同样顶满、`max=2,090`；1,536 MiB 档才不再撞顶）。复测脚本 `.zwork/probe_gate_mem.py`（限额扫描）与 `.zwork/probe_gate_mem_anon.py`（进程存活期内每秒采 anon/current/peak）。GPU 的信号改由紧跟其后的**设备探针**给出：宿主存在 `/dev/dri/renderD128` 时带 `--device /dev/dri/renderD128 --device /dev/dri/card0 --group-add 44 --group-add 105 -e HOME=/tmp` 跑一次 `openvino.Core().available_devices`，结果打进日志（`model_check devices: CPU,GPU`）。探针不吃内存限额、失败也不中断发布（驱动故障应单独排障，而不是卡死一次代码发布），但**必须留痕**——没有这行日志就退回「CPU 通过 = 一切正常」的误读；宿主没有 `/dev/dri` 时 flags 是空数组，探针照常用 CPU 结束（日志写 `model_check devices: CPU`），`probe failed: …` 只在 `docker run` 非零退出时出现。`tests/test_release_readiness.ReleaseShellHygieneTests` 把「model_check 那条命令里不许出现 GPU_FLAGS、探针必须带展开与留痕、探针失败不得阻断」钉成护栏（改坏 shell 会让它红，已做变异核对）。探针不等于生产 GPU 门禁：GPU 数值的权威场所仍是运行中的容器，核对口径不变：`docker exec tgcollector python -c "from openvino import Core; print(Core().available_devices)"`。单独修改文档不需要重建生产镜像。

## 持续集成

`.github/workflows/ci.yml`（2026-11-26 新增，批次 7 · T-09）跑独立作业：`lint`（ruff）、`tests`（全量 unittest；2026-12-22 Vue 化后先 `npm --prefix frontend ci && npm --prefix frontend run build` 生成 `dist/`，公开页守卫要读它）、`frontend`（`npm run typecheck` + `lint` + `lint:css` + `vitest` + `build`，末尾跑 `check-dist.mjs` 扫产物）、`audit`（`pip-audit -r requirements.txt`）。作业彼此独立，所以 CVE 红不会把用例红盖掉，反之亦然。触发条件是 push/PR 到 `main`、手动触发，以及每周一 18:30 UTC 的定时——依赖全是 pin 版本，不提交就永远不会重跑，而 CVE 是新增的。`permissions: contents: read`：CI 不部署、不持有任何凭据，发布仍然是 `release.py` + `.env.deploy` 那条一次性授权链路。

CI **不构建生产镜像**，也构建不出来：`vendor/gpu/*.deb` 不入库（见 `.gitignore`），构建上下文缺 GPU 驱动层。它的定位是补发布门禁覆盖不到的三段——① `release.sh` 的镜像门禁要在 NAS 上真跑一次构建才有结果，CI 在 push 时跑同一句 `python -m unittest discover -s tests`；② Windows 本地永远跳过 `tests/test_release_flow.py`（整类要求 `os.name == 'posix'`），Linux runner 会让它真跑；③ lint 与 CVE 核对此前从未在任何自动化里出现过。`tests` 作业的 Python 由一条断言钉住与 `Dockerfile` 的 `FROM python:3.12-slim` 同口径，apt 装的是镜像同一批运行时库（opencv 缺 `libgl`/`libxcb` 时 import 就炸，这类失败在 Windows 上根本不会出现）。

收集数下限有**两处落点、一份常量**：`tests/test_ci_collection_floor.py` 的 `MIN_COLLECTED = 950`，既作为套件里的用例跑（覆盖本地全量与候选镜像门禁），也作为独立进程跑（CI 的 `python tests/test_ci_collection_floor.py`，退出码非 0 即红）。理由是 `unittest discover` 在一个用例都没收集到时输出 `Ran 0 tests` 并返回 0——只看套件自身的断言会在 discover 坏掉的那一刻连同用例一起消失，只有套件之外的检查能报「收集为 0」。最新实测：2026-11-29 靛夜 2.0 R1-R4 候选门禁独立收集 1128 项，全量输出 `Ran 1128 tests in 44.387s` / `OK (skipped=2)`（发布回写见上节）。历史 2026-11-26 输出为 Linux CI 独立进程「共收集 1041 项 / 导入失败 0」与全量 `Ran 1041 tests in 38.678s` / `OK`。不同环境输出分开记录，不合并或推算通过数。

lint 用仓库根的 `ruff.toml`，只门禁 `F`（pyflakes）+ `E9`（语法）。画像（ruff 0.17.6，2026-11-26）：全规则 2073 项，其中 `E501` 1959 项（按 `line-length = 120` 仍剩 443 项）、`F401` 16、`F841` 3、`F811` 1、`F821` 0。那 20 项 F 已在本轮清零，所以这条门禁**从第一天就是绿的**，它拦的是新引入的，不是早就在的；行长与风格类规则留待单独一轮，否则会把几个批次的安全改动混进同一个 diff。

`audit` 作业**本机跑不了完整清单**，依据是实测而不是猜测：Windows + Python 3.14 下 `pip-audit -r requirements.txt` 先撞 `RuntimeError: uvloop does not support Windows at the moment`，把 uvloop 剔出清单后又撞 `onnxruntime==1.20.1` 对 3.14 无解（可选版本从 1.24.1 起）。Linux + 3.12 与生产镜像同口径，能解析完整 requirements。提交 `62a7121` 的 CI run `45790080319` 已完整通过，`audit` 作业输出 `No known vulnerabilities found`；同轮 `tests` 作业 `Ran 1041 tests / OK`，`lint` 与前端竞态作业也通过。Windows 可安装子集的干净结果只作补充，不能冒充完整 Linux 证据。

候选镜像另做过一次完整清单补审计（2026-11-26，`pip-audit==2.10.1`、Python 3.12）：默认 `bridge` 网络到 `pypi.org` 不可达，改用宿主网络后 PyPI 漏洞数据读取仍超时，因此最终用 `--vulnerability-service osv --timeout 30 -r /app/requirements.txt`，退出码 0 且输出 `No known vulnerabilities found`。工具安装在一次性容器的 `/tmp`，未写入生产镜像或服务器源码。

## 传输压缩

文本响应走 gzip，图片/视频/缩略图**一个字节都不动**，由 `app/http_compress.py` 的自写白名单中间件负责（`app/webapi.py` 里 `http_compress.install(web_app)` 接线）。不用 `starlette.middleware.gzip.GZipMiddleware`：本轮撤回时实测的旧 pin `fastapi==0.115.12` → starlette 0.46.2 的 `DEFAULT_EXCLUDED_CONTENT_TYPES` 只有 `("text/event-stream",)` 且构造参数不接受排除表，同 pin 环境实测会把 2,252,466 字节的 JPEG 压成 2,247,292 字节（省 0.23%）而该请求耗时从 52ms 涨到 145ms。判定表只在本模块的 `COMPRESSIBLE_PREFIXES` 里维护，`text/`·`application/json`·`application/javascript`·`image/svg+xml` 等命中，`text/event-stream` 显式排除（SSE 压了会攒在窗口里不到前端）。三个阈值：`MINIMUM_SIZE=1024`（以下不值得付 CPU）、`MAX_BUFFER=262144`（超过直接原样流出去，不让一个异常大的 JSON 顶到 swap）、`COMPRESS_LEVEL=6`（level 9 只多省 0.6 个百分点却慢约 40%）。压完变小才发 `Content-Encoding: gzip` 并改写 `Content-Length`、合并 `Vary: Accept-Encoding`；客户端 `Accept-Encoding` 不含 gzip（或 `gzip;q=0`）时原样返回。

现场核对一条响应有没有被压（PowerShell）：

```powershell
curl.exe -s -D - -o css.bin -H "Accept-Encoding: gzip" "$base/admin.css"
curl.exe -s -D - -o img.bin -H "Accept-Encoding: gzip" "$base/images/x/y.jpg?key=$key"
```

第一条应有 `content-encoding: gzip` 且 `content-length` 是压缩后的字节数；第二条**必须没有** `content-encoding`。`/images` 受 `protect_media` 鉴权，不带 `key`/签名会先拿到 403，那是鉴权而不是压缩。同一件事的自动化版本是 `python -m unittest tests.test_http_compress`（21 项，含真 HTTP 层）。

**换 starlette/fastapi 版本时要做的事**：`python -m unittest tests.test_release_readiness` 里的 `GZipDeferralTests` 会拦两件事——接线被换回 `GZipMiddleware`、或白名单被改成引用 `DEFAULT_EXCLUDED_CONTENT_TYPES`。真要验证行为随版本怎么变，本机不必装 docker：用 uv 现建一份与镜像同 pin 的环境即可（`uv venv --python 3.12 .zwork/venv-pin` 后逐条 `uv pip install --python .zwork/venv-pin/Scripts/python.exe "fastapi==0.165.0" "starlette==1.10.0" "uvicorn==0.34.2" …`；`-r requirements.txt` 整装在 Windows 会撞 `uvloop does not support Windows`）。两个坑记着：补 `numpy`（生产靠 onnxruntime 传递引入，`requirements.txt` 没有它）与 `tzdata`（Windows 没有系统 tz 数据库，Linux 镜像走 `/usr/share/zoneinfo` 所以不需要），否则会出现 3 项 TZ 断言假红 + 4 项导入失败。补齐后旧 pin 环境的历史全量结果为共收集 1020 / 通过 1015 / 跳过 5，不代表现行测试数。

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
| CI 红但本地全绿 | 先分辨是哪个作业：`tests` 红优先看 Linux-only 真跑的 `test_release_flow`（本地永远跳过）与缺系统运行库的 import；`lint` 红看 ruff 版本是否被改动（作业里 pin 死）；`audit` 红是新增 CVE，不是代码回归 |
| Bot 代理回 503 | `botproxy.auth_token` 是否为空（缺失即 fail-closed）；要无鉴权运行需显式 `auth_enabled: false` |
| Bot 代理回 401 | 请求是否带 `X-TG-Proxy-Key` 头——`?proxy_key=` 查询串已不再接受 |

```bash
docker logs --tail 200 tgcollector
curl -fsS http://127.0.0.1:58231/healthz
```

健康接口正常只表示检查项通过，不证明 Telegram 所有频道和每个 AI 模型都可用。分享日志前去除凭据、会话和私人内容。
