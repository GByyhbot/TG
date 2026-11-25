# TG Image Ingestor — 测试 / 文档 / 运维 / 仓库卫生审查

审查基线：HEAD `9f32cb7`（2026-11-22）· 审查日期 2026-11-24 · 只读审查，未修改任何源码。
范围：`tests/`（38 个 .py + `gallery_race.cjs`，共 39 个跟踪文件）、`README.md`、`docs/ARCHITECTURE.md`、`docs/OPERATIONS.md`、`PROJECT_ANALYSIS.md`、`docker-compose.yml`、`Dockerfile`、`.dockerignore`、`config.example.yaml`、`config.yaml`（仅键结构）、`.env.example` / `.env.admin.example` / `.env.deploy`（仅键名）、`requirements.txt`、`release.py`、`release.sh`、`scripts/*`、`tools/*`、`.gitignore`、`git ls-files` / `git status`。
凭据处理：本文不含任何密码、Token、密钥值；配置与 env 文件只比对键名。读文件工具对测试夹具中的字面量做了 `[redacted]` 脱敏，本文引用时已避开这些行。

## 0. 结论摘要

| 领域 | 置信 | 一句话结论 |
| --- | --- | --- |
| 测试 | 高置信 | 280 个 unittest 用例整体质量高（无计时 sleep、无本机路径、tempfile 隔离），但 6 个 pytest 风格用例从未被文档指定的 `unittest discover` 执行；10 个模块零测试（含 botproxy、main 采集主循环）；webapi 30 条路由只有 3 条走真实 HTTP，admin_web 55 条路由约 40 条无测试；无任何 CI / lint / pre-commit。 |
| 文档漂移 | 高置信 | 四份文档的核心数字类陈述多数已同步（端口、内存/CPU、tmpfs、冷却时长、队列间隔、备份保留均一致），但有 4 处实质性漂移：快照 TTL（文档 10s / 代码 60s）、镜像保留策略（文档"不自动清理" / 代码自动保留 3+2）、`review-backups` 幽灵目录、测试数 213 vs 实际 280；`config.example.yaml` 缺 `ai_classify` / `public_api` / `gallery_tags` 等整段。 |
| 运维与安全 | 高置信 | 容器加固到位（只读根、no-new-privileges、tmpfs、健康检查、日志轮转、签名 URL、compare_digest），但以 root 运行且无 cap_drop；botproxy 无 token 时 fail-open；`/healthz` 复用无 TTL 的状态缓存会返回冻结快照；SSH 发布无主机密钥校验。 |
| 仓库卫生 | 确定 | 跟踪集合干净（无凭据/缓存被跟踪）；`.gitignore` 遗漏 `.audit_client.py`、`.sync_temp_dir/`、`.zcode/`、`.zwork/`、`.pytest_cache/` 等，当前 `git status` 有 4 个未跟踪项一次 `git add -A` 即入库；`.dockerignore` 漏了根目录的 `.botproxy_auth_token.txt`。 |

发现编号：T=测试、D=文档漂移、O=运维与安全、H=仓库卫生。严重度：高 / 中 / 低 / 信息。

---

## 1. 测试

### 1.1 被测模块覆盖矩阵（基于 AST 导入统计，`from app import X` / `from app.X import Y` / `import app.X` 均计入）

app/ 共 37 个模块（不含 `__init__.py`）。按测试文件数排序：

| 模块 | 导入它的测试文件 | 测试性质 |
| --- | --- | --- |
| db | test_active_scope, test_admin_page_routes, test_batch1_hotpath, test_bulk_hashes, test_count_consistency, test_db, test_delete_cascade, test_gallery_http, test_hash_match, test_improvements, test_junk_scan, test_logic_audit, test_resource_recovery, test_similar_review, test_tag_counts_sql, test_trash_purge | 真行为（临时 SQLite + 断言查询结果） |
| similar_review | test_similar_review, test_trash_purge, test_resource_recovery, test_batch1_hotpath, test_logic_audit, test_similar_scan_scope, test_gallery_http, test_admin_page_routes | 真行为（文件系统 + DB 状态收敛） |
| webapi | test_gallery_http, test_webapi_login, test_webapi_models, test_tag_counts_sql, test_improvements | 1 条真实 HTTP 往返 + 内部函数直调 + Pydantic 模型 |
| admin | test_admin, test_batch1_hotpath, test_channel_guard, test_ui_refactor | 表单解析真行为 + 渲染输出子串断言 |
| admin_web | test_admin_page_routes, test_admin_web_feedback, test_trash_purge, test_ui_refactor | 直调 endpoint（绕过 ASGI 栈） |
| ai_classify / model_runtime / nude_detect / ocr_runtime | test_ai_classify, test_ocr_runtime | 真行为（子进程、模型族互斥用 mock） |
| junk_detect | test_junk_scan, test_junk_decision, test_logic_audit, test_trash_purge, test_admin_page_routes | 真行为 |
| phash / thumbs / indexer / limiter / channel_guard / notify / redis_conn / migrations / ai_jobs / ai_metrics / ai_validation / preflight / release_images / runtime_utils | 各 1–3 个专项文件 | 真行为（release_flow 真跑 bash + 假 docker/curl） |
| gallery_html / index_html / login_html | test_gallery_html, test_ui_refactor | 钉文本 |
| **auth, botproxy, common, healthcheck, main, media_utils, model_check, ocr_worker, tag_rules, version** | **无** | **零测试**（main.py 仅 3 个函数经 AST 抽取后 exec 测试，见 T-04） |

