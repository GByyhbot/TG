# TG Image Ingestor

Telegram 图片采集与图库管理服务，提供历史补采、实时监听、去重、规则与 AI 标签、图库浏览、相似图审核和 OCR 文字广告检测。门户、管理台与图库使用同一个 FastAPI 服务。

文档核对日期：2026-11-30（批次 8 文档收尾；靛夜 2.0 UI 布局重构 R1-R4 已于 2026-11-29 上线）。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [架构说明](docs/ARCHITECTURE.md) | 模块职责、数据流、队列状态、并发和资源边界 |
| [重构实施指令](REFACTOR_AND_GPU_PLAN.md) | 三阶段（GPU 修复 / 前端外移 / 拆层）的目标与红线 |
| [运维手册](docs/OPERATIONS.md) | 部署、配置、AI 操作、备份、发布回滚与排障 |
| [改进方案与实施记录](IMPROVEMENT_PLAN.md) | 按批次的问题清单、决策与逐轮实施记录（§11-§32） |
| [共享组件清单](INVENTORY.md) | ui.css 组件采用/保留口径、admin.css 治理对拍、转义与传输记录 |
| [复核报告](docs/review/2026-11-24/) | 后端 / 前端 / 运维三份原始审计（含实施期复核更正） |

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
| 推理方式 | 统一运行时工厂：CLIP 优先 OpenVINO 核显 GPU，失败按模型隔离冷却 10 分钟后自动重试、期间回退 onnxruntime CPU；320n.onnx 在 GPU 排除名单中固定走 CPU；OCR：onnxruntime CPU 子进程（2026-11-20 由 OpenVINO 迁出，峰值 510→362MB，检出质量一致） |
| GPU | 直通 `/dev/dri`（video/render 组）；镜像内置 compute-runtime 26.35.39758.10 + IGC 2.41.5，deb 可用 `scripts/fetch_gpu_debs.sh` 拉取校验；核显 CLIP 单张 ~140ms（CPU 650-950ms） |

Compose 显式设置 `memswap_limit: 2g`，与 `mem_limit: 1g` 合计允许 2 GiB 内存加 swap；额外 swap 余量以 Docker inspect 为准。CPU 配额与模型计算线程数不同，CLIP、OCR 各使用 2 个计算线程。

## 首次部署

以下命令在服务器项目目录执行。仅首次部署复制模板，已有安装保留实际配置与凭据。

```bash
cp .env.example .env
cp .env.admin.example .env.admin
mkdir -p config data "/vol2/1000/TG图库"
cp config.example.yaml config/config.yaml
```

填写 Telegram API 配置、管理凭据、代理和频道。检查 Compose 中的宿主路径、端口与外部 Docker 网络 `net_default`；此网络需要预先存在，或按实际环境调整。文件挂载源 `tgbot-token.txt` 必须是实际文件；启用 Bot 代理时填入对应令牌。

```bash
docker compose config -q
docker compose build
docker compose run --rm tgcollector python -m app.auth
docker compose up -d
```

授权通过 `config/config.yaml` 中的代理配置连接 Telegram。已运行的环境更新使用[受控发布流程](docs/OPERATIONS.md#发布与回滚)。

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
python -m compileall app -q
(cd frontend && npm ci && npm run build && npm run test)   # 4 入口产物（末尾含 CSP 扫描）+ Vitest
(cd frontend && npm run typecheck && npm run lint)         # vue-tsc + ESLint
python -m unittest discover -s tests -q                    # 需先有 frontend/dist：公开页守卫直接读产物
docker logs --tail 100 tgcollector
docker inspect -f '{{.State.Health.Status}}' tgcollector
```

测试验证历史：2026-09-28 完整候选镜像 **180 项测试通过**（Python 3.12）；2026-11-06 全面精简后本地 193 项，2026-11-08 UI/逻辑/性能优化后 197 项，2026-11-21 GPU 上线与性能优化后 213 项，2026-11-24 批次 0 止血 + 令牌基座后本地 296 项，2026-11-25 批次 2 收尾（断点/层级/字号令牌化、主题统一、品牌一致性）后 320 项，同日批次 3 前半（无障碍语义、焦点陷阱、innerHTML 治理、`ui-http.js` 全站接入）后 **380 项测试通过**（共收集 383，3 项 Windows 环境性跳过），同日批次 3 补余项（瀑布流每帧一次重排、回收站分页、字段级错误、主导航单一来源）后 **460 项通过**（共收集 463，3 项 Windows 环境性跳过），2026-11-26 批次 4（ui.css 组件采用、admin.css 治理、内联脚本外移、插值转义、sw.js 外移）后 **587 项通过**（共收集 590，3 项 Windows 环境性跳过），同日发布前复核撤回 L14 传输压缩并去掉 `tests/` 对 `httpx` 的依赖后 **584 项通过**（共收集 587，3 项 Windows 环境性跳过），2026-11-26 批次 5（后端正确性与数据层：M 级条目 + L 级四条线，实施记录见 IMPROVEMENT_PLAN.md §17）后 **821 项通过**（共收集 824，3 项 Windows 环境性跳过），同日发布链路修复（候选镜像补挂仓库根工件，见 IMPROVEMENT_PLAN.md §18）后 **827 项通过**（共收集 830，3 项 Windows 环境性跳过），同日 H-04 配置改目录挂载（新增 `tests/test_config_mount.py` 15 项，见 §20）后 **842 项通过**（共收集 845，3 项 Windows 环境性跳过）；补上 `tests/test_release_flow.py` 的两种配置布局后仍为 **842 项通过**（共收集 847，5 项 Windows 环境性跳过：该模块整体需要 posix + bash），并以实际测试输出为准。2026-11-28 三阶段实施（REFACTOR_AND_GPU_PLAN.md：Phase 1 运行期 GPU 修复 + Phase 2 前端资产外移与全站严格 CSP + Phase 3 管理台视图拆层与 GPU 诊断 UI）后本地共收集 **1087 项**（5 项 Windows 环境性跳过）。2026-11-29 靛夜 2.0 R1-R4 上线候选镜像独立收集 **1128 项**，输出 `Ran 1128 tests in 44.387s` / `OK (skipped=2)`。2026-12-22 前端 Vue 3 + Vite 全量迁移（批次 2：控制台 9 页 + 控制台登录 + TG 登录）后本地共收集 **1142 项**（`OK (skipped=5)`），前端 vitest 88 项通过（新增 20 项控制台单测），`npm run build` 4 入口产物检查通过。512 MiB 隔离容器已通过真实 CLIP 单张推理，但不代表所有模型和任务组合都能在该额度内运行。

真实配置、密码、令牌、Telegram Session、数据库、模型和原图不提交到 Git。文档不保存凭据；维护和发布保留现有密码。
