# TG Image Ingestor

Telegram 图片采集与图库管理服务，提供历史补采、实时监听、去重、规则与 AI 标签、图库浏览、相似图审核和 OCR 文字广告检测。门户、管理台与图库使用同一个 FastAPI 服务。

文档核对日期：2026-11-06。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [架构说明](docs/ARCHITECTURE.md) | 模块职责、数据流、队列状态、并发和资源边界 |
| [运维手册](docs/OPERATIONS.md) | 部署、配置、AI 操作、备份、发布回滚与排障 |

## 核心能力

- 采集：多频道、历史游标、失败重试、分类独立过滤与下载限速。
- 去重：SHA256、pHash、dHash，以及已删除图片的哈希记录。
- 分类：关键词和 Chinese-CLIP 持久后处理队列，可选 NudeNet 融合；保留人工与规则标签来源。
- 图库：分页筛选、搜索、收藏（含批量收藏）、标签、缩略图、相册视图、筛选状态 URL 同步、lightbox 查看与随机图片 API。
- 审核：相似图候选、OCR 文字广告检测、回收站与磁盘清理。
- 运维：配置热更新、任务状态、通知、健康检查、SQLite 在线备份与发布回滚。

## 当前部署

| 项目 | 当前设置 |
| --- | --- |
| 服务器项目目录 | `/vol1/1000/TG` |
| 原图目录 | `/vol2/1000/TG图库`，容器内 `/data/library` |
| Web / Bot 代理 | 容器端口 `8090` / `8091`；宿主默认 `58231` / `59311` |
| 容器资源 | 内存上限 **1 GiB**，CPU 配额 **1 核**（2026-11-20 由 512 MiB 上调至 640 MiB 配合 OCR 迁移，2026-11-21 核显推理上线再调至 1 GiB；2026-11-21 机主将 CPU 由 3 核压制至 1 核 = 宿主 4 核的 25%） |
| 推理方式 | CLIP / NudeNet：OpenVINO 核显 GPU 优先，失败冷却 10 分钟自动重试、期间回退 onnxruntime CPU；OCR：onnxruntime CPU 子进程（2026-11-20 由 OpenVINO 迁出，峰值 510→362MB，检出质量一致） |
| GPU | 直通 `/dev/dri`（video/render 组）；镜像内置 compute-runtime 26.35.39758.10 + IGC 2.41.5，deb 可用 `scripts/fetch_gpu_debs.sh` 拉取校验；核显 CLIP 单张 ~140ms（CPU 650-950ms） |

Compose 未显式设置 swap 上限；mem_limit 上调后默认 MemorySwap = 2× mem_limit，额外 swap 余量以 Docker inspect 为准。CPU 配额与模型计算线程数不同，CLIP、OCR 各使用 2 个计算线程。

## 首次部署

以下命令在服务器项目目录执行。仅首次部署复制模板，已有安装保留实际配置与凭据。

```bash
cp .env.example .env
cp .env.admin.example .env.admin
cp config.example.yaml config.yaml
mkdir -p data "/vol2/1000/TG图库"
```

填写 Telegram API 配置、管理凭据、代理和频道。检查 Compose 中的宿主路径、端口与外部 Docker 网络 `net_default`；此网络需要预先存在，或按实际环境调整。文件挂载源 `tgbot-token.txt` 必须是实际文件；启用 Bot 代理时填入对应令牌。

```bash
docker compose config -q
docker compose build
docker compose run --rm tgcollector python -m app.auth
docker compose up -d
```

授权通过 `config.yaml` 中的代理配置连接 Telegram。已运行的环境更新使用[受控发布流程](docs/OPERATIONS.md#发布与回滚)。

## 页面入口

以宿主 Web 端口 `58231` 为例：

| 路径 | 用途 |
| --- | --- |
| `/` | 门户 |
| `/admin` | 管理控制台 |
| `/gallery` | 图库 |
| `/admin/junk` | 图库检测 |
| `/admin/similar` | 相似候选与回收站 |
| `/healthz` | 无需登录的精简健康状态 |
| `/api/status` | 需管理鉴权的完整运行状态 |

实际可访问地址由 `.env` 的绑定地址和端口决定。示例绑定 `127.0.0.1`；需要局域网访问时调整 `TG_WEBAPI_BIND`。管理密码至少 12 位，使用签名 Cookie 会话，也兼容 HTTP Basic Auth。API Key 只用于读取，图片与缩略图使用有时效的签名链接。

## 验证与维护

```bash
python -m unittest discover -s tests -q
docker logs --tail 100 tgcollector
docker inspect -f '{{.State.Health.Status}}' tgcollector
```

最近一次完整候选镜像验证为 **180 项测试通过**（2026-09-28，Python 3.12）；2026-11-06 全面精简后本地 193 项，2026-11-08 UI/逻辑/性能优化后 197 项，2026-11-21 GPU 上线与性能优化后 **213 项测试通过**（3 项 Windows 环境性跳过），并以实际测试输出为准。512 MiB 隔离容器已通过真实 CLIP 单张推理，但不代表所有模型和任务组合都能在该额度内运行。

真实配置、密码、令牌、Telegram Session、数据库、模型和原图不提交到 Git。文档不保存凭据；维护和发布保留现有密码。