路由层触达统计（`tests/*.py` 中出现的路径字面量）：
- webapi.py 共 30 条路由（含 6 条静态资源）。真实 HTTP 走到的只有 `/api/gallery`、`/api/gallery/meta`、`/api/gallery/delete` 与 `/images/*` 挂载（test_gallery_http.py:73-94）。其余 27 条无路由级测试：`/api/health`、`/api/tags`、`/api/categories`、`/api/stats/analytics`、`/api/image`、`/api/random`、`/api/wallpaper`、`/api/gallery/favorite|tags|groups`、`/api/tg/login/*`（5 条，内部函数被直调）、`/api/tg/session/info`、`/thumbs/{path}`、`/gallery`、`/tg/login`、`/`、静态资源 6 条。
- admin_web.py 共 55 条路由。被触达的 15 条：10 条页面 GET 冒烟（test_admin_page_routes.py:14-17）、`/admin/tag-rules` GET、`/admin/ai-classify/validation/generate` POST、`/admin/junk/scan` POST（test_admin_web_feedback.py）、`/admin/similar/decide` POST、`/admin/trash/list`（test_trash_purge.py:205-245）。未触达约 40 条，包括所有写操作：`/admin/save`、`/admin/action`、`/admin/restore`、`/admin/api-key`、`/admin/tag-rules/add|save|delete|apply`、`/admin/ai-classify/test|review|save`、`/admin/ai-label/delete`、`/admin/cleanup|cleanup/run`、`/admin/junk/delete|complete|stop`、`/admin/export/csv|json`、`/admin/login|logout` POST、`/admin/csrf`、`/healthz`、`/api/status`。

### 1.2 发现列表

