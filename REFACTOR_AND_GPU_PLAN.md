# TG Image Ingestor — 前端架构重构与 fnOS (中柏 N100) GPU 调用修复实施指令

> 适用对象：`zcode` 自动化实施代理  
> 适用环境：飞牛 fnOS 最新正式版（Linux 6.18.18）+ 中柏 N100（Intel Alder Lake-N UHD Graphics `[8086:46d1]`）  
> 目标：分 3 个阶段完成 **运行期 GPU 调用根治 + 诊断可观测性** 与 **零构建现代前端架构重构**，每阶段独立验收并提交。

---

## 0. 现场实测基线（已核实，禁止凭空假设）

已在目标 fnOS 宿主机与运行中容器 `tgcollector` 完成实测：

- **硬件与内核**：`00:02.0 Intel Corporation Alder Lake-N [UHD Graphics] [8086:46d1]`，内核驱动 `i915`，内核 `6.18.18.c1186-trim`。
- **设备与权限组**：宿主机与容器内 `/dev/dri/card0`（GID `44`）、`/dev/dri/renderD128`（GID `105`）；容器进程 `uid=1000(tgapp) gid=1000(tgapp) groups=1000(tgapp),44(video),105`。
- **驱动与动态链接**：镜像内已完整安装 `intel-opencl-icd 26.35.39758.10-0`、`libze-intel-gpu1 26.35.39758.10-0`、`intel-igc-core-2 2.41.5`、`intel-igc-opencl-2 2.41.5`、`libigdgmm12 22.10.0`、`libze1 1.20.6-1`、`ocl-icd-libopencl1 2.3.3-1`；`ldd /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1` 全部命中无缺失。
- **OpenVINO 硬件枚举**：容器内 `openvino.Core().available_devices` 返回 `['CPU', 'GPU']`，`FULL_DEVICE_NAME` 为 `Intel(R) UHD Graphics (iGPU)`。
- **已暴露的运行期风险点**：
  1. `HOME=/home/tgapp writable: False`（只读根文件系统），未配置 `NEO_CACHE_DIR` / `XDG_CACHE_HOME`，Intel compute-runtime (NEO/IGC) 编译期写 `$HOME/.cache/neo_compiler_cache` 会失败或触发异常回退。
  2. `app/model_runtime.py` 的 `_GPU_STATE` 为进程全局单桶冷却（600s），任意单一模型（如 `320n.onnx` 或 `cn_clip_text.onnx`）GPU 编译失败会把正常的 `cn_clip_visual.onnx` 一并拖入 CPU 回退；且失败后不重置 `_OV_CORE`，也未向 `/api/status` 暴露 `last_error` 与 `available_devices`。
  3. `app/nude_detect.py` 的 `_detect_nude()` 使用裸 `except Exception: return {}` 静默吞掉全部 GPU/推理异常，日志零留痕。
  4. 懒加载 / 300s 闲置卸载后 `inference_backend` 为 `None`，页面仅显示「尚未加载模型」，造成「GPU 未启用/无法调用」误判；OCR 垃圾图检测按 1 GiB 内存边界固定走 CPU 子进程，但页面未明确告知。

---

## 1. 全局红线与约束（所有阶段必须严格遵守）

1. **零前端构建链**：严禁引入 Node 打包器（Vite/Webpack/Rollup/esbuild）或 npm 构建步骤。生产镜像保持纯 `python:3.12-slim`，前端采用原生模块化 CSS/JS + `app/static_rev.py` 内容 sha256 版本化。
2. **禁止新增未 pin 的第三方依赖**：候选镜像门禁有 `tests/test_release_readiness.py::TestSuiteDependencyTests` 拦截；`tests/` 只能使用 Python 标准库及 `requirements.txt` 已有依赖（不得引入 `httpx` / `pytest` / `jinja2` 等）。
3. **保留安全加固与资源边界**：
   - 保持 `user: "1000:1000"`、`cap_drop: [ALL]`、`read_only: true`、`no-new-privileges:true`、`mem_limit: 1g`、`memswap_limit: 2g`、`pids_limit: 256`、`cpus: 1`。
   - 保持 `release.sh` 中 `model_check` 为纯 CPU 门禁（768 MiB 限制）+ 非阻塞 GPU 探针的设计，不得让 `tests/test_release_readiness.py` 与 `tests/test_container_hardening.py` 失效。
