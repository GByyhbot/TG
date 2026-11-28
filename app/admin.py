import asyncio
import base64
import binascii
import hmac
import logging
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from .common import ADMIN_ACTIONS, DOWNLOAD_FIELD_RANGES, now_local  # M-32：文件名时间戳取 TZ 本地
log = logging.getLogger("admin")
MAX_BODY_BYTES = 128 * 1024
MAX_GROUPS = 100
MAX_SOURCES_PER_GROUP = 100


def parse_channel_form(form):
    try:
        count = int(form.get("count", ["0"])[0])
    except (TypeError, ValueError) as exc:
        raise ValueError("分类数量无效。") from exc
    if not 0 <= count <= MAX_GROUPS:
        raise ValueError(f"分类数量必须在 0 到 {MAX_GROUPS} 之间。")
    channels = []
    enabled_sources = {}
    for index in range(count):
        name = form.get(f"name_{index}", [""])[0].strip()
        category = form.get(f"category_{index}", [""])[0].strip()
        enabled = f"enabled_{index}" in form
        source_text = form.get(f"sources_{index}", [""])[0]
        sources = []
        for raw_source in source_text.splitlines():
            source = raw_source.strip()
            if source and source not in sources:
                sources.append(source)
        if not name and not category and not sources:
            continue
        if not name or len(name) > 80:
            raise ValueError(f"第 {index + 1} 行名称为空或超过 80 个字符。")
        if (
            not category
            or len(category) > 80
            or not re.fullmatch(r"[\w.-]+", category, flags=re.UNICODE)
            or category.startswith(".")
            or ".." in category
        ):
            raise ValueError(
                f"第 {index + 1} 行目录名无效，只能使用文字、数字、下划线、点和短横线。"
            )
        if len(sources) > MAX_SOURCES_PER_GROUP:
            raise ValueError(
                f"第 {index + 1} 行来源超过 {MAX_SOURCES_PER_GROUP} 个。"
            )
        if any(len(source) > 200 for source in sources):
            raise ValueError(f"第 {index + 1} 行存在超过 200 字符的来源。")
        if enabled and not sources:
            raise ValueError(f"第 {index + 1} 行已启用，但没有频道来源。")
        if enabled:
            for source in sources:
                source_key = re.sub(
                    r"^https?://t\.me/",
                    "",
                    source.strip(),
                    flags=re.I,
                ).split("?", 1)[0].strip("/@").casefold()
                if source_key in enabled_sources:
                    raise ValueError(
                        f"第 {index + 1} 行与第 {enabled_sources[source_key]} 行使用了相同频道来源。"
                    )
                enabled_sources[source_key] = index + 1
        download = {}
        # L-10：范围表与 common.load_config 的启动校验共用同一份定义
        for key, (converter, minimum, maximum) in DOWNLOAD_FIELD_RANGES.items():
            raw_value = form.get(f"rule_{key}_{index}", [""])[0].strip()
            if not raw_value:
                continue
            try:
                value = converter(raw_value)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"第 {index + 1} 行的 {key} 必须是数字。"
                ) from exc
            if not minimum <= value <= maximum:
                raise ValueError(
                    f"第 {index + 1} 行的 {key} 必须在 {minimum} 到 {maximum} 之间。"
                )
            download[key] = value
        phash_mode = form.get(f"rule_phash_enabled_{index}", [""])[0]
        if phash_mode == "on":
            download["phash_enabled"] = True
        elif phash_mode == "off":
            download["phash_enabled"] = False
        elif phash_mode not in ("", "inherit"):
            raise ValueError(f"第 {index + 1} 行的 pHash 设置无效。")
        channel = {
            "name": name,
            "category": category,
            "enabled": enabled,
            "sources": sources,
        }
        if download:
            channel["download"] = download
        channels.append(channel)
    return channels


# ── 字段级错误语义（frontend.md M36）────────────────────────
# 顶部 `.notice` 只说「失败了」，读屏用户提交后仍要在表单里逐个字段摸哪个错了。
# 服务端文案里本来就带「第 N 行 名称/目录名/来源」，把它翻译成字段标记即可，不必新造协议。