| 编号 | 严重度 | 位置 | 证据 | 问题 | 建议 |
| --- | --- | --- | --- | --- | --- |
| T-01 | 高 | tests/test_count_consistency.py:46,52,60,71,79,87 | 6 个顶层 `def test_stats_images_equals_active_count()` 等（pytest 风格），文件无 `unittest.TestCase`；用 `unittest.TestLoader().loadTestsFromModule()` 实测 `countTestCases() == 0` | README.md:78 与 OPERATIONS.md「发布与回滚」指定 `python -m unittest discover -s tests -q`，release.sh:73-76 的验证容器同样用 unittest —— 这 6 个「统计口径必须收敛到 active」的用例从未在文档流程和发布门禁中执行。文件亦无 teardown（`_make_db` 用 `tempfile.mkstemp` 建库后不关闭、不删除），若改用 pytest 运行会泄漏临时库。 | 包进 `unittest.TestCase`（含 `tearDown` 关闭并删除），或全仓统一切 pytest 并同步 README / release.sh；在 CI 里断言收集数 ≥ 预期，防止再次静默为 0。 |
| T-02 | 高 | app/botproxy.py（265 行）、app/main.py（3582 行）、app/tag_rules.py、app/common.py、app/auth.py、app/healthcheck.py、app/model_check.py、app/ocr_worker.py、app/media_utils.py、app/version.py | AST 导入统计：以上 10 个模块不被任何测试导入；`main.py` 只有 `cleanup_message_temp`、`download_media_with_retry`、`wait_for_background_resources` 三个函数被 test_resource_recovery.py:17-20/74-75/136-140 以 AST 抽取方式执行 | 任务点名的缺口全部坐实：采集主循环（`on_new_message`、历史补采、重试、限速联动）零覆盖；botproxy（独立对外端口 + 鉴权逻辑）零覆盖；release_images / preflight / model_check 中只有前两者各 1–3 个用例（test_resource_recovery.py:55-60,84-88），`model_check.check()` 无测试；healthcheck 16 行无测试；notify 有 8 个高质量用例 ✓。路由层缺口见 1.1。 | 优先级：botproxy（O-03 的 fail-open 问题正因无测试而未被发现）> admin_web 写路由（鉴权 + CSRF 边界）> webapi 读路由 > main 采集管线。用 `httpx.AsyncClient(transport=ASGITransport(app))` 走完整栈。 |
| T-03 | 中 | tests/test_admin_page_routes.py:112-121；tests/test_admin_web_feedback.py:66-97；tests/test_trash_purge.py:205-245 | `endpoint = _endpoint(router, path)` → `await endpoint(_request(path))`，`_request` 自造 `starlette.requests.Request` 并直接把 `_authorized` 桩成 True | 绕过 admin_web 的 ASGI 中间件、session 解析、CSRF 校验和依赖注入；「整页 200」只证明 handler 在鉴权已通过的桩下能渲染。未登录拒绝只有 trash purge 一处用 `_authorized=False` 桩验证（test_trash_purge.py:196-209）。2026-11-22 的 ai-classify 500 正是这类直调没拦住、后来才补的冒烟（test_admin_page_routes.py:4-7 自述）。 | 至少一组用 ASGITransport 走完整栈的测试：未登录 → 303/401、缺 CSRF → 拒绝、Basic 与 Cookie 两种鉴权路径。 |
| T-04 | 中 | tests/test_resource_recovery.py:17-20, 74-75, 136-140；tests/test_similar_scan_scope.py（同类手法） | `tree = ast.parse(main.py)` → 抽出函数节点 → `exec(compile(ast.Module(body=[fn]...), 'main.py', 'exec'), env)`，env 里手写注入 `TMP_DIR`、`DOWNLOAD_LIMITER=SimpleNamespace(...)` 等 | 与源码结构强耦合：函数改名、新增对模块级符号的依赖就会 NameError 或静默测到假环境；它不是 import 级验证，也不覆盖调用链。 | 把可测的纯函数（临时文件清理、重试退避、资源等待）抽到 `runtime_utils.py` 等可导入模块；main.py 保留少量端到端用例。 |
| T-05 | 中 | tests/test_ui_refactor.py、test_ui_radius_tokens.py、test_ui_dialog_and_selection.py、test_gallery_html.py | 29 个用例全部是对 HTML/CSS/JS 源码字符串做 `assertIn`/`count()`，如 test_ui_refactor.py:25 `self.assertIn('/tokens.css?', page)`、test_gallery_html.py:16 `self.assertIn('function applySearch()', GALLERY_HTML)` | 典型「钉文本」护栏：能防"被删掉"，不能防"坏了"；前端交互没有 DOM 级行为测试，唯一的行为测试是 `tests/gallery_race.cjs`（用 node `vm` 切出 `loadImages` 真跑乱序响应，设计很好，但需手动 `node tests/gallery_race.cjs`，不在任何自动化里）。 | 文档把这 4 个文件标注为「结构护栏」而非行为测试；选择模式/批量删除等关键交互补 node 侧行为测试或 Playwright 冒烟；把 cjs 纳入 CI。 |
| T-06 | 低 | tests/test_gallery_http.py:43-60, 112-115 | `webapi.web_app.router.routes[:] = [...]` 全局改路由表、`patch.object(webapi, 'LIBRARY_DIR', ...)`、真 socket 起线程跑 uvicorn、`time.sleep(.01)` 轮询 `server.started`（5 s 上限） | 进程级全局状态修改（finally 中恢复）；与其它测试并行或乱序时有相互干扰风险；整个用例是一个 100 行的单体测试，失败时定位粗。 | 改用 `httpx.ASGITransport` 免起线程；或标记为集成测试单独运行；拆成读/写/缓存三个用例。 |
| T-07 | 低 | tests/test_tag_counts_sql.py:23-30, 44-46 | `webapi._TAG_COUNTS_CACHE.update(ts=0.0, items=[])` 在 setUp/tearDown 直接改模块级字典 | 共享全局缓存状态（有重置，但不是 patch 方式，测试中途失败会残留）。 | `patch.object(webapi, '_TAG_COUNTS_CACHE', {...})`。 |
| T-08 | 信息 | tests/test_improvements.py:190；tests/test_logic_audit.py:151 | `await asyncio.sleep(0.01)` / `await asyncio.sleep(0)` | 全仓 4 处 `sleep` 均为让出事件循环（另两处在测试里起的子进程命令串与 server 轮询），**无固定等待计时依赖**；绝对路径扫描（`X:\`、`/home/`、`/root/`、`/opt/`、`/tmp/`、`/mnt/`、`/volume`）在 tests/ 中 0 命中；所有 DB 测试用 `tempfile.TemporaryDirectory()` + `patch.dict(os.environ, TG_DATA_DIR=...)`。**不依赖本机路径**。 | 保持。 |
| T-09 | 中 | 仓库根目录 | `Get-ChildItem .github, .gitea, .gitlab-ci.yml, .drone.yml, Makefile, tox.ini, pytest.ini, setup.cfg, pyproject.toml, .pre-commit-config.yaml` 均不存在 | 没有任何 CI、lint（ruff/flake8）、类型检查或 pre-commit；唯一的自动化门禁是发布时 `release.sh --validate` 跑一次 unittest（release.sh:73-76），且在 Windows 上会跳过 3 个 release_flow 用例（test_release_flow.py:11）。密钥泄露防护完全依赖 .gitignore（见 H-01），没有 hook 兜底。 | 最小 CI：`pip install -r requirements.txt && python -m unittest discover -s tests` + ruff + gitleaks/detect-secrets；本地加 pre-commit。 |
| T-10 | 低 | README.md:83；docs/OPERATIONS.md「发布与回滚」末段 | README「213 项测试通过（3 项 Windows 环境性跳过）」；OPS「180 项 / 193 项」 | 当前 unittest 可收集 **280** 个用例：246 个本机可导入 + 34 个因本机缺 numpy/fastapi/pydantic 未能导入（test_ai_classify 12、test_ui_refactor 6、test_webapi_login 6、test_webapi_models 10，按 `def test_` 计）；另有 6 个 pytest 风格函数不被 unittest 收集（T-01）。「3 项 Windows 跳过」与 test_release_flow.py:11 的整类 `skipUnless(posix and bash)` 一致 ✓。任务描述的「39 个 .py」实为 38 个 .py + gallery_race.cjs（`git ls-files tests` = 39）。 | 文档改为「以命令输出为准」并更新到当前值；注明 6 个未收集用例。 |

---

## 2. 文档漂移

核对方法：逐条抽出四份文档中与代码相关的事实陈述（数字、路径、端口、配置键、行为描述），到当前 HEAD 对应文件里找落点。标注「一致」的条目也列出，便于复核。PROJECT_ANALYSIS.md §1–7 是 2026-09-29 的分析快照（文首自注），其行数/测试数不作为「漂移」计，只对仍以「现状」口吻出现的陈述计漂移。

| 编号 | 严重度 | 文档位置 | 文档陈述 | 代码证据 | 结论 / 建议 |
| --- | --- | --- | --- | --- | --- |
| D-01 | 中 | docs/ARCHITECTURE.md §7「后台任务与资源控制」 | 「管理台运行快照带 10 秒 TTL 缓存并复用于 `/healthz`……保存配置后页面数据最多延迟 10 秒刷新」 | app/admin.py:2435 `def _status(self, max_age=60.0):`，docstring 「TTL 缓存 max_age 秒，默认 60s」；admin_web.py:224,414,437,453,585,818,852,1119 全部调用 `server._status()` 不传参；提交 `f7a2c45`（2026-11-21）「快照 TTL 60s」 | **漂移**：实际 60 秒。改为 60 s；并补一句 `_health()` 的复用不检查 TTL（O-05）。 |
| D-02 | 中 | docs/ARCHITECTURE.md §8 末段；docs/OPERATIONS.md「发布与回滚」 | ARCH：「脚本会保留带时间戳的发布/回滚镜像，并不自动只保留两个」；OPS：「**不自动保证只保留两个镜像**；清理旧镜像前先确认正在运行的镜像及需要保留的回滚版本」 | release.sh:136 `python3 "$STAGE/app/release_images.py" --apply`；app/release_images.py:8 `def obsolete_tags(images, protected, releases=3, rollbacks=2)`，按 tag 排序保留最近 3 个 `release-*` 与 2 个 `prev-*`，保护所有容器在用镜像与 `latest` 的镜像 ID，`image rm` 不加 `--force`、不做全局 prune | **漂移**：当前是自动保留 3 + 2。两处改为「自动保留最近 3 个 release 与 2 个 prev；更早镜像需手动清理」，OPERATIONS 补 `release_images.py` 条目（支持 `--apply` 与 dry-run）。 |
| D-03 | 中 | docs/ARCHITECTURE.md §6 数据布局 | `review-backups/            审核数据备份` | `app/*.py` 中 `review-backups` 0 命中；PROJECT_ANALYSIS.md §8.2 已记录 `similar_review.backup` 作为死代码删除 | **漂移**：目录已无代码引用。删除该行。 |
| D-04 | 中 | README.md:5「文档核对日期：2026-11-06」、README.md:83；docs/ARCHITECTURE.md:3「核对日期：2026-09-29」；docs/OPERATIONS.md:3「核对日期：2026-09-29」及「发布与回滚」末段 | 测试数 213 / 193 / 180；核对日期 09-29、11-06 | HEAD 9f32cb7 为 2026-11-22；2026-11-20/21/22 三批（OCR 迁移、GPU 上线、1 GiB、快照 60 s、回收站页、批一热路径）之后文档只同步了部分（D-01、D-02、D-05 即为漏同步项）；实际测试数见 T-10 | **漂移**（核对日期与测试数）。更新数字与日期；测试数建议写「以 `python -m unittest discover -s tests -q` 输出为准」。 |
| D-05 | 低 | docs/ARCHITECTURE.md §9 当前边界 | 「main.py 3394 行 / admin.py 2462 行 / db.py 1754 行」 | 实测（按文件逐行计数）：main.py 3582、admin.py 2521、db.py 1811；webapi.py 1370、admin_web.py 1453 | **漂移**：三个数字均为 11-06 精简后的值，之后又增长。更新或删去具体数字。 |
| D-06 | 低 | docs/OPERATIONS.md「配置边界」；config.example.yaml:70-79 | 「模板中的 `admin.port` 是旧配置遗留，当前管理台与 Web API 共用端口」；模板仍有 `admin.host: 0.0.0.0` / `admin.port: 8080` / `webapi.port: 8090` / `botproxy.port: 8091` | `admin.port` 无读取 ✓；但 `admin.host` **仍被读取**：main.py:3277 `host=str(CFG.get("admin", {}).get("host", "0.0.0.0"))`、:3284 同；端口取自 `webapi.port` / `botproxy.port`（:3278 / :3285）→ 监听地址与端口分属两个配置段。compose:36-37 把容器端口写死为 8090/8091，若有人按模板改 `webapi.port` 端口映射即断。 | 文档补「监听地址来自 `admin.host`」；模板删 `admin.port`，或在注释中标明 8090/8091 必须与 compose 一致。 |
| D-07 | 低 | config.example.yaml（全文）vs 代码读取与 OPERATIONS「AI 分类与持久队列」 | 模板只有 proxy / download / runtime / maintenance / admin / webapi / botproxy / channels / notify / index 十段 | 代码读取而模板缺失的键：`ai_classify.*` 整段（OPERATIONS 用整张表描述，ai_classify.py 读取）、`public_api.enabled/api_key`（webapi.py:49-62）、`gallery_tags.hide`（test_tag_counts_sql.py:68 证明被 `_tag_counts` 读取）、`botproxy.auth_enabled/auth_token`（botproxy.py:119-133）、`notify.stall_alert/stall_hours/stall_cooldown_seconds`（main.py:3110）、`maintenance.disk_alert_percent/disk_alert_cooldown_seconds/dedupe_enabled/dedupe_hour/dedupe_minute`、`download.dhash_enabled`、`runtime.connect_max_retries`（以上均在 config.yaml 中存在，仅比对键名）。模板已有的 `runtime.auto_prune_*`、`channel_recheck_seconds`、`inference_device`、`onnx_threads`、`thumb_workers` 与文档一致 ✓。 | **漂移**：新部署按模板起步时 AI 分类、公开 API、代理鉴权、停滞告警没有示例可依。补齐（值用占位），或在 OPERATIONS 列「模板未覆盖键」清单。 |
| D-08 | 低 | docs/ARCHITECTURE.md §4.4 | 「`version.py`、`build_info.json`：运行版本和源码清单」 | `build_info.json` 不在仓库（`git ls-files` 无；release.py:32 显式排除，:80 发布时生成）；app/version.py:10 读取失败时回退硬编码 `'2026.09.12-improved'`，admin.py:590-591 把它渲染为 release_version | **部分漂移**：文件是发布产物而非源码；本地/非发布环境版本号显示 2026.09.12。文档注明「发布时生成」；回退值改为 `git describe` 或 `dev`。 |
| D-09 | 低 | PROJECT_ANALYSIS.md §2 技术栈表、§3 代码规模 | 「Docker Compose：只读根文件系统、512 MiB 内存、3 核」；§3 main.py 3,466 / admin.py 3,322 / db.py 2,254 / webapi.py 1,490 / admin_web.py 1,364；「27 个测试文件」 | docker-compose.yml:8 `mem_limit: 1g`、:13 `cpus: 1`；README/ARCH/OPS 已更新为 1 GiB / 1 核；§3 为 09-29 快照，§8.1 更新到 11-06 后再无更新；「37 个 Python 模块」仍准确 ✓（AST 统计 37） | **漂移**（§2 以现状口吻写 512 MiB / 3 核）。§2 标「历史」或更新；§3 标「截至 2026-09-29」并链接最新数字。 |

已核对一致的陈述（不另列编号）：README/ARCH/OPS 的容器端口 8090/8091 与宿主默认 58231/59311（main.py:3278/3285、compose:36-37、.env.example 键 TG_WEBAPI_BIND/PORT、TG_BOTPROXY_PORT）；「管理密码至少 12 位」（main.py:3238）；`python -m app.auth` 可执行（auth.py:71）；`/healthz`、`/api/status` 路由存在（admin_web.py:330/408）；`mem_limit 1g`、`cpus 1`、只读根、`/tmp` 160 MiB tmpfs、`/dev/dri/renderD128` + `card0`、组 44/105、no-new-privileges（compose:8,13,15,17,19-24）；compute-runtime 26.35.39758.10 + IGC 2.41.5（Dockerfile:39-43、scripts/fetch_gpu_debs.sh 清单）；GPU 冷却 10 分钟（model_runtime.py:15 `GPU_COOLDOWN_SECONDS = 600`）；CLIP 闲置 300 s（ai_classify.py:160）；CLIP/OCR 2 线程（model_runtime.py:104 默认 2、`onnx_threads`）；缩略图默认 2（main.py:2477-2480）；uvloop 可选（main.py:9-14、requirements.txt）；配置 10 s 轮询（main.py:1357）；队列 30 s（main.py:2416）；AI 重试 60→3600 s（ai_jobs.py:55）；频道重检 21600 s、连续 3 轮、config-backups 保留 10 份（main.py:1235,3039,1316）；维护 86400 s、`backup_keep` 7（main.py:2848,3069；模板:64-67）；回收站 7 天（similar_review.py:246）；`/data/ov_cache`（model_runtime.py:119）；`/vol1/1000/TG`、`/vol2/1000/TG图库`（release.py:49、compose:53）；release.sh 九步（compose 校验 → 构建 → 隔离测试 → 真实配置只读解析 → 在线备份 + 迁移预检 → 备份运行镜像 → 切换等健康 → 冒烟 4 路径 → 失败恢复）；release.py 上传清单不含 `.env*`/`config.yaml`/`docker-compose.yml`（release.py:29-35）。

---

## 3. 运维与安全

### 3.1 容器与依赖现状（已核实）

| 项 | 现状 | 位置 |
| --- | --- | --- |
| 资源限制 | `mem_limit: 1g`、`cpus: 1`；无 `memswap_limit`（默认 2×）、无 `pids_limit` | docker-compose.yml:8,13 |
| 根文件系统 / 权限 | `read_only: true`、`no-new-privileges:true`、`init: true`；**无 `user:`、无 `cap_drop`** | compose:11,14-16；Dockerfile 全文无 `USER` |
| 临时目录 | `tmpfs /tmp:size=160m` | compose:20-21 |
| 设备直通 | `/dev/dri/renderD128`、`/dev/dri/card0`，`group_add 44/105` | compose:19-24 |
| 健康检查 | `python -m app.healthcheck`，30 s / 5 s / 3 次 / 启动宽限 40 s → 打 `127.0.0.1:8090/healthz` | compose:26-30；healthcheck.py:9 |
| 端口 | 宿主 `${TG_WEBAPI_BIND:-0.0.0.0}:58231 → 8090`、`${TG_BOTPROXY_BIND:-0.0.0.0}:59311 → 8091` | compose:33-34 |
| 凭据注入 | `env_file: .env.admin`（键：TG_ADMIN_USER、TG_ADMIN_PASSWORD、REDIS_URL）；`.env` 仅 TG_API_ID / TG_API_HASH；compose 显式传入 TG_API_*、TG_SESSION、TG_AUTH_*、TG_CONFIG、TG_DATA_DIR | compose:5-6,38-47；键名比对 |
| 挂载 | `config.yaml → /app/config.yaml:rw`、`./data → /data`、图库 → `/data/library`、`tgbot-token.txt → /data/tgbot-token.txt:ro` | compose:49-52 |
| 日志 | json-file，10 m × 3 | compose:56-60 |
| 镜像 | `python:3.12-slim`（仅 tag，无 digest）；apt/pip 走清华镜像，pip 带 `--trusted-host`；`COPY app`；GPU deb 从 `vendor/gpu/*.deb` 装入；预置 `/root/intel/openvino_telemetry` | Dockerfile:1,12-22,25-29,36,45-50 |
| 依赖 | 16 个直接依赖全部 `==` 锁定；无传递依赖锁/哈希 | requirements.txt |
| 发布凭据 | `.env.deploy` 四个键（HOST/USER/PASSWORD/ROOT），gitignored、.dockerignored；release.py:14-25 读取 | release.py |

### 3.2 发现列表

| 编号 | 严重度 | 位置 | 证据 | 问题 | 建议 |
| --- | --- | --- | --- | --- | --- |
| O-01 | 高 | Dockerfile（全文无 `USER`）；docker-compose.yml（无 `user:`） | Dockerfile:47-49 `RUN mkdir -p /root/intel && printf '0' > /root/intel/openvino_telemetry`，注释「read_only 根文件系统下运行时 /root 不可写」—— 即以 root 身份写 `/root`；`CMD ["python", "-m", "app.main"]` 未降权 | 进程以 uid 0 运行，同时持有 `/data` 读写、`/dev/dri/card0` 直通与 Docker 组 44/105。一旦 Web/Bot 代理或图片解析出现 RCE，容器内没有任何降权边界。 | Dockerfile 增加非 root `USER`（需同步 chown `/data` 挂载点、把 OpenVINO 缓存与 telemetry 目录指到可写路径如 `/data/ov_cache`、`HOME=/tmp`），compose 增加 `user:`；用 `docker exec tgcollector id` 验证。 |
| O-02 | 中 | docker-compose.yml:1-60 | 无 `cap_drop`、无 `pids_limit`、无 `memswap_limit`、无 `stop_grace_period`；`devices` 直通 `card0` | 默认 capability 集合在只读根 + no-new-privileges 下仍偏大（含 NET_RAW、SYS_CHROOT 等）；文档自认 swap 默认 2× mem_limit（OPS「资源限制与模型」）；compose 注释称 card0「供驱动查询」，但 OpenVINO GPU 一般只需 render 节点。 | `cap_drop: [ALL]`，按需 `cap_add`；`pids_limit: 256`；评估 `memswap_limit` 与 `stop_grace_period: 30s`；card0 标注「已验证必要」或移除后用 model_check 验证。 |
| O-03 | 中 | app/botproxy.py:119-133（`_proxy_auth_config` / `_check_proxy_auth`）、:151-161（`_forward`）；compose:34 | `enabled = bool(bp.get("auth_enabled", True))` … `if not enabled or not token: return` —— 未配置 token 即放行；`compose:34 "${TG_BOTPROXY_BIND:-0.0.0.0}:…:8091"` 默认对全网卡监听；token 可经 query `proxy_key` 传递（:157）；`_proxy_auth_config` 与 `_socks_proxy`（:96-116）每个请求同步读盘并 `yaml.safe_load` 两次 | **fail-open 代理**：没配密钥时，局域网任何人都可借该端口调用 `api.telegram.org`（出站绕行、被当作通用 Bot API 跳板）；query 传 key 会进访问日志/浏览器历史；每请求两次同步读盘阻塞事件循环；且 botproxy 零测试（T-02），这些问题没有任何用例兜底。正向：`hmac.compare_digest` ✓、Bot Token 正则校验 ✓、50 MB 请求体上限 ✓、目标域固定（无 SSRF）✓、`docs_url=None` ✓。 | 默认 fail-closed：无 token 时返回 503 或只绑 127.0.0.1；弃用 query 传 key；配置读取加 mtime/TTL 缓存；补 3 组测试（无 key→401、正确 key→转发、>50 MB→413）。 |
| O-04 | 中 | .dockerignore | 列表：`.env .env.admin .env.deploy config.yaml .git .gitignore __pycache__/ *.py[cod] *.log data/ tests/ clip_model/ docs/ PROJECT_ANALYSIS.md .audit_client.py .workbuddy/` | **缺 `.botproxy_auth_token.txt`**（根目录存在，32 字节）→ 随构建上下文发送到 Docker daemon（Dockerfile 未 COPY 该文件，故不进镜像层，但已离开工作目录）；另缺 `.zcode/`、`.zwork/`、`.sync_temp_dir/`、`.pytest_cache/`、`vendor/`（非 gpu 子目录）、`tools/`、`scripts/`、`docker-compose.yml`。 | 补齐排除项；`.botproxy_auth_token.txt` 在代码中零引用（仅 `tgbot-token.txt` 被 notify.py:263 与 compose:52 使用），确认遗留后删除。 |
| O-05 | 中 | app/admin.py:2465-2469；admin_web.py:330-344；compose:26-30 | `def _health(self): cached = self._status_cache; if cached["ts"] is not None and cached["data"]: return cached["data"]` —— **无 TTL 检查**；`_status_cache` 只在 `_status()`（:2435-2461）写入，无后台刷新 | 一旦任何管理页或 `/api/status` 调用过 `_status()`，`/healthz` 与 Docker healthcheck（每 30 s）将永久返回那份快照：`healthy` / `telegram` / `database` 冻结。表现：数据库后来不可写仍报 healthy；或一次瞬时 unhealthy 后持续报 unhealthy，并让 `release.sh` 的 `healthy()` 等待（:32-37）误判。文档 D-01 还把它描述成 10 s TTL。 | `_health()` 复用 `_status(max_age=30)` 或自行检查 `now - ts`；加测试锁定「缓存过期后重新计算」。 |
| O-06 | 中 | release.py:51-54 | `client = paramiko.SSHClient()` 后 `client.set_missing_host_key_policy(paramiko.WarningPolicy())`，无 `load_system_host_keys()`；认证方式为密码（`TG_DEPLOY_PASSWORD`），同一密码再经 `sudo -S` 写入 stdin（:83-84） | TOFU：首次连接或 known_hosts 为空时不校验主机密钥，SSH 密码与 sudo 密码可被中间人截获；注释「mismatches still fail」只在已有 known_hosts 条目时成立。 | `client.load_system_host_keys()` + `RejectPolicy`（或固定 fingerprint）；有条件时改用密钥认证。 |
| O-07 | 低 | release.sh:30,59；release.py:49 | `WEB="${TG_RELEASE_WEB:-http://127.0.0.1:58231}"`；`OLD_IMAGE=$(docker inspect -f '{{.Image}}' tgcollector)`（`set -e` 下容器不存在即退出）；`parser.add_argument('--host', default=os.getenv('TG_DEPLOY_HOST', '192.168.31.95'))` | 冒烟端口硬编码 58231：若 `.env` 改过 `TG_WEBAPI_PORT`，release.py 不透传，必须手动设 `TG_RELEASE_WEB`，否则切换后冒烟失败触发回滚；`--rollback` 同样依赖已存在容器；代码内含具体内网 IP 默认值。 | WEB 从 `$PROJECT_DIR/.env` 读 `TG_WEBAPI_PORT`；容器不存在时给出明确提示；删 IP 默认值（强制 env/参数）。 |
| O-08 | 低 | release.py:92-99；release.sh:27,59-60 | validate 失败自动重试一次，但 `TS=$(date -u …)`（:27）每次调用重新生成 → 重试会多打一个 `prev-<TS>` 标签并多留一个失败的 `release-<TS>` 候选；`release_images.py --apply` 只在 switch 成功后运行（:136） | 失败发布积累镜像标签，直到下一次成功发布才被 3+2 轮转清理（多出的 prev 会被 `rollbacks=2` 淘汰，但期间占用磁盘）。 | 重试前 `docker rmi` 本次 TS 的 tag；或在 validate 失败路径也调用 `release_images.py --apply`。 |
| O-09 | 低 | release.sh:123-126 | `cp -a "$STAGE/app/." "$PROJECT_DIR/app/"` | 服务器源码副本只增不删：新版本删除的模块会残留在 `/vol1/1000/TG/app/`（容器跑的是镜像，不受影响，但副本漂移，排障时误导）。 | `rsync -a --delete`，或先清空目标 `app/`。 |
| O-10 | 低 | requirements.txt；Dockerfile:1,25-29 | 直接依赖全部 `==` ✓；但 starlette、numpy、opencv-python（rapidocr 依赖）等传递依赖未锁定、无哈希；`FROM python:3.12-slim` 无 digest；`pip install … --trusted-host pypi.tuna.tsinghua.edu.cn` | 构建不可完全复现（不同时间构建得到不同传递版本）；镜像源支持 HTTPS，`--trusted-host` 关闭了该源的证书校验。 | `pip freeze`/`pip-tools`/`uv lock` 产出锁定文件；基础镜像钉 digest；去掉 `--trusted-host`。 |
| O-11 | 低 | requirements.txt | telethon 1.44.0、PyYAML 6.0.2、Pillow 11.3.0、python-socks 2.8.2、PySocks 1.7.1、fastapi 0.115.12、uvicorn 0.34.2、qrcode 8.2、aiohttp 3.13.2、aiohttp_socks 0.9.0、uvloop 0.21.0、redis 5.2.1、onnxruntime 1.20.1、rapidocr 3.9.2、openvino 2026.3.1、tokenizers 0.23.2 | **本次未联网核对 CVE**（任务环境未提供可用的漏洞库查询），不断言存在已知高危版本；相对偏旧的是 onnxruntime 1.20.1（2024-11 发布）与 Pillow 11.3.0（2025-04）。 | 在 CI 里跑 `pip-audit` 或 `uv pip audit -r requirements.txt`（并入 T-09）。 |
| O-12 | 低 | app/main.py:2840-2887；app/preflight.py:21-48；docs/OPERATIONS.md「数据与备份」 | 备份：`integrity_check → checkpoint → optimize → backup`，`collector-*.db` 轮转 keep=7（release 快照 `collector-release-<TS>.db` 同池，:2883）；发布预检：在线快照 → 临时副本跑迁移 → integrity + images/processed 行数对账 + 读写探针 ✓；恢复：文档给手工步骤（停容器、保留 WAL/SHM、用在线备份、不要运行中直接复制） | 备份链完整，但**没有可执行的恢复脚本**，恢复演练只在发布预检的副本上做；原图、模型、会话无备份流程（文档已声明「不能替代」）。 | 增加 `scripts/restore_db.sh`（停容器 → `PRAGMA integrity_check` 备份 → 替换 → 启动 → `/healthz`）；README 补原图快照建议一句。 |
| O-13 | 低 | app/healthcheck.py:9；compose:26-30 | 每 30 s 起一个 Python 解释器打 `/healthz`；受 O-05 影响可能读到冻结快照 | 探测开销小但语义被 O-05 削弱。 | 随 O-05 修复；镜像无 curl 则保留 Python 方式。 |
| O-14 | 信息 | app/preflight.py；app/model_check.py；app/release_images.py；scripts/fetch_gpu_debs.sh | preflight 对空库拒绝（:29-30）；model_check 逐阶段记录 cgroup `memory.peak` 并在 `oom_kill>0` 时失败（:76-80）；release_images 只删精确匹配 `release-/prev-YYYYMMDDTHHMMSS` 的 tag、保护在用镜像、不 `--force` 不 prune；fetch_gpu_debs.sh 五个 deb 均带 sha256 并在下载后校验（直连失败回退 ghfast.top 镜像，哈希兜底） | 设计稳健，无发现问题。 | 保持。 |

---

## 4. 仓库卫生

### 4.1 跟踪集合（`git ls-files`，100 项）

- 未跟踪的敏感/缓存文件：**无**。`.env`、`.env.admin`、`.env.deploy`、`config.yaml`、`.botproxy_auth_token.txt`、`*.log`、`__pycache__/`、`.pytest_cache/`、`.audit_client.py`、`.sync_temp_dir/`、`.workbuddy/`、`.zcode/` 均不在跟踪集合；`data/` 只跟踪 `sessions/.gitkeep` 与 `tmp/.gitkeep`；`.workbuddy/` 同时在 .gitignore 与 .dockerignore。
- 跟踪的 `tests/` 共 39 项 = 38 个 `test_*.py` + `gallery_race.cjs`（任务描述「39 个 .py」应为 38 .py + 1 .cjs）。
- `app/` 37 个模块 + `__init__.py` + 7 个静态资源；`docs/` 3 个文件；`scripts/` 4 个；`tools/` 无跟踪项（目录内只有一个未跟踪探针）。

### 4.2 `git status` 未跟踪项性质（只看文件名与开头几行）

| 路径 | 性质 | 判断依据（不含凭据） |
| --- | --- | --- |
| `.audit_client.py` | 本地发布客户端脚本 | 前 7 行：`import paramiko`、`import release`、`release.load_deploy_environment()`、`paramiko.SSHClient()`；会读取 `.env.deploy`，本身无硬编码凭据 |
| `.sync_temp_dir/state/base_versions.sqlite` | 同步工具状态库（114 KB） | 文件名与二进制头 |
| `.zcode/plans`、`.zcode/shots` | 其他工具的工作区（2 个文件） | 目录结构 |
| `tools/_probe_rate_limit.py` | 本地调试探针（1.1 KB） | 前 12 行：切片 `app/webapi.py` 中 `_RATE_LIMIT_RATE` 到 `/api/random` 之间源码后 `exec`，打印限速结果；无凭据 |
| `.zwork/analysis/` | 本报告目录（审查产物） | — |

### 4.3 发现列表

| 编号 | 严重度 | 位置 | 证据 | 问题 | 建议 |
| --- | --- | --- | --- | --- | --- |
| H-01 | 中 | .gitignore | 已有：`.env` `.env.admin` `.env.deploy` `.botproxy_auth_token.txt` `config.yaml` `clip_model/` `__pycache__/` `*.py[cod]` `*.log` `data/collector.db*` `data/library/` `data/sessions/*` `data/tmp/*` `data/config-backups/` `data/db-backups/` `vendor/` `.workbuddy/`。**缺**：`.audit_client.py`、`.sync_temp_dir/`、`.zcode/`、`.zwork/`、`tools/_*.py`、`.pytest_cache/`、`.venv/` `venv/`、`.idea/` `.vscode/`、`.DS_Store` `Thumbs.db`、`data/thumbs/` `data/recycle-bin/` `data/model/` `data/ov_cache/` `data/*.json` `data/*.jsonl` | `git status` 当前 5 个未跟踪项（含本报告目录），一次 `git add -A` 会把发布客户端脚本、同步工具状态库、其他工具工作区、调试探针全部入库；`data/` 子目录按需列举，本地一旦跑过完整服务（生成 thumbs/recycle-bin/model/ai-metrics.jsonl）也会变成未跟踪。 | 补齐上述条目；`.audit_client.py` 要么移入 `scripts/` 并脱敏、要么删除；清理 `.sync_temp_dir/`、`.zcode/`、`tools/_probe_rate_limit.py`；加 pre-commit 的 detect-secrets/gitleaks 兜底 `.env.deploy` 回流。 |
| H-02 | 低 | 根目录遗留文件 | `.botproxy_auth_token.txt`（32 B，代码零引用）、`.release_gpu2.log`（model_check 四阶段 JSON 输出，已被 `*.log` 忽略）、`__pycache__/`、`.pytest_cache/`（均已忽略） | 遗留凭据文件留在工作目录（虽未跟踪、未进镜像，但 .dockerignore 未排除，见 O-04）。 | 确认无用后删除 `.botproxy_auth_token.txt`；日志归档到仓库外。 |
| H-03 | 低 | .gitignore 与 .dockerignore | 两份清单各自维护，互不一致：.dockerignore 排除 `.audit_client.py`、`.workbuddy/` 但不排除 `.zcode/`、`.zwork/`、`.sync_temp_dir/`、`.pytest_cache/`；.gitignore 排除 `.botproxy_auth_token.txt` 但 .dockerignore 没有 | 同一文件在两份清单里状态相反，容易出现「git 忽略但进了构建上下文」。 | 以 .gitignore 为基线生成/校验 .dockerignore（CI 里 diff）。 |

---

## 5. 发现汇总（按严重度）

| 编号 | 严重度 | 一句话 |
| --- | --- | --- |
| T-01 | 高 | 6 个 pytest 风格用例在文档/发布门禁使用的 unittest 下收集数为 0，从未执行 |
| T-02 | 高 | 10 个模块零测试（botproxy、main 主循环、tag_rules、common…）；webapi 27/30、admin_web ~40/55 路由无测试 |
| O-01 | 高 | 容器以 root 运行，无 USER / user: |
| T-09 | 中 | 无 CI、lint、类型检查、pre-commit |
| T-03 | 中 | admin_web 测试直调 endpoint，绕过 ASGI 中间件（鉴权/CSRF） |
| T-04 | 中 | main.py 仅靠 AST 抽取 + exec 测试 3 个函数 |
| T-05 | 中 | 29 个 UI 用例为纯字符串钉文本 |
| D-01 | 中 | 文档：快照 TTL 10 s；代码：60 s（f7a2c45） |
| D-02 | 中 | 文档：镜像不自动清理；代码：自动保留 3 release + 2 prev |
| D-03 | 中 | 文档列出 `review-backups/`，代码零引用 |
| D-04 | 中 | 核对日期 09-29 / 11-06 与测试数 213 过期（实际 280） |
| O-02 | 中 | 无 cap_drop / pids_limit / memswap_limit；card0 直通未证必要 |
| O-03 | 中 | botproxy 无 token 时 fail-open，默认 0.0.0.0 对外；query 传 key；每请求同步读盘 |
| O-04 | 中 | .dockerignore 漏 `.botproxy_auth_token.txt` 等 |
| O-05 | 中 | `/healthz` 复用无 TTL 的状态缓存 → 冻结健康快照 |
| O-06 | 中 | SSH 发布无主机密钥校验（WarningPolicy） |
| H-01 | 中 | .gitignore 遗漏 5 类条目，当前 5 个未跟踪项易被 `git add -A` |
| T-06 T-07 T-10 D-05 D-06 D-07 D-08 D-09 O-07 O-08 O-09 O-10 O-11 O-12 O-13 H-02 H-03 | 低 | 见各节 |

## 6. 方法与未核实项

- 行数：按 `utf-8-sig` 逐行计数（PowerShell `Measure-Object -Line` 不计空行，首轮数字偏小，已弃用）。
- 测试数：`unittest.TestLoader().loadTestsFromModule()` 实际加载，**未执行用例**；本机缺 numpy / fastapi / pydantic，4 个模块未能导入，其用例数按 `def test_` 计入（34 个）。因此「280」是收集数，不是通过数；README 的「通过」数无法在本机复核。
- 模块覆盖：AST 解析 import 语句，`from app import X` 计入 X；函数体内延迟导入（如 test_ocr_runtime.py:51 在方法内 `from app import model_runtime, ai_classify, nude_detect`）由 `ast.walk` 覆盖。间接覆盖（例如经 `db` 调用到 `tag_rules`）未计入。
- 配置键：`config.yaml` 只提取键路径，未读取、未输出任何值；`.env*` 只输出键名与「空/已设置」状态。
- 未核实：requirements 的 CVE 状态（无漏洞库查询）；`card0` 直通是否为 OpenVINO GPU 的必要条件（需在 NAS 上做移除后 model_check）；release.sh 在真实 Docker 环境的行为（test_release_flow 用假 docker/curl，且本机 Windows 跳过）。
- 临时脚本位于 `.zwork/analysis/_scratch/`，仅用于统计，报告完成后已删除。