4. **保持既有功能 1:1 与设计令牌体系**：
   - 全部颜色、字号、圆角、阴影、层级必须来自 `app/static/tokens.css`；断点严格收口为 `640 / 760 / 1100`；禁止新增 `!important`、禁止拼接 `innerHTML` 引入 XSS。
   - 保持 100% 既有交互与 API 契约（图库瀑布流、URL 同步筛选、相册视图、选择模式/框选/批量操作、灯箱键盘控制、移动端图片重签退避重试、管理台全部功能与 CSRF/401 逻辑）。
5. **测试基线不得倒退**：
   - 全量测试收集数必须满足 `tests/test_ci_collection_floor.py`（`MIN_COLLECTED >= 950`，2026-11-30 实测当前基线 1,128）。
   - 重构时若某项旧护栏断言依赖“CSS/JS 必须内联在 `.py` 文件里”，**必须同步升级该护栏以检查迁移后的静态文件与 HTTP 行为**，严禁直接删除护栏。

---

## 2. 执行总览（分 3 个独立阶段）

| 阶段 | 核心目标 | 交付物 | 独立提交 |
| --- | --- | --- | --- |
| **Phase 1** | 运行期 GPU 调用修复 + 诊断可观测性 + 一键重探 | `Dockerfile`、`docker-compose.yml`、`app/model_runtime.py`、`app/nude_detect.py`、`app/main.py`、`app/admin_web.py`、单测 | Commit 1 |
| **Phase 2** | 前端重构（上）：前台资产外移、全站零内联脚本、全站严格 CSP | `app/static/{gallery,portal,auth,review}.css`、`app/static/{gallery,portal,tg-login}.js`、`static_rev.py`、`webapi.py`、护栏升级 | Commit 2 |
| **Phase 3** | 前端重构（下）：管理台 `app/views/` 拆层、`admin.css` 治理、统一 `tgFetch`、GPU 诊断 UI 落地 | `app/views/*.py`、`app/admin.py`、`app/static/admin*.{css,js}`、文档同步 | Commit 3 |

---

## 3. Phase 1：修复运行期 GPU 调用链路与诊断可观测性

### 3.1 `Dockerfile` 与 `docker-compose.yml`（修复只读 HOME 缓存与构建静默吞错）

1. **`Dockerfile`**：
   - 保留现有 `FROM python:3.12-slim`、`USER 1000:1000`、`chmod -R a+rX,u+w /app/app /app/requirements.txt` 与 `/home/tgapp/intel/openvino_telemetry`。
   - 修复 GPU deb 安装层（原第 36-39 行 `dpkg -i ... >/dev/null 2>&1;` 使用分号且静默吞错）：
     - 改为 `&&` 串联，去掉静默丢弃 stderr 的写法；
     - 安装后增加构建期自检：`dpkg --audit` 与 `! ldd /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1 | grep -q "not found"`，确保驱动残缺时构建立即失败。
   - 在 `ENV` 中补充只读根文件系统安全的 Intel NEO/OpenCL 缓存目录默认值：
     ```dockerfile
     XDG_CACHE_HOME=/data/ov_cache/xdg \
     NEO_CACHE_DIR=/data/ov_cache/neo \
     NEO_CACHE_PERSISTENT=1
     ```