def _threshold_value(raw):
    """逐标签阈值的唯一校验口径：0~1 的浮点，非法返回 None（L-26）。

    返回 None 而不是抛错，调用方据此记一条「这一行没写进去」的可见警告。"""
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return None
    if not 0.0 <= value <= 1.0:
        return None
    return value


# ── Phase 3 视图层 re-export ──
# 渲染函数按页拆到 app/views/（shell/dashboard/categories/ai/tools），
# 这里原样再导出，维持 `from .admin import render_*` 的既有 import 面貌。
from .views import (  # noqa: E402,F401
    BACKEND_TEXT_MAP,
    ADMIN_CSS_VERSION,
    ADMIN_DIALOG_JS_VERSION,
    ADMIN_JS_VERSION,
    ADMIN_TABS_JS_VERSION,
    TOKENS_CSS_VERSION,
    UI_CSS_VERSION,
    UI_HTTP_JS_VERSION,
    UI_THEME_JS_VERSION,
    _build_category_rows,
    _category_row_html,
    _confirm_attr,
    _field_mark,
    _read_public_api_key,
    _render_api_panel,
    _render_categories_section,
    _render_cleanup_section,
    _render_dashboard,
    _rule_value,
    _tag_rule_fields,
    backend_text,
    esc,
    field_error_attrs,
    parse_field_error,
    page_script,
    render_ai_classify_page,
    render_ai_queue,
    render_ai_validation_section,
    render_api_page,
    render_categories_page,
    render_export_page,
    render_field_error,
    render_junk_page,
    render_navigation,
    render_notice,
    render_page,
    render_shell,
    render_stats_page,
    render_tag_rules_page,
)


