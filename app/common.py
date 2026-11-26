import hashlib
import hmac
import os
import re
import time
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

import socks
import yaml

# H-04：配置在容器里必须以「目录」挂载（compose 的 ./config:/app/config:rw）。
# 单文件 bind mount 的父目录是只读 rootfs，admin._write_config 连同目录临时文件都建不出来
# （2026-11-26 NAS 实测 errno=30 EROFS），原子替换根本走不到；挂目录后 tmp + os.replace
# 落在同一个可写文件系统里才成立。默认路径与 Compose 的 TG_CONFIG 由
# tests/test_config_mount.py 钉成同一口径。
DEFAULT_CONFIG_PATH = "/app/config/config.yaml"


def config_path() -> Path:
    """配置路径的单一来源。每次调用重读 TG_CONFIG：热更新与测试都要在 import 之后改环境变量。"""
    return Path(os.getenv("TG_CONFIG", DEFAULT_CONFIG_PATH))


CONFIG_PATH = config_path()
DATA_DIR = Path(os.getenv("TG_DATA_DIR", "/data"))
LIBRARY_DIR = DATA_DIR / "library"
TMP_DIR = DATA_DIR / "tmp"
DB_PATH = DATA_DIR / "collector.db"
# M-26：缩略图根目录只有这一处定义。此前批量生成、清理、webapi 各写各的
# `Path(os.getenv("TG_DATA_DIR", "/data")) / "thumbs"`，其中两处绕过本模块直接读
# 环境变量——一旦 TG_DATA_DIR 改成相对路径或换默认值，批量预热与清理就会指向
# 不同目录（生成在一处、判断"有没有缩略图"在另一处，表现为永远在重新生成）。
THUMBS_DIR = DATA_DIR / "thumbs"
# M-28：这份白名单同时是"能索引/能生成缩略图/能对外提供"的唯一口径。以前 indexer.py、
# webapi.py、thumbs.py 各写一遍同一组扩展名，扩一个格式就会只改到一处，出现"索引里有、
# 请求却 404"（或反过来把不该公开的文件端出去）。`.svg` 刻意不在名单内：SVG 能带脚本，
# 一旦图库目录（NAS 共享盘）落进一个 .svg，静态服务就变成同源 XSS 面。
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"})


def is_image_name(name) -> bool:
    """按扩展名判定图库媒体；大小写不敏感，非白名单（含无扩展名）一律不算。"""
    return Path(str(name)).suffix.lower() in IMAGE_EXTENSIONS
SESSION_PATH = os.getenv(
    "TG_SESSION",
    str(DATA_DIR / "sessions" / "tgcollector"),
)

# ── M-32：时间表示的单一来源 ──
# 镜像里同时存在过 4 种写法（本地 naive、UTC naive、UTC ISO 带 Z、带 +00:00 偏移的
# ISO），容器 TZ=Asia/Shanghai 时"本地 naive"与 UTC 差 8 小时，读取方只能靠隐式约定
# 补偿（如 admin_status_snapshot 对 last_at 做 replace("Z", "+00:00")）。约定显式化为两条：
#   · 落库文本（SQLite TEXT，与 CURRENT_TIMESTAMP 同格式，可直接字符串范围比较）→ to_utc_db()
#   · 落盘 JSON / 接口字段（自描述、无歧义）→ to_utc_iso()
# 读取一律经 parse_utc()，展示层再按 local_tz() 转本地。
UTC_DB_FORMAT = "%Y-%m-%d %H:%M:%S"
UTC_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_local_tz_cache: dict = {}


def utc_now() -> datetime:
    """带时区的当前 UTC 时间：所有"现在"的取值都走这里，不再用本地 naive。"""
    return datetime.now(timezone.utc)