2. **`docker-compose.yml`**：
   - 保留 `user: "1000:1000"`、`cap_drop: [ALL]`、`devices: [/dev/dri/renderD128, /dev/dri/card0]`、`group_add: ["44", "105"]`（与 fnOS 实测一致，且不破坏 `tests/test_container_hardening.py`）。
   - 在 `environment` 中显式补充：
     ```yaml
     XDG_CACHE_HOME: /data/ov_cache/xdg
     NEO_CACHE_DIR: /data/ov_cache/neo
     NEO_CACHE_PERSISTENT: "1"
     ```

### 3.2 `app/model_runtime.py`（核心修复：缓存准备、按模型隔离冷却、单例重置与诊断）

1. **缓存目录自愈（`_ov_cache_props` + `_prepare_neo_cache`）**：
   - 创建 `ov_cache`、`ov_cache/neo`、`ov_cache/xdg` 并做写探针校验；
   - 若 `NEO_CACHE_DIR` / `XDG_CACHE_HOME` 指向不可写路径，自动在进程 `os.environ` 中降级到 `/tmp/ov_neo_cache`（若仍不可写则置 `NEO_CACHE_PERSISTENT=0`），防止只读 `HOME=/home/tgapp` 触发 IGC/NEO 编译失败。
   - 当带 `CACHE_DIR` 编译失败时，记录明确日志后做一次无缓存重试；若无缓存重试成功，记录警告提示「`/data/ov_cache` 可能存在脏缓存」。
2. **按模型路径隔离 GPU 冷却状态（消除单模型连坐）**：
   - 将 `_GPU_STATE` 细化为：
     - 全局硬件/回退聚合统计：`fallback_count`、`last_fallback_at`、`last_error`、`last_error_model`、`devices`、`gpu_name`、`probed_at`；
     - 按模型路径（`os.path.basename(str(path))` 或规范路径）独立的冷却字典 `_MODEL_COOLDOWN[model_key] = {"cooldown_until": float, "last_error": str, "backend": str}`；
   - 单个模型（如 `cn_clip_text.onnx` 或 `320n.onnx`）GPU 编译失败时，仅冷却该模型 600 秒，**不得连带阻塞 `cn_clip_visual.onnx` 使用 GPU**；
   - 若 `available_devices` 中本身无 `"GPU"`（设备级不可用），才对全模型生效冷却，并重置 `_OV_CORE = None`，确保冷却到期后重建全新 `ov.Core()`。
3. **硬件就绪探测与诊断接口**：
   - 新增 `probe_gpu_status(force: bool = False) -> dict`：
     - 持 `LOCK`，按 TTL（默认 300s，`force=True` 立即刷新）探测 `ov.Core().available_devices` 及 `GPU` 的 `FULL_DEVICE_NAME`，异常时捕获并写入 `last_error` 且重置 `_OV_CORE = None`；
     - 返回 `{configured_device, available_devices, gpu_available, gpu_name, backend, fallback_count, last_fallback_at, last_error, cooldown_remaining, models}`。
   - 新增 `reset_gpu_cooldown() -> dict`：
     - 清空 `_MODEL_COOLDOWN` 与全局冷却时间，重置 `_OV_CORE = None`，立即调用 `probe_gpu_status(force=True)` 并返回诊断字典。
   - 增强 `backend_info()`：
     - 保持原有键 `backend`、`path`、`fallback_count`、`last_fallback_at` 100% 向后兼容；
     - 新增键：`configured_device`、`available_devices`、`gpu_available`、`gpu_name`、`last_error`、`cooldown_remaining`、`models`。

### 3.3 `app/nude_detect.py`（修复静默吞错）

- 在 `_detect_nude()`（第 84 行）将 `except Exception: return {}` 改为带 logger 告警的捕获：
  ```python
  except Exception as exc:
      log.warning("NudeNet 推理失败（%s）：%s", model_path, exc, exc_info=True)
      return {}
  ```
- 若 `OVSession` 推理时抛出运行时异常，可立即在日志中定位，不再静默消失。

### 3.4 `app/main.py` 与 `app/admin_web.py`（状态透出与重试 API）