class AdminServer:
    def __init__(
        self,
        cfg,
        config_path,
        data_dir,
        loop,
        reload_callback,
        status_callback=None,
        action_callback=None,
        health_callback=None,
        db_callback=None,
        request_cancel_callback=None,
        client_callback=None,
    ):
        self.cfg = cfg or {}
        self.data_dir = Path(data_dir)
        self.config_path = Path(config_path)
        self.backup_dir = Path(data_dir) / "config-backups"
        self.loop = loop
        # 运行状态快照 TTL 缓存：快照含全图库扫描与多次 DB 查询，且经
        # _run_async 阻塞 webapi 事件循环；管理台每渲染一页取一次，
        # 缓存 60s 可消除连环阻塞，并让 /healthz 不再放大该开销。
        self._status_cache = {"ts": None, "data": None}
        self.reload_callback = reload_callback
        self.status_callback = status_callback
        self.action_callback = action_callback
        self.health_callback = health_callback
        self.db_callback = db_callback
        self.request_cancel_callback = request_cancel_callback
        self.client_callback = client_callback
        self.username = os.getenv("TG_ADMIN_USER", "admin")
        self.password = os.getenv("TG_ADMIN_PASSWORD", "")
        self.csrf_seed = secrets.token_urlsafe(32)
        self.save_lock = threading.Lock()
        self.auth_lock = threading.Lock()
        # L-04：快照缓存穿透锁——H-07 之后页面处理器在线程池并发执行，
        # 缓存过期瞬间多个线程同时穿透会把主循环打出一串全图库扫描
        self.status_lock = threading.Lock()
        self.auth_failures = {}
    def session_csrf(self, credential):
        """CSRF 令牌由会话凭据派生（M-09），不再是进程里唯一的静态字符串。

        改前 `self.csrf_token` 全进程一份、所有会话同值、重新登录不轮换：一旦从日志、
        缓存页或任意页签泄露出去，在整个进程生命周期内都能用来发写请求。派生之后
        令牌随会话变化（cookie 里带过期时间戳，登录一次换一个），并且只在持有该凭据的
        浏览器里可用——跨站请求既读不到凭据也算不出令牌。服务端仍然无状态。
        """
        text = str(credential or "")
        if not text:
            return ""
        return hmac.new(self.csrf_seed.encode("utf-8"),
                        b"csrf|" + text.encode("utf-8", "replace"), "sha256").hexdigest()
    def _authorized(self, header):
        if not header or not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:], validate=True).decode("utf-8")
            username, separator, password = decoded.partition(":")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return False
        return bool(separator) and hmac.compare_digest(
            username, self.username
        ) and hmac.compare_digest(password, self.password)
    def _auth_blocked(self, address):
        cutoff = time.monotonic() - 300
        with self.auth_lock:
            if len(self.auth_failures) > 10000:
                # 键数超限（疑似被刷）：整体清理过期项，防内存无界增长
                self.auth_failures = {
                    addr: values for addr, values in self.auth_failures.items()
                    if values and max(values) >= cutoff
                }
            failures = [
                value
                for value in self.auth_failures.get(address, [])
                if value >= cutoff
            ]
            self.auth_failures[address] = failures
            return len(failures) >= 5
    def _record_auth_failure(self, address):
        with self.auth_lock:
            self.auth_failures.setdefault(address, []).append(time.monotonic())
    def _clear_auth_failures(self, address):
        with self.auth_lock:
            self.auth_failures.pop(address, None)
    def _load_channels(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        return config.get("channels", []) or []
    def _backup_names(self):
        return [
            path.name
            for path in sorted(
                self.backup_dir.glob("config-*.yaml"),
                reverse=True,
            )[:10]
            if path.is_file()
        ]
    def _backup_current_config(self):
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = now_local().strftime("%Y%m%d-%H%M%S-%f")
        backup_path = self.backup_dir / f"config-{stamp}.yaml"
        shutil.copy2(self.config_path, backup_path)
        try:
            backup_path.chmod(0o600)
        except OSError:
            pass
        for old_backup in sorted(
            self.backup_dir.glob("config-*.yaml"),
            reverse=True,
        )[10:]:
            old_backup.unlink(missing_ok=True)
        return backup_path
    def _write_config(self, serialized):
        # 原子写：临时文件 + os.replace，避免写一半崩溃或并发读取到半截 YAML
        tmp_path = self.config_path.with_suffix(".yaml.tmp")
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as file:
            file.write(serialized)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp_path, self.config_path)
    def _update_config(self, mutator, reload_channels=None):
        """统一的配置读改写：load → mutator(config) → 序列化校验 → 备份 → 落盘 → 通知。

        reload_channels=None 时走通用热更新通知；传入 channels 列表时
        （频道保存）把新频道表直接交给 reload 回调。
        mutator 内抛出的异常会在落盘前中断，配置保持原样。
        """
        import yaml
        with self.save_lock:
            with self.config_path.open("r", encoding="utf-8") as file:
                config = yaml.safe_load(file) or {}
            mutator(config)
            serialized = yaml.safe_dump(
                config,
                allow_unicode=True,
                sort_keys=False,
            )
            yaml.safe_load(serialized)
            self._backup_current_config()
            self._write_config(serialized)
        if reload_channels is None:
            self._notify_config_changed()
        else:
            self._run_async(self.reload_callback, reload_channels)
    def _notify_config_changed(self):
        """Refresh non-channel runtime consumers after a successful save."""
        self._run_async(self.reload_callback, None)
    def _save_channels(self, channels):
        self._update_config(
            lambda config: config.__setitem__("channels", channels),
            reload_channels=channels,
        )
    def _save_public_api_key(self, api_key):
        api_key = str(api_key or "").strip()
        if not api_key:
            raise ValueError("API 密钥不能为空")
        if not re.fullmatch(r"[A-Za-z0-9_\-]{4,64}", api_key):
            raise ValueError("API 密钥仅支持字母/数字/下划线/短横线，长度 4-64 位")

        def mutator(config):
            public_api = dict(config.get("public_api", {}) or {})
            public_api["enabled"] = True
            public_api["api_key"] = api_key
            config["public_api"] = public_api

        self._update_config(mutator)
        return True
    def _restore_backup(self, name):
        import yaml
        if not re.fullmatch(
            r"config-\d{8}-\d{6}-\d{6}\.yaml",
            str(name),
        ):
            raise ValueError("备份文件名无效。")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = (self.backup_dir / str(name)).resolve()
        if (
            backup_path.parent != self.backup_dir.resolve()
            or not backup_path.is_file()
        ):
            raise ValueError("备份文件不存在。")
        with backup_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        if not isinstance(config, dict) or not isinstance(
            config.get("channels", []),
            list,
        ):
            raise ValueError("备份配置内容无效。")
        serialized = yaml.safe_dump(
            config,
            allow_unicode=True,
            sort_keys=False,
        )
        yaml.safe_load(serialized)
        with self.save_lock:
            self._backup_current_config()
            self._write_config(serialized)
        self._run_async(
            self.reload_callback,
            config.get("channels", []) or [],
        )
    def _load_tag_rules(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        return config.get("tag_rules", []) or []
    def _load_cleanup(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        return config.get("cleanup", {}) or {}
    def _save_cleanup(self, values):
        cleanup_values = values

        def mutator(config):
            def _v(key, default=""):
                val = cleanup_values.get(key)
                if isinstance(val, list):
                    val = val[0] if val else default
                return val or default
            config["cleanup"] = {
                "enabled": bool((cleanup_values.get("enabled") or [""])[0]),
                "interval_hours": max(1, int(_v("interval_hours", 24))),
                "keep_days": max(1, int(_v("keep_days", 90))),
                "min_size_mb": max(0.0, float(_v("min_size_mb", 0))),
                "max_width": max(0, int(_v("max_width", 0))),
            }

        self._update_config(mutator)
        return self._load_cleanup()
    def _save_tag_rules(self, rules):
        normalized = []
        for r in rules or []:
            if not isinstance(r, dict):
                continue
            entry = {
                "name": str(r.get("name") or "").strip(),
                "category": str(r.get("category") or "").strip(),
                "channel": str(r.get("channel") or "").strip(),
                "min_width": int(r.get("min_width") or 0),
                "max_width": int(r.get("max_width") or 0),
                "min_height": int(r.get("min_height") or 0),
                "max_height": int(r.get("max_height") or 0),
                "min_size_mb": float(r.get("min_size_mb") or 0),
                "max_size_mb": float(r.get("max_size_mb") or 0),
                "date_from": str(r.get("date_from") or "").strip(),
                "date_to": str(r.get("date_to") or "").strip(),
                "tags": str(r.get("tags") or "").strip(),
                "enabled": bool(r.get("enabled")),
            }
            if entry["tags"]:
                normalized.append(entry)

        def mutator(config):
            config["tag_rules"] = normalized

        self._update_config(mutator)
        return len(normalized)
    def _load_ai_classify(self):
        import yaml
        with self.config_path.open("r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        cfg = config.get("ai_classify", {}) or {}
        cfg.setdefault("enabled", True)
        cfg.setdefault("keywords", [])
        cfg.setdefault("model", {})
        cfg.setdefault("labels", [])
        return cfg
    def _save_ai_classify(self, values, warnings=None):
        """保存 AI 分类配置。传入 `warnings` 列表时，把「表单值非法但已按默认处理」
        的行收集进去，供页面在保存成功提示里说明（L-26）。"""
        import yaml
        def _v(key, default=""):
            val = values.get(key)
            if isinstance(val, list):
                val = val[0] if val else default
            return val or default
        def _warn(text):
            if warnings is not None:
                warnings.append(text)
        # 读取旧配置（仅此一次）：字段缺失时保留旧值，防止空提交覆盖标签/关键词
        try:
            with self.config_path.open("r", encoding="utf-8") as file:
                old_ai = (yaml.safe_load(file) or {}).get("ai_classify", {}) or {}
        except Exception:
            old_ai = {}
        cur_model = old_ai.get("model", {}) or {}
        # 解析关键词规则：每行 "关键词:标签" 或 "关键词=标签"
        keywords = []
        for line in str(_v("keywords")).replace("\r\n", "\n").split("\n"):
            line = line.strip()
            if not line:
                continue
            sep = ":" if ":" in line else ("=" if "=" in line else None)
            if not sep:
                continue
            kw, tag = line.split(sep, 1)
            kw = kw.strip()
            tag = tag.strip()
            if kw and tag:
                keywords.append({"keyword": kw, "tag": tag})
        # 本地 CLIP 模型：enabled / threshold / 标签 / 严格阈值由页面配置；路径保留既有预设
        try:
            model_max_tags = max(1, min(8, int(_v("model_max_tags") or 3)))
        except Exception:
            model_max_tags = 3
            _warn("每图标签数上限不是数字，已按默认 3 处理")
        # 严格阈值：保留仍存在的旧值，被表单行覆盖；新增行带阈值则写入
        strict = dict(cur_model.get("strict_thresholds") or {})
        if not isinstance(strict, dict):
            strict = {}
        lns = values.get("label_name") or []
        lps = values.get("label_prompt") or []
        lts = values.get("label_threshold") or []
        if isinstance(lns, str):
            lns = [lns]
        if isinstance(lps, str):
            lps = [lps]
        if isinstance(lts, str):
            lts = [lts]
        labels = []
        for i, raw in enumerate(lns):
            n = str(raw or "").strip()
            if not n:
                continue
            p = str(lps[i] if i < len(lps) else "").strip()
            labels.append({"name": n, "prompt": p or n})
            raw_threshold = str(lts[i] if i < len(lts) else "").strip()
            if raw_threshold:
                threshold = _threshold_value(raw_threshold)
                if threshold is None:
                    _warn(f"第 {i + 1} 行标签「{n}」的阈值「{raw_threshold}」不是 0~1 的数字，未写入")
                else:
                    strict[n] = threshold
        new_name = str(_v("new_label_name")).strip()
        if new_name:
            new_p = str(_v("new_label_prompt")).strip()
            labels.append({"name": new_name, "prompt": new_p or new_name})
            raw_threshold = str(_v("new_label_threshold")).strip()
            if raw_threshold:
                threshold = _threshold_value(raw_threshold)
                if threshold is None:
                    _warn(f"新标签「{new_name}」的阈值「{raw_threshold}」不是 0~1 的数字，未写入")
                else:
                    strict[new_name] = threshold
        model = {
            "enabled": bool((values.get("model_enabled") or [""])[0]),
            "model_path": str(cur_model.get("model_path") or "/data/model/cn_clip_visual.onnx"),
            "labels_emb": str(cur_model.get("labels_emb") or "/data/model/labels_emb.npy"),
            "text_encoder": str(cur_model.get("text_encoder") or "/data/model/clip_text.onnx"),
            "tokenizer": str(cur_model.get("tokenizer") or "/data/model/clip_tok.json"),
            "text_context_length": int(cur_model.get("text_context_length") or 52),
            "max_tags_per_image": model_max_tags,
            "uncertain_margin": float(cur_model.get("uncertain_margin") or 0.04),
            "exclusive_groups": cur_model.get("exclusive_groups") or [["黑丝", "白丝"]],
            "strict_thresholds": strict,
        }
        # 防覆盖：表单未提交标签/关键词字段时保留旧值（删除标签请用标签删除按钮）
        if "keywords" not in values:
            keywords = list(old_ai.get("keywords") or [])
        if "label_name" not in values:
            labels = list(old_ai.get("labels") or [])
        new_cfg = {
            "enabled": bool((values.get("enabled") or [""])[0]),
            "keywords": keywords,
            "model": model,
            "labels": labels,
        }

        def mutator(config):
            config["ai_classify"] = new_cfg

        self._update_config(mutator)
        return new_cfg
    def _apply_ai_thresholds(self, thresholds):
        """备份配置后应用验证集筛选出的可靠逐标签阈值。"""
        normalized = {}
        for label, value in dict(thresholds or {}).items():
            label = str(label or "").strip()
            try:
                threshold = max(0.0, min(1.0, float(value)))
            except (TypeError, ValueError):
                continue
            if label:
                normalized[label] = round(threshold, 4)
        if not normalized:
            raise ValueError("当前没有达到可靠性要求的阈值建议。")

        def mutator(config):
            ai = config.get("ai_classify", {}) or {}
            known = {
                str(x.get("name") or "") for x in (ai.get("labels") or []) if isinstance(x, dict)
            }
            filtered = {key: value for key, value in normalized.items() if key in known}
            if not filtered:
                raise ValueError("建议中的标签已不在当前配置中。")
            model = ai.get("model", {}) or {}
            strict = dict(model.get("strict_thresholds") or {})
            strict.update(filtered)
            model["strict_thresholds"] = strict
            ai["model"] = model
            config["ai_classify"] = ai

        self._update_config(mutator)
        return normalized
    def _delete_ai_label(self, label):
        """从 AI 分类标签列表删除一个标签（同时清理其严格阈值）。"""
        label = str(label or "").strip()
        if not label:
            raise ValueError("标签名为空。")

        def mutator(config):
            ai = config.get("ai_classify", {}) or {}
            labels = ai.get("labels") or []
            if not isinstance(labels, list) or not any(
                isinstance(it, dict) and str(it.get("name") or "") == label for it in labels
            ):
                raise ValueError(f"标签「{label}」不存在。")
            ai["labels"] = [it for it in labels if not (isinstance(it, dict) and str(it.get("name") or "") == label)]
            model = ai.get("model") or {}
            if isinstance(model, dict):
                strict = model.get("strict_thresholds") or {}
                if isinstance(strict, dict) and label in strict:
                    strict.pop(label, None)
                    model["strict_thresholds"] = strict
                ai["model"] = model
            config["ai_classify"] = ai

        self._update_config(mutator)
        return label
    def _run_async(self, callback, *args, timeout=60):
        if callback is None or self.loop is None:
            return None
        future = asyncio.run_coroutine_threadsafe(
            callback(*args),
            self.loop,
        )
        return future.result(timeout=timeout)
    def _status(self, max_age=60.0):
        """运行状态快照（TTL 缓存 max_age 秒，默认 60s）。调用方只读，不得修改返回值。

        60s：快照内的图库统计含全盘 scandir+stat（大库时是周期性尖峰），前端
        15s 轮询 /api/status 会放大它；任务进度条走 /admin/junk/list 直读
        SCAN_STATE（实时路径），不受本 TTL 影响。
        L-04：status_lock 双检锁，防止缓存过期瞬间多线程并发穿透。"""
        cached = self._status_cache
        if cached["ts"] is not None and time.monotonic() - cached["ts"] <= max_age:
            return cached["data"]
        with self.status_lock:
            # 双检：等锁期间可能已被其它线程填充
            if cached["ts"] is not None and time.monotonic() - cached["ts"] <= max_age:
                return cached["data"]
            now = time.monotonic()
            try:
                data = self._run_async(self.status_callback) or {}
            except Exception as error:
                log.exception("读取运行状态失败")
                data = {
                    "healthy": False,
                    "status_error": str(error),
                }
            cached["ts"] = now
            cached["data"] = data
            return data
    def _db(self):
        """获取数据库句柄（用于导出等只读操作）。"""
        if not self.db_callback:
            return None
        try:
            return self.db_callback()
        except Exception:
            log.exception("读取数据库句柄失败")
            return None
    def _health(self):
        # 复用 _status 的 TTL 缓存，但 /healthz 的语义是「现在是否健康」：
        # 只复用 60 秒内的快照；超龄（例如主循环卡死后无人再刷新缓存）必须
        # 重新向主循环探测（短超时 10s），探测失败即 unhealthy，容器健康
        # 检查才会失败并触发重启。注意：这里不回写 _status_cache（页面侧的
        # _status 会写入完整状态快照，健康快照不能污染它）。
        cached = self._status_cache
        if (
            cached["ts"] is not None
            and cached["data"]
            and time.monotonic() - cached["ts"] <= 60.0
        ):
            return cached["data"]
        try:
            callback = self.health_callback or self.status_callback
            return self._run_async(callback, timeout=10) or {}
        except Exception as error:
            log.exception("读取健康状态失败")
            return {
                "healthy": False,
                "status_error": str(error),
            }
    def _request_cancel(self, label):
        # request_cancel 是同步函数（非协程），不能走 _run_async（仅接受 async 回调）。
        if self.request_cancel_callback is None:
            return False
        try:
            return bool(self.request_cancel_callback(label))
        except Exception:
            log.exception("取消后台任务失败：%s", label)
            return False


    def _action(self, action, label=""):
        # L-05：动作名单收口到 common.ADMIN_ACTIONS，与 main.handle_admin_action 的
        # 分发分支由护栏测试对齐，新增动作漏改一处会红测试而不是运行期 400。
        if action not in ADMIN_ACTIONS:
            raise ValueError("不支持的操作。")
        return self._run_async(self.action_callback, action, label)