def _as_utc(value) -> datetime:
    if value is None:
        return utc_now()
    if isinstance(value, str):
        return parse_utc(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), timezone.utc)
    if not isinstance(value, datetime):
        raise TypeError(f"无法识别的时间值：{value!r}")
    if value.tzinfo is None:
        # 无偏移的历史串按 UTC 解释：DB 的 CURRENT_TIMESTAMP 与旧入库行都是 UTC。
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def parse_utc(value) -> datetime:
    """把四种历史写法（naive UTC / 'YYYY-MM-DD HH:MM:SS' / '...Z' / 带偏移 ISO）统一成 aware UTC。"""
    if isinstance(value, datetime):
        return _as_utc(value)
    text = str(value or "").strip()
    if not text:
        raise ValueError("时间串为空")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    return _as_utc(datetime.fromisoformat(text))


def as_utc(value=None) -> datetime:
    """任意表示（datetime / 文本 / epoch）→ aware UTC；None 表示现在。"""
    return _as_utc(value)


def to_utc_db(value=None) -> str:
    """落库文本：UTC、无偏移，与 SQLite CURRENT_TIMESTAMP 同格式（混格式会让范围比较错位）。"""
    return _as_utc(value).strftime(UTC_DB_FORMAT)


def to_utc_iso(value=None) -> str:
    """落盘与接口：UTC 且自带 Z，读取方不需要猜时区。"""
    return _as_utc(value).strftime(UTC_ISO_FORMAT)


def local_tz() -> tzinfo:
    """展示用的本地时区，取自 TZ 环境变量（Compose 设 Asia/Shanghai）。

    优先 IANA 数据库；TZ 写成 POSIX（如 CST-8）或库缺失时退到手工偏移；
    TZ 未设置时按 UTC——与容器实际时钟一致，不再像 _today_bounds 那样硬编码 +8。
    """
    name = (os.getenv("TZ") or "").strip()
    if not name:
        return timezone.utc
    cached = _local_tz_cache.get(name)
    if cached is not None:
        return cached
    resolved: tzinfo = timezone.utc
    if not name.startswith(":"):
        try:
            resolved = ZoneInfo(name)
        except Exception:
            resolved = _posix_tz(name) or timezone.utc
    else:
        resolved = _posix_tz(name[1:]) or timezone.utc
    _local_tz_cache[name] = resolved
    return resolved


def _posix_tz(name: str):
    """从 'STD-08' / 'CST-8:30' 这类 POSIX 串取出固定偏移；取不到返回 None。"""
    match = re.search(r"([+-])(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?$", name)
    if not match:
        return None
    sign, hours, minutes, seconds = match.groups()
    offset = timedelta(
        hours=int(hours),
        minutes=int(minutes or 0),
        seconds=int(seconds or 0),
    )
    # POSIX 的符号与 ISO 8601 相反：串里的偏移是「本地 + offset = UTC」，
    # 所以 CST-8 表示 UTC+8、XXX+5 表示 UTC-5。
    return timezone(offset if sign == "-" else -offset)


def now_local() -> datetime:
    """按 TZ 解释的当前时间，只用于界面展示与"今天"的自然日边界。"""
    return datetime.now(local_tz())


def local_stamp(value=None) -> str:
    """给人看的本地时间串（告警正文、后台任务 time 字段等）。

    与 to_utc_db() 同格式但语义相反——那是 UTC 落库，这是本地展示，
    两者都必须显式调用，不能再让 `datetime.now()` 自己去猜。
    """
    base = _as_utc(value).astimezone(local_tz()) if value is not None else now_local()
    return base.strftime(UTC_DB_FORMAT)


# ── 管理台会话 Cookie（admin_web 与 webapi 共用的唯一实现）──
SESSION_COOKIE = "tg_admin_session"

# download 数值字段的唯一范围表（L-10）：管理台表单（admin.parse_channel_form）与
# 配置加载校验（load_config）各写一份时，改一处就会出现「表单允许、启动拒绝」的配置。
# 元组含义：(转换类型, 最小值, 最大值)。
DOWNLOAD_FIELD_RANGES = {
    "min_width": (int, 0, 100000),
    "min_height": (int, 0, 100000),
    "min_size_kb": (int, 0, 1048576),
    "max_size_mb": (float, 0, 10240),
    "max_pixels": (int, 0, 1000000000),
    "phash_distance": (int, 0, 64),
    "dhash_distance": (int, 0, 64),
    "history_limit": (int, 0, 1000000),
}