1. **`app/main.py`**：
   - 在状态快照字典（`inference_backend` 附近）追加只读字段：
     - `inference_devices`: `info.get("available_devices", [])`
     - `inference_gpu_available`: `bool(info.get("gpu_available"))`
     - `inference_gpu_name`: `info.get("gpu_name", "")`
     - `inference_last_error`: `info.get("last_error", "")`
     - `inference_cooldown_seconds`: `int(info.get("cooldown_remaining", 0))`
     - `inference_models`: `info.get("models", {})`
   - 启动阶段完成一次轻量 `probe_gpu_status()`（在后台线程，不阻塞 uvicorn 启动），使开机空闲态也能准确知道 `GPU` 是否就绪。
2. **`app/admin_web.py`**：
   - 新增 `POST /admin/gpu/retry`（要求管理会话鉴权 + CSRF 校验 + 同源校验）：
     - 调用 `asyncio.to_thread(model_runtime.reset_gpu_cooldown)`；
     - 返回 `_secured(JSONResponse({"ok": True, "gpu": diag}))`。

### 3.5 Phase 1 测试与验证

- 新增 `tests/test_model_runtime_gpu.py`，覆盖：
  1. `320n.onnx` 在创建 GPU 会话前直接被排除，固定走 onnxruntime CPU；单模型冷却隔离由 `cn_clip_text.onnx` 失败、`cn_clip_visual.onnx` 仍命中 `ov-gpu` 验证；
  2. 设备级失败后 `_OV_CORE` 被重置为 `None`，冷却结束后重建 `ov.Core()` 并成功恢复；
  3. `NEO_CACHE_DIR` 不可写时自动回退 `/tmp/ov_neo_cache` 而不抛异常；
  4. `backend_info()` 保留原有字段且返回新增诊断字段；
  5. `nude_detect._detect_nude` 异常时产生 warning 日志而非静默吞错；
  6. `POST /admin/gpu/retry` 无登录 401、缺 CSRF 403、合法请求返回 200 及诊断数据。
- **Phase 1 验收命令**：
  ```bash
  python -m compileall app -q
  python -m unittest tests.test_model_runtime_gpu tests.test_container_hardening tests.test_release_readiness -v
  python -m unittest discover -s tests -q
  ruff check .
  ```

---

## 4. Phase 2：前端架构重构（上）— 前台资产外移、零内联脚本与全站严格 CSP

### 4.1 资产拆分清单（将 `.py` 内联 CSS/JS 彻底迁入 `app/static/`）

| 现有文件 | 拆出静态 CSS | 拆出静态 JS | 模板文件处理 |
| --- | --- | --- | --- |
| `app/gallery_html.py`（776 行 / 89 KB） | `app/static/gallery.css` | `app/static/gallery.js` | `app/gallery_html.py` 仅保留精简 HTML 骨架（引用 `/gallery.css`、`/gallery.js`），去掉全部 `<style>`、内联 `<script>` 与 6 处 `onclick=` |
| `app/index_html.py`（237 行） | `app/static/portal.css` | `app/static/portal.js` | 去掉页内 `<style>` 与内联 `<script>` |
| `app/login_html.py`（114 行） | `app/static/auth.css`（与控制台登录共用） | `app/static/tg-login.js` | 去掉页内 `<style>`、内联 `<script>` 与 7 处 `onclick=`/`onkeydown=` |
| `app/admin_web.py::LOGIN_HTML` | 复用 `app/static/auth.css` | 仅引用 `ui-theme.js` | 去掉页内 `<style>`，保留 `__ERROR__`/`__ERROR_CLASS__`/`__CRED_ATTRS__` 占位符 |
| `app/static/similar.html` & `trash.html` | `app/static/review.css` | 保留 `similar.js` / `trash.js` | 去掉两页页内 `<style>` 块，统一外链 `/review.css` |

### 4.2 关键重构细节

