# 运维与配置手册

本文只记录当前版本的配置、日常操作和验证边界。系统模块及数据流见[架构说明](ARCHITECTURE.md)。

## 配置边界

- `.env`：Telegram API、端口及登录代理等部署环境变量。
- `.env.admin`：管理账号及 Redis 连接，仅保存在部署主机。
- `config.yaml`：频道、过滤、AI、通知和维护参数，管理后台保存或外部原子替换后热更新；无效修改会被拒绝并继续使用上一份有效配置。
- `config.example.yaml`、`.env.example`、`.env.admin.example`：可提交的安全模板。

实际配置、密码、Telegram Session、数据库、图库和模型文件均不进入 Git。发布包也不会覆盖服务器的 `config.yaml`、`.env`、`.env.admin` 或 `docker-compose.yml`。

## 频道与采集

在管理后台修改分类和频道来源，或从模板创建配置：

```bash
cp config.example.yaml config.yaml
```

每个分类可独立设置最小宽高、文件大小、最大像素数、pHash、相似距离及历史补采量；留空时继承全局 `download` 设置。保存配置后系统会备份旧版本、重新解析频道并为新来源补采。

失败消息会自动重试。重试查询只包含当前启用且成功解析的频道，已删除频道的历史错误不会占用补采名额。

## AI 分类

当前分类链路由关键词规则、Chinese-CLIP、NudeNet 和 OCR 组成。新图片先完成文件与数据库入库，再进入持久 AI 队列，因此模型异常不会阻塞 Telegram 采集。

主要配置位于 `ai_classify`：

- `enabled`：AI 总开关。
- `labels`：标签及提示词；同一标签的多条提示词使用 `|` 分隔。
- `strict_thresholds`：逐标签阈值。
- `crop_fusion`：融合整图及局部裁剪结果。
- `auto_tag_high_confidence_only`、`high_conf_margin`：只自动写入高置信标签。
- `exclusive_groups`：互斥标签组。
- `nudenet`：部位检测开关与阈值。

修改标签或提示词后，应在管理后台重建标签向量。向量行数必须等于所有标签提示词的总数。阈值调整应先使用验证集评估，临界、歧义或未识别图片保留给人工标注。

## 图库检测

管理后台的“图库检测”页面集中提供三类任务：

1. **相似图检测**：生成候选组，人工决定保留、回收或跳过。
2. **文字广告检测**：使用 OCR 标记疑似广告图，确认后移入回收站。
3. **磁盘自动清理**：按保存的容量、水位和保留条件执行清理。

普通审核删除会进入 7 天回收站，可在管理后台恢复。磁盘自动清理用于直接释放空间，不保证可以恢复。执行全库扫描或批量删除前应先确认数据库备份有效。

## 常用命令

```bash
# 构建并启动
docker compose up -d --build

# 首次 Telegram 授权
docker compose run --rm tgcollector python -m app.auth

# 查看日志
docker logs -f tgcollector

# 查看健康状态
curl http://127.0.0.1:58231/healthz

# 停止
docker compose down
```

统一门户位于 `/`，管理后台位于 `/admin`，图库位于 `/gallery`。完整状态接口 `/api/status` 需要管理会话；`/healthz` 只返回非敏感健康状态。

## 数据与备份

- 主数据库：`data/collector.db`
- 数据库备份：`data/db-backups/`
- 配置备份：`data/config-backups/`
- Telegram Session：`data/sessions/`
- 临时下载：`data/tmp/`
- 容器图库：`/data/library`

每日维护会执行 SQLite `quick_check`、WAL checkpoint、查询优化、在线备份及索引一致性检查。数据库有记录但文件已丢失的普通频道图片会重新进入补采；历史孤儿索引会直接清理，不进入 Telegram 重试。

## 发布与回滚

使用本地 `release.py` 发布。流程会上传受控清单、构建隔离候选镜像、执行完整测试、校验实际配置、在数据库副本上预检迁移、备份运行镜像、切换并执行健康及页面冒烟检查。任何切换后失败都会恢复上一镜像。

当前验证基线：生产 Python 3.12 候选镜像共 126 项测试通过。减少的 5 项仅覆盖已删除的旧独立管理 HTTP 服务，FastAPI 管理端、登录、鉴权、健康检查和操作接口仍保留回归及发布冒烟测试。运行配置包含 9 个分类、23 个频道来源、11 个 AI 标签和 33 条提示词；标签向量为 33×512。

## 维护原则

- 不在源码、文档或提交中写入密码和令牌。
- 不用发布包覆盖服务器运行配置。
- 不直接编辑数据库表，优先使用管理后台或正式迁移函数。
- 不把测试源码、测试日志和发布暂存目录留在生产容器。
- 功能变化后更新 README、架构或本手册中的对应一处，避免重复记录流水账。
