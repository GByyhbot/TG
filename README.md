# TG Image Ingestor

本项目负责 Telegram 图片采集、分类入库，提供密码保护的运行控制台、图库画廊、随机图片 API、标签与 AI 分类。图库接口支持 API Key 或管理会话鉴权。

文档入口见 [文档索引](docs/README.md)。系统边界、模块职责、数据流和发布方式见 [当前架构](docs/PROJECT_ARCHITECTURE_FULL_2026-09.md)，功能状态见 [功能清单与完善方案](docs/FEATURES_AND_ROADMAP.md)，当前交付状态见 [完善版交付记录](docs/FINAL_IMPROVEMENTS_2026-09-12.md)。

固定配置：

- SOCKS5：`192.168.31.96:7891`（以 `config.yaml` 为准）
- 宿主机图库目录：`/vol2/1000/TG图库`
- 容器图库目录：`/data/library`

## 核心功能

- Telegram 用户账号登录
- 指定多个频道
- 按频道分类入库
- 历史图片补采
- 新图片实时监听
- 图片尺寸过滤
- 图片文件大小过滤
- 超大图片像素保护
- 下载速率限制、随机延迟和失败重试
- SHA256 精确去重
- 低内存 pHash 相似图片去重
- SQLite 记录已处理消息
- 容器重启后不会重复采集同一消息
- 按频道保存历史补采游标，自动补齐停机期间的消息
- 失败消息自动重试，文件记录与处理状态使用单事务写入
- 运行状态仪表盘、分类统计、最近错误和容器健康检查
- 分类独立过滤规则，保存后自动热更新并补采新频道
- 测试通知、立即日报、重新解析频道和手动重试操作
- 同类错误通知自动冷却和合并，避免异常风暴刷屏
- 配置备份可在控制台二次确认后恢复
- 每日 SQLite 完整性检查、在线备份和轻量优化
- 图库画廊、收藏、标签、相册视图、搜索和高级筛选
- Chinese-CLIP 本地分类、关键词规则和可选视觉模型分类
- 新图先事务入库，AI 使用可重试的持久后处理队列，模型异常不阻塞采集
- 图库检测：相似图审核、文字广告 OCR 检测、7 天回收站与磁盘自动清理
- CSV/JSON 数据导出
- PWA、深浅主题、移动端布局和随机图片 API

## 图库检测

管理台导航中的“图库检测”（`/admin/junk`）集中提供相似图检测、磁盘自动清理和文字广告检测。点击“审核候选 / 回收站 →”进入 `/admin/similar`。原运行概览中的检测与清理表单已迁入此页。

详细操作、已保存配置的使用方式和回收站边界见 [图库检测使用说明](docs/LIBRARY_DETECTION_GUIDE.md)。

## 运行控制台

管理账号单独保存在 `.env.admin`。首次部署可复制示例后修改：

```bash
cp .env.admin.example .env.admin
```

```dotenv
# .env.admin
TG_ADMIN_USER=admin
TG_ADMIN_PASSWORD=请替换为至少12位的随机密码
```

端口绑定保存在 `.env`：

```dotenv
TG_WEBAPI_BIND=0.0.0.0
TG_WEBAPI_PORT=58231
```

> 管理控制台已与门户合并到同一个 Web API 端口，不再有独立管理端口；控制台入口在 `/admin`。

重新构建并创建容器：

```bash
docker compose up -d --build --force-recreate
```

然后访问：

```text
http://NAS的IP地址:58231/          # 统一门户
http://NAS的IP地址:58231/admin     # 管理控制台（登录后进入）
```

页面可查看 Telegram 连接、今日采集/重复/跳过/失败、最近入库、图库容量、磁盘空间、容器内存、数据库大小、后台任务、分类统计和最近错误，也可搜索、新增、删除、启停分类，修改显示名称、存储目录和频道来源。运行状态每 15 秒自动刷新；切到后台或编辑配置时暂停，失败时自动退避。内存达到容器上限的 80%/90%、磁盘剩余低于 15%/8% 时会显示警告/危险状态。页面支持深浅主题、移动端布局和未保存修改提醒。保存前会把旧配置备份到 `./data/config-backups/`，最多保留 10 份；保存成功后无需重启容器。控制台可恢复这些配置备份，恢复前会再次备份当前配置并要求二次确认。