1. **图库 `app/static/gallery.js`**：
   - 使用单 IIFE 封装，杜绝顶层全局变量泄漏；
   - 将原 6 处 inline `onclick`（`closeLightbox()`、`navLightbox(-1/1)`、`toggleAutoplay()`、`toggleFullscreen()`、`toggleLightboxFav()`）改为 `data-gallery-action="..."` 统一事件委托；
   - 保留 `window.openLightbox / closeLightbox / navLightbox / toggleAutoplay / toggleFullscreen / toggleLightboxFav` 导出以维持兼容；
   - 将原页内 Service Worker 注册脚本并入 `gallery.js`；
   - 保留 `queueMasonryLayout(urgent)` 每帧单次重排、URL 筛选同步、`mediaUrl()` 重签退避重试、批量选择 `allSettled`、`uiTrapFocus` 等全部已验证行为。
2. **TG 登录 `app/static/tg-login.js`**：
   - 使用单 IIFE 封装，消除全局 `loginId / qrPoll / switchTab / getQR / api` 污染；
   - Tab 键盘导航（ArrowLeft/ArrowRight/Home/End）与按钮操作统一用 `addEventListener` / `data-auth-action` 绑定；
   - 保留 `tgFetch` 与 `tgPolling` 治理（切换 Tab 自动停 QR 轮询、150 次上限、后台暂停）。
3. **版本化与静态路由统一**：
   - `app/static_rev.py` 的 `_ASSETS` 补全全部新增文件：`gallery.css`、`gallery.js`、`portal.css`、`portal.js`、`auth.css`、`tg-login.js`、`review.css`（同时确保 `admin-stats.js`、`admin-junk.js`、`admin-ai.js`、`similar.js` 也全部在名单中统一管理）。
   - `app/webapi.py` 注册对应只读静态路由，全部返回 `Cache-Control: public, max-age=31536000, immutable`，由 `app/http_compress.py` 自动 gzip 压缩；`/sw.js` 继续保持 `Cache-Control: no-cache`。
4. **全站统一严格 CSP**：
   - 为 `/`, `/gallery`, `/tg/login` 附加安全响应头：
     - `X-Content-Type-Options: nosniff`
     - `X-Frame-Options: DENY`
     - `Content-Security-Policy: default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; form-action 'self'; frame-ancestors 'none'`
   - 核实全站所有 HTML 页面（门户、图库、TG 登录、控制台登录、控制台 8 子页、相似审核、回收站）在 `script-src 'self'` 下无任何内联脚本与内联事件处理器。

### 4.3 同步升级前端护栏与 Node 行为测试

1. 同步更新以下护栏，使其同时扫描外移后的 `app/static/*.css` 和 `app/static/*.js`（不得删除护栏）：
   - `tests/test_gallery_html.py`：结构与搜索/分类/瀑布流断言分别校验 `GALLERY_HTML`、`app/static/gallery.css`、`app/static/gallery.js`；
   - `tests/test_ui_refactor.py`、`tests/test_ui_dialog_and_selection.py`：将原 `onclick="closeLightbox()"` 断言升级为 `data-gallery-action` + `window.*` 导出 + 零 inline `onclick`；
   - `tests/test_ui_breakpoints.py`、`tests/test_ui_font_tokens.py`、`tests/test_ui_zindex.py`、`tests/test_ui_radius_tokens.py`、`tests/test_ui_no_important.py`、`tests/test_ui_no_duplicate_globals.py`、`tests/test_ui_innerhtml_guard.py`、`tests/test_ui_http_wiring.py`、`tests/test_ui_focus_trap.py`：将新增的 `gallery/portal/auth/review.css` 与 `gallery/portal/tg-login.js` 全部纳入扫描清单。
2. 同步更新 Node 行为测试读取路径（若原测试直接从 `gallery_html.py` 抽取 `<script>`，改为直接读取 `app/static/gallery.js`）：
   - `tests/gallery_race.cjs`
   - `tests/gallery_masonry.cjs`
   - `tests/gallery_media_recovery.cjs`