# 管理台「一动作一后台任务」的唯一动作名单（L-05）：`AdminServer._action` 用它做白名单，
# main.handle_admin_action 是实际分发处。两处名单由 tests/test_single_source_and_dead_code.py
# 钉住一致——新增动作只改一处会直接红测试，而不是运行期 400/500。
ADMIN_ACTIONS = frozenset({
    "test_notify",
    "daily_report",
    "resolve_channels",
    "retry_errors",
    "run_maintenance",
    "rebuild_orphan_index",
    "generate_thumbs",
    "repair_thumbs",
    "apply_tag_rules",
    "run_cleanup",
    "rebuild_dhash",
    "scan_similar",
    "junk_complete",
    "junk_scan",
    "junk_stop",
    "ai_classify",
    "ai_classify_stop",
    "rebuild_embeddings",
    "reset_ai_classify",
    "ai_validation_evaluate",
    "ai_validation_generate",
    "ai_validation_reset",
})


def admin_session_secret() -> bytes:
    password = os.getenv("TG_ADMIN_PASSWORD", "")
    if not password:
        return b""
    return hashlib.sha256(("tgadmin-session:" + password).encode("utf-8")).digest()


def make_session_token(username: str, ttl_seconds: int) -> str:
    expiry = int(time.time()) + ttl_seconds
    payload = "%s.%d" % (username, expiry)
    sig = hmac.new(admin_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return "%s.%s" % (payload, sig)


def verify_session_token(token: str) -> bool:
    # 密码未配置时密钥为空：HMAC 允许空 key，任何人可离线伪造合法 cookie——
    # 必须显式 fail closed（admin 路由未挂载挡不住 webapi 侧的会话校验点）。
    if not admin_session_secret():
        return False
    try:
        payload, sig = token.rsplit(".", 1)
        expect = hmac.new(admin_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.encode(), expect.encode()):
            return False
        _user, expiry = payload.rsplit(".", 1)
        return int(expiry) >= int(time.time())
    except Exception:
        return False


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    if not isinstance(cfg, dict):
        raise RuntimeError('config.yaml 顶层必须是映射。')

    cfg.setdefault("proxy", {})
    cfg.setdefault("download", {})
    cfg.setdefault("runtime", {})
    cfg.setdefault("admin", {})
    cfg.setdefault("notify", {})
    cfg.setdefault("maintenance", {})
    cfg.setdefault("botproxy", {})
    cfg.setdefault("webapi", {})
    cfg.setdefault("tag_rules", [])
    cfg.setdefault("cleanup", {})
    cfg.setdefault("ai_classify", {})
    cfg.setdefault("model", {})
    cfg.setdefault("gallery_tags", {})
    cfg.setdefault("channels", [])

    for section in (
        'proxy',
        'download',
        'runtime',
        'admin',
        'notify',
        'maintenance',
        'botproxy',
        'webapi',
        'cleanup',
        'ai_classify',
    ):
        if not isinstance(cfg[section], dict):
            raise RuntimeError(f'config.yaml 的 {section} 必须是映射。')
    if not isinstance(cfg['channels'], list):
        raise RuntimeError('config.yaml 的 channels 必须是列表。')

    numeric_settings = (
        ('runtime', 'entity_cache_limit', 100, 100000),
        ('runtime', 'connect_retry_seconds', 5, 3600),
        ('notify', 'error_cooldown_seconds', 0, 86400),
        ('maintenance', 'interval_seconds', 3600, 2592000),
        ('maintenance', 'backup_keep', 1, 100),
        # M-19：processed 记账保留期，0 = 不清理（维护窗口据此决定是否调用 prune_processed）
        ('maintenance', 'processed_keep_days', 0, 3650),
        ('maintenance', 'processed_error_keep_days', 0, 3650),
        ('cleanup', 'interval_hours', 1, 720),
        ('cleanup', 'keep_days', 1, 3650),
        ('cleanup', 'min_size_mb', 0, 1048576),
        ('cleanup', 'max_width', 0, 100000000),
    )
    for section, key, minimum, maximum in numeric_settings:
        if key not in cfg[section]:
            continue
        value = cfg[section][key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not minimum <= value <= maximum
        ):
            raise RuntimeError(
                f'config.yaml 的 {section}.{key} 必须在 {minimum} 到 {maximum} 之间。'
            )

    for index, channel in enumerate(cfg['channels'], start=1):
        if not isinstance(channel, dict):
            raise RuntimeError(f'channels 第 {index} 项必须是映射。')
        if not channel.get('category') or not isinstance(channel.get('sources'), list):
            raise RuntimeError(f'channels 第 {index} 项缺少 category 或 sources。')
        channel_download = channel.get('download', {}) or {}
        if not isinstance(channel_download, dict):
            raise RuntimeError(f'channels 第 {index} 项的 download 必须是映射。')
        numeric_rules = {
            key: (minimum, maximum) for key, (_type, minimum, maximum) in DOWNLOAD_FIELD_RANGES.items()
        }
        for key, (minimum, maximum) in numeric_rules.items():
            if key not in channel_download:
                continue
            value = channel_download[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not minimum <= value <= maximum
            ):
                raise RuntimeError(
                    f'channels 第 {index} 项的 download.{key} 超出有效范围。'
                )
        if 'phash_enabled' in channel_download and not isinstance(
            channel_download['phash_enabled'], bool
        ):
            raise RuntimeError(
                f'channels 第 {index} 项的 download.phash_enabled 必须是布尔值。'
            )
    return cfg


def get_credentials() -> tuple[int, str]:
    api_id_raw = os.getenv("TG_API_ID", "").strip()
    api_hash = os.getenv("TG_API_HASH", "").strip()

    if not api_id_raw or not api_hash:
        raise RuntimeError(
            "缺少 TG_API_ID / TG_API_HASH，请检查项目目录中的 .env。"
        )

    try:
        api_id = int(api_id_raw)
    except ValueError as exc:
        raise RuntimeError("TG_API_ID 必须是整数。") from exc

    return api_id, api_hash


def get_proxy(cfg: dict):
    """
    返回 Telethon 可直接使用的 PySocks 代理 tuple。

    格式：
      (proxy_type, host, port, rdns, username, password)

    未启用代理时返回 None。
    """
    pcfg = cfg.get("proxy", {}) or {}

    if not pcfg.get("enabled", False):
        return None

    proxy_type = str(pcfg.get("type", "socks5")).lower().strip()
    host = str(pcfg.get("host", "")).strip()
    port = int(pcfg.get("port", 0))
    rdns = bool(pcfg.get("rdns", True))

    username = str(pcfg.get("username", "") or "").strip() or None
    password = str(pcfg.get("password", "") or "").strip() or None

    if not host or not port:
        raise RuntimeError("proxy.enabled=true，但 proxy.host 或 proxy.port 未配置。")

    proxy_types = {
        "socks5": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "http": socks.HTTP,
    }

    if proxy_type not in proxy_types:
        raise RuntimeError(
            f"不支持的代理类型：{proxy_type}。支持 socks5 / socks4 / http。"
        )

    return (
        proxy_types[proxy_type],
        host,
        port,
        rdns,
        username,
        password,
    )


def proxy_description(cfg: dict) -> str:
    pcfg = cfg.get("proxy", {}) or {}
    if not pcfg.get("enabled", False):
        return "未启用"
    return (
        f"{pcfg.get('type', 'socks5')}://"
        f"{pcfg.get('host', '')}:{pcfg.get('port', '')}"
    )


def normalize_source(source):
    if isinstance(source, int):
        return source

    s = str(source).strip()
    if not s:
        return s

    s = re.sub(r"^https?://t\.me/", "", s, flags=re.I)
    s = s.split("?", 1)[0].strip("/")

    if s.startswith("@"):
        s = s[1:]

    if re.fullmatch(r"-?\d+", s):
        try:
            return int(s)
        except ValueError:
            pass

    return s


def safe_slug(value: str) -> str:
    value = str(value).strip()
    value = re.sub(r"[^\w.-]+", "_", value, flags=re.UNICODE)
    return value.strip("._") or "unknown"


def ensure_dirs():
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    Path(SESSION_PATH).parent.mkdir(parents=True, exist_ok=True)