每个分类还可以展开“分类独立规则”，单独设置最小宽高、文件大小、最大像素数、pHash、相似距离和历史补采量。留空时继承全局 `download` 配置。

健康检查地址为：

```text
http://NAS的IP地址:58231/healthz
```

该地址无需登录，但只返回健康状态，不包含频道、错误详情或其他敏感信息。管理登录连续失败 5 次后会限制该来源 15 分钟。

完整状态接口为 `/api/status`，需登录后访问；控制台的自动刷新使用该接口。

管理页使用美化登录页 + 签名 Cookie 会话（同时兼容 HTTP Basic Auth 供脚本/监控访问）。建议仅在可信局域网内开放。不要把端口映射到公网；公网使用时应在前面配置 HTTPS 反向代理。若只需本机访问，将 `TG_WEBAPI_BIND` 设置为 `127.0.0.1`。

`.env.admin` 已被 Git 和 Docker 构建上下文忽略，不会进入镜像；请像 `.env` 一样单独备份，不要提交到仓库。

## 1. 修改频道

首次部署可从安全示例创建实际配置：

```bash
cp config.example.yaml config.yaml
```

之后可以使用管理页面，或直接编辑：

```text
config.yaml
```

例如：

```yaml
channels:
  - name: 古风
    category: gufeng
    enabled: true
    sources:
      - "@example_channel"
    download:
      min_width: 800
      min_height: 800
      max_size_mb: 15
      history_limit: 300
      phash_enabled: true
```

最终保存：

```text
/vol2/1000/TG图库/gufeng/
```

## 2. 创建图库目录

```bash
mkdir -p "/vol2/1000/TG图库"
```

## 3. 构建

```bash
docker compose build
```

## 4. 首次 Telegram 授权

```bash
docker compose run --rm tgcollector python -m app.auth
```

授权也会走：

```text
socks5://192.168.31.96:7891
```

## 5. 启动

```bash
docker compose up -d
```

## 6. 查看日志

```bash
docker logs -f tgcollector
```

正常入库时会看到：

```text
已入库 [gufeng] gufeng/xxx.jpg (1440x2160)
```

## 7. 停止

```bash
docker compose down
```

## 数据位置

采集状态数据库：

```text
./data/collector.db
```

数据库自动备份（最多 7 份）：

```text
./data/db-backups/
```

Telegram Session：

```text
./data/sessions/
```

临时下载目录：

```text
./data/tmp/
```

实际图片：

```text
/vol2/1000/TG图库/
```

## 资源与安全

- `.env`、数据库、Telegram Session、临时文件和图库均已排除在 Git/Docker 构建上下文之外。
- `.env.admin`、`config.yaml` 和 `docker-compose.yml` 不进入发布包；生产镜像及服务器运行目录不保存测试源码。
- 容器日志默认最多保留 3 个 10 MB 文件，避免长期运行占满磁盘。
- Docker 每 30 秒执行一次健康检查；管理服务启用时会检查 SQLite 与图库目录。
- 管理控制台会先于 Telegram 连接启动；代理暂时不可用时会按 `runtime.connect_retry_seconds` 自动重试，不影响页面访问。
- `download.limit` 控制分钟、小时和每日下载量；设为 `0` 可关闭对应窗口。
- `max_size_mb` 与 `max_pixels` 限制单张图片的磁盘和解码内存占用。
- Telegram 元数据中已知文件大小时，超限图片会在下载前跳过。
- `notify.error_cooldown_seconds` 控制同类错误通知的冷却时间，默认 300 秒；期间重复错误会在下一条通知中汇总。
- `runtime.entity_cache_limit` 限制 Telethon 常驻实体缓存；顺序处理更新可避免突发消息创建大量并发任务。
- 容器限制 glibc 内存 arena，并降低 SQLite 页缓存和语句缓存，减少长期运行后的 RSS 膨胀。
- 图库索引根据 SQLite 聚合结果生成，不再周期性递归扫描全部图片目录。
- SQLite 每日执行 `quick_check`、WAL checkpoint、查询优化并保留最近 7 份在线备份；数据库中存在但磁盘已丢失的图片会转为待重试状态。以上行为可通过 `maintenance` 配置调整或关闭。
- `keep_original_filename: true` 会保留清理后的原始文件名，并追加消息 ID 与摘要以防冲突。
- 状态为 `error` 的消息不会永久跳过，会在下次历史补采时再次尝试。
- 管理页面缺少密码或密码少于 12 位时不会启动。