3. 新增 `tests/test_frontend_csp_and_assets.py`：
   - 断言全站所有 HTML 输出无裸 `<script>`（无 `src`）、无 inline `on[a-z]+=` 事件属性、无 `<style>` 内联块；
   - 断言所有静态资源 URL 均带 `?v=[0-9a-f]{8}` 且对应 HTTP 路由返回 200 + `immutable`；
   - 断言 `/`, `/gallery`, `/tg/login`, `/admin/login` 响应头均含 `script-src 'self'`。

### 4.4 Phase 2 验收命令

```bash
node --check app/static/*.js
node tests/gallery_race.cjs
node tests/gallery_masonry.cjs
node tests/gallery_media_recovery.cjs
python -m compileall app -q
python tests/test_ci_collection_floor.py
python -m unittest discover -s tests -q
ruff check .
```

---

## 5. Phase 3：前端架构重构（下）— 管理台视图拆层、CSS 深度治理与 GPU 诊断 UI

### 5.1 拆分 `app/admin.py` 视图层到 `app/views/`

将 `app/admin.py`（当前 2,222 行 / 115 KB）中的 HTML 渲染函数拆出为纯 Python 视图包 `app/views/`（零新增外部依赖）：

- `app/views/__init__.py`：统一导出全部 `render_*` 公共渲染函数；
- `app/views/shell.py`：`render_shell`、`render_navigation`、`render_notice`、`page_script`、`esc`（统一 `html.escape(..., quote=True)` 辅助）与静态版本号导出；
- `app/views/dashboard.py`：`_render_dashboard`、`render_page`、`BACKEND_TEXT_MAP`、`backend_text`（含升级后的推理设备诊断卡）；
- `app/views/categories.py`：`_category_row_html`、`_build_category_rows`、`_render_categories_section`、`render_categories_page`；
- `app/views/ai.py`：`render_ai_queue`、`render_ai_validation_section`、`render_ai_classify_page`；
- `app/views/tools.py`：`render_tag_rules_page`、`render_api_page`、`render_stats_page`、`render_export_page`、`render_junk_page`。

**兼容要求**：
- `app/admin.py` 仅保留业务/表单解析/配置读写（`AdminServer`、`parse_channel_form`、`MAX_BODY_BYTES` 等），并通过 re-export 导出原有全部 `render_*` / `BACKEND_TEXT_MAP` / `*_VERSION` 符号，确保 `app/admin_web.py` 与现有 `tests/test_admin*.py` 无需破坏性重写；
- 清理原模板中冗余双空行，保持所有属性插值严格转义（`tests/test_ui_admin_escape.py` 覆盖 `app/views/*.py` + `app/admin.py`）。

### 5.2 `app/static/admin.css` 与 `app/static/ui.css` 深度整理

1. **格式化与分节重构 `app/static/admin.css`**：
   - 彻底消除 43 行单行多规则压缩残余与历史 4 空格缩进，统一为标准可读的 2 空格多行结构；
   - 按模块分节组织：Shell / Dashboard Cards / GPU Status / Forms & Categories / Tables / AI & Validation / Stats Charts / Junk & Lightbox / Responsive（仅 `1100 / 760 / 640` 三档）。
2. **组件收敛与视觉细节修复**：
   - 管理台表格（导出表、AI 标签/评估表、删除日志表）统一采用 `ui.css` 的 `.ui-table-wrap` / `.ui-table` 基座，页面仅保留列宽与对齐差异；
   - 修复统计页小时分布柱图 `.hour-cell i { flex: none; }`，让柱高真正按 `--barh` 数据比例渲染（不再被 flex 压平到 44px）；
   - 确保 `tests/test_ui_no_important.py`、`tests/test_ui_dead_css.py`、`tests/test_ui_control_scoping.py`、`tests/test_ui_admin_css_tokens.py`、`tests/test_ui_component_adoption.py` 全绿（若某些正则护栏假设旧的单行写法，升级为对格式化后 CSS 的结构化解析断言）。

### 5.3 全站 JS 请求层收口与 GPU 诊断面板落地

1. **统一 `tgFetch`**：
   - 将 `app/static/admin-stats.js` 和 `app/static/admin-ai.js` 内自写 `fetch` 迁移到 `window.tgFetch`，保持 401 跳转登录页、超时取消与既有 DOM/文案契约（确保 `tests/test_admin.py` 全绿）。
2. **管理台与门户 GPU 诊断 UI（打通 Phase 1 接口）**：
   - **运行概览「推理设备」卡（`app/views/dashboard.py` + `app/static/admin.js`）**：
     - 当 `inference_backend == 'ov-gpu'`：主值 `核显 GPU（OpenVINO）`，副文显示 GPU 型号与 `CLIP·NudeNet · OCR：CPU`；
     - 当 `inference_backend is None` 且 `inference_gpu_available == True`：主值 `核显 GPU 就绪`，副文 `空闲待机 · CLIP·NudeNet · OCR：CPU`（消除「尚未加载模型」误导）；
     - 当回退 CPU（`inference_fallback_count > 0` 或 `inference_backend == 'ort-cpu'`）：保留既有测试契约文案 `'GPU 回退 %d 次 · CLIP·NudeNet · OCR：CPU'`，并展示最近失败原因摘要 `inference_last_error`、冷却倒计时，以及「重新探测 GPU」按钮（点击携带 CSRF 调用 `POST /admin/gpu/retry` 并实时刷新卡片状态与提示）。
   - **AI 分类页与图库检测页**：
     - AI 分类页展示各模型（`cn_clip_visual` / `320n` / `cn_clip_text`）的实时推理后端与「重新探测 GPU」入口；
     - 图库检测页明确标注「OCR 文字广告扫描按 1 GiB 内存边界固定使用 CPU 子进程，不占用核显 GPU」。
   - **门户 `app/static/portal.js`**：同步支持 `核显 GPU 就绪（空闲待机）` 文案展示。
   - **口径说明**：上述概览副文是现行 UI 契约，仍写作 `CLIP·NudeNet · OCR：CPU`；实际推理以 `inference_models` 为准，`320n.onnx` 固定走 onnxruntime CPU，不代表 NudeNet 使用 GPU。

### 5.4 文档同步

刷新以下文档中的模块规模、前端资产结构、CSP 边界、测试收集数与 fnOS N100 GPU 排障口径：
- `README.md`
- `INVENTORY.md`
- `docs/ARCHITECTURE.md`
- `docs/OPERATIONS.md`

### 5.5 Phase 3 最终验收命令

```bash
node --check app/static/*.js
node tests/gallery_race.cjs
node tests/gallery_masonry.cjs
node tests/gallery_media_recovery.cjs
python -m compileall app -q
python tests/test_ci_collection_floor.py
python -m unittest discover -s tests -q
ruff check .
```

> 注：若在 Windows 本地因虚拟环境缺 `tzdata` 仅导致 `tests/test_time_single_source.py` 3 项时区用例失败，先装入 `tzdata` 或在报告中单列说明，确保其余全部用例 0 失败、Linux/容器门禁 100% 全绿。

---

## 6. 飞牛 fnOS 宿主机上线前诊断与上线后核验命令

### 6.1 实施前现场采样（强烈建议先执行，确认是否有单模型编译异常）

```bash
# 查看容器运行期真实的 GPU / OpenVINO / 回退日志
docker logs --tail 300 tgcollector 2>&1 | grep -iE 'gpu|openvino|ov-gpu|ort-cpu|回退|冷却|clip|nude|failed|error' | tail -n 40

# 核对线上 inference_device 配置与模型/缓存目录
docker exec tgcollector sh -c '
grep -n -C 2 "inference_device" /app/config/config.yaml 2>/dev/null || echo "no inference_device in config"
ls -lh /data/model /data/ov_cache 2>&1 | head -n 30
'

# 生产同款模型逐个实测 OpenVINO GPU 编译 + 推理（纯只读）
docker exec tgcollector python -c "
import os, traceback, numpy as np
from openvino import Core
c = Core()
props = {'CACHE_DIR': '/data/ov_cache'}
for name in ('cn_clip_visual.onnx', '320n.onnx', 'cn_clip_text.onnx'):
    p = '/data/model/' + name
    if not os.path.exists(p):
        print(name, 'MISSING'); continue
    try:
        cm = c.compile_model(p, 'GPU', props)
        ins = {i.get_any_name(): np.zeros([d.get_length() if d.is_static else 1 for d in i.partial_shape],
               dtype=np.int64 if 'i64' in str(i.get_element_type()) else np.float32) for i in cm.inputs}
        cm(ins)
        print(name, 'GPU OK')
    except Exception:
        print(name, 'GPU FAILED:')
        traceback.print_exc()
"
```

> **勘误（2026-11-28 首次实跑后补）**：上面的探针对**动态维度**喂 1
> （`d.get_length() if d.is_static else 1`）。320n.onnx 的输入是全动态
> `[batch,3,height,width]`，喂 `[1,3,1,1]` 时 5 层 FPN 的 Resize/Concat 必然崩
> （OpenVINO GPU/CPU 与 onnxruntime 三路全部报形状错误）——**动态形状模型的
> 「GPU FAILED」是探针伪影，不构成结论**。判读规则：compile 过、infer 挂的模型，
> 必须再用该模型的真实输入形状复测（NudeNet 为 [1,3,320,320]）才能定论。
> 真实尺寸复测结果：OpenVINO GPU 仍失败（"to_shape was called on a dynamic
> shape"，GPU 插件不吃这个动态形状图），OpenVINO CPU 318ms OK、onnxruntime CPU
> 169ms OK → 结论为 GPU 插件特有缺陷，按 `_GPU_EXCLUDED_MODELS` 排除走 CPU。

### 6.2 发布上线后验收（在 fnOS 项目目录 `/vol1/1000/TG` 执行）

```bash
# 1. 确认 Compose 同步并受控发布（或在开发机执行 python release.py）
docker compose config -q
docker compose build
docker compose up -d --force-recreate tgcollector

# 2. 验证容器健康、非 root 权限、NEO 缓存可写与真实 GPU 推理
docker inspect -f 'health={{.State.Health.Status}} user={{.Config.User}} oom={{.State.OOMKilled}} restarts={{.RestartCount}}' tgcollector
docker exec tgcollector python -c "
import os
from app.model_runtime import probe_gpu_status, create_cpu_session, backend_info
print('NEO_CACHE_DIR=', os.environ.get('NEO_CACHE_DIR'), 'XDG_CACHE_HOME=', os.environ.get('XDG_CACHE_HOME'))
print('probe:', probe_gpu_status(force=True))
s = create_cpu_session('/data/model/cn_clip_visual.onnx')
print('after clip load:', backend_info())
"

# 3. 验证前端关键页面、全站严格 CSP 与静态资源缓存头
for p in / /gallery /tg/login /admin/login /healthz; do
  echo "=== $p ==="
  curl -fsSI "http://127.0.0.1:58231$p" | grep -iE 'HTTP/|content-security-policy|cache-control|content-encoding'
done
for a in /tokens.css /ui.css /gallery.css /gallery.js /portal.css /portal.js /auth.css /tg-login.js /admin.css /admin.js; do
  echo "=== $a ==="
  curl -fsSI -H "Accept-Encoding: gzip" "http://127.0.0.1:58231$a" | grep -iE 'HTTP/|cache-control|content-encoding'
done
```
