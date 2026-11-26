import asyncio
import json
import logging
import os
import shutil
import threading
import time

# uvloop（可选）：libuv 事件循环，CPU/延迟双优且更省内存；不可用时回退标准循环。
try:
    import uvloop
    uvloop.install()
except ImportError:
    uvloop = None

from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from telethon import TelegramClient, events
from telethon.errors import AuthKeyDuplicatedError

from .common import (
    CONFIG_PATH,
    local_stamp,
    utc_now,
    now_local,
    parse_utc,
    to_utc_db,
    DATA_DIR,
    DB_PATH,
    THUMBS_DIR,
    LIBRARY_DIR,
    TMP_DIR,
    SESSION_PATH,
    ensure_dirs,
    get_credentials,
    get_proxy,
    load_config,
    normalize_source,
    proxy_description,
    safe_slug,
)

from .admin import AdminServer
from .webapi import mount_admin_router, start_webapi
from .thumbs import configure_lazy_lane  # noqa: E402  M-18：懒缩略图专用通道
from .botproxy import start_botproxy
from .db import Database
from .limiter import DownloadLimiter
from . import redis_conn
from . import channel_guard
from .notify import TelegramNotify, BotNotifier
from .indexer import LibraryIndexer
from .phash import difference_hash, perceptual_hash, similar_hash_pairs
from .media_utils import ext_from_message, image_meta, is_image_message, sha256_file
from .runtime_utils import format_duration, format_size, current_memory_bytes, memory_limit_bytes


# =========================================================
# 日志
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s %(asctime)s] %(name)s: %(message)s",
)

log = logging.getLogger("tgcollector")


# =========================================================
# 初始化
# =========================================================

ensure_dirs()

CFG = load_config()

from . import tag_rules as _tag_rules
from . import shutdown as _shutdown
from . import ai_classify as _ai
from . import ai_metrics as _ai_metrics
from . import ai_validation as _ai_validation
from . import junk_detect as _junk

_RULE_CACHE = {"ts": 0.0, "rules": []}
_RULE_TTL = 10.0
_AI_CACHE = {"ts": 0.0, "cfg": None}
_AI_TTL = 10.0


def get_ai_classify_cfg():
    """带 TTL 缓存的 AI 分类配置（ai_classify 段 + 默认关键词）。"""
    import time as _time
    now = _time.monotonic()
    if now - _AI_CACHE["ts"] > _AI_TTL:
        try:
            from .common import load_config
            cfg = load_config().get("ai_classify", {}) or {}
            cfg.setdefault("enabled", True)
            cfg.setdefault("keywords", [])
        except Exception:
            log.warning('读取 AI 配置失败，保留上次有效配置', exc_info=True)
            return _AI_CACHE['cfg'] or {'enabled': False}
        _AI_CACHE["cfg"] = cfg
        _AI_CACHE["ts"] = now
    return _AI_CACHE["cfg"]


def get_tag_rules():
    """带 TTL 缓存的规则加载：规则改动后 10 秒内自动生效，免重启。"""
    import time as _time
    now = _time.monotonic()
    if now - _RULE_CACHE["ts"] > _RULE_TTL:
        try:
            from .common import load_config
            _RULE_CACHE["rules"] = _tag_rules.load_rules(load_config())
        except Exception:
            log.warning("标签规则配置加载失败，沿用旧规则", exc_info=True)
        _RULE_CACHE["ts"] = now
    return _RULE_CACHE["rules"]

API_ID, API_HASH = get_credentials()

PROXY = get_proxy(CFG)

RUNTIME_CFG = dict(CFG.get("runtime", {}) or {})
_CONFIG_STATE = {
    "mtime_ns": CONFIG_PATH.stat().st_mtime_ns if CONFIG_PATH.is_file() else 0,
}

def _backup_duplicated_session() -> None:
    """AuthKeyDuplicated 时备份失效的 session 文件，避免下次启动继续用已作废的 auth key。"""
    import glob
    # L-27：时间戳只取一次——改名和日志各取一次时，两者可能差一秒，排障对不上文件名。
    stamp = int(time.time())
    for p in glob.glob(SESSION_PATH + ".session*"):
        try:
            target = f"{p}.duplicated_{stamp}"
            os.replace(p, target)
            log.warning("已备份失效 session: %s -> %s", p, target)
        except Exception:
            log.exception("备份失效 session 失败: %s", p)


CONNECT_FAILURE_FILE = DATA_DIR / "connect_failure"

FATAL_CONNECT_ERRORS = (
    "AuthKeyDuplicated",
    "AUTH_KEY_UNREGISTERED",
    "SESSION_REVOKED",
    "AUTH_KEY_INVALID",
    "AUTH_KEY_PERM_EMPTY",
)


def _is_fatal_connect_error(error):
    """判断是否为不可重试的 session/密钥类永久错误。"""
    name = type(error).__name__
    text = str(error)
    for key in FATAL_CONNECT_ERRORS:
        if key.lower() in name.lower() or key.lower() in text.lower():
            return True
    return False


def _mark_connect_failure(count, fatal):
    """记录连接失败状态，供下次启动补发恢复告警 / 判断防死循环。"""
    try:
        CONNECT_FAILURE_FILE.write_text(
            "count={}\nfatal={}\ntime={}\n".format(
                int(count),
                "True" if fatal else "False",
                local_stamp(),
            ),
            encoding="utf-8",
        )
    except Exception:
        log.exception("写入连接失败标记失败")


def _consume_connect_failure():
    """读取并清除连接失败标记；返回 (count, fatal) 或 None。"""
    try:
        if not CONNECT_FAILURE_FILE.is_file():
            return None
        data = CONNECT_FAILURE_FILE.read_text(
            encoding="utf-8",
            errors="replace",
        )
        CONNECT_FAILURE_FILE.unlink(missing_ok=True)
    except Exception:
        log.exception("读取连接失败标记失败")
        return None
    count = 0
    fatal = False
    for line in data.splitlines():
        if line.startswith("count="):
            try:
                count = int(line.split("=", 1)[1] or 0)
            except Exception:
                count = 0
        elif line.startswith("fatal="):
            fatal = line.split("=", 1)[1].strip().lower() == "true"
    return count, fatal



DB = Database(DB_PATH)

CLIENT = TelegramClient(
    SESSION_PATH,
    API_ID,
    API_HASH,
    proxy=PROXY,
    # M-01：sequential_updates=True 会让上一条更新的 handler 返回后才派发下一条，
    # process_message 内含下载等待 → 一个频道的大图下载阻塞所有频道的消息派发，
    # PROCESS_SLOTS 的并发形同虚设。改默认 False，去重与并发已由
    # claim_process_slot + PROCESS_SLOTS 保证。
    sequential_updates=bool(
        RUNTIME_CFG.get("sequential_updates", False)
    ),
    entity_cache_limit=max(
        100,
        int(RUNTIME_CFG.get("entity_cache_limit", 256)),
    ),
)

CHANNEL_BY_ID = {}

# AdminServer 实例引用：自动清除失效频道源时经其安全写回 config.yaml
# （装配于 main()；admin 未启用时为 None，自动清除将跳过并告警）
ADMIN_SERVER = None

PROCESS_LOCK = asyncio.Lock()
PROCESS_INFLIGHT = set()
PROCESS_SLOT_LIMIT = max(
    1,
    int((CFG.get("download", {}) or {}).get("concurrency", 2) or 2),
)
class SlotLimiter:
    """并发闸：限额可在运行期改，改的是同一个对象而不是换一个 Semaphore（L-03）。

    换 `asyncio.Semaphore` 的坏处是已持锁的任务继续用旧闸、新任务用新闸，
    两批并发短暂叠加（把并发从 2 调到 4 的瞬间可能跑 6 个下载）。
    这里以「活跃数 vs 当前限额」判定，调大立即放行更多、调小不强行抢占。
    """

    def __init__(self, limit):
        self._limit = max(1, int(limit))
        self._active = 0
        self._cond = asyncio.Condition()

    @property
    def limit(self):
        return self._limit

    @property
    def active(self):
        return self._active

    async def acquire(self):
        async with self._cond:
            while self._active >= self._limit:
                await self._cond.wait()
            self._active += 1

    async def release(self):
        async with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify()

    async def reconfigure(self, limit):
        async with self._cond:
            self._limit = max(1, int(limit))
            self._cond.notify_all()

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, *exc_info):
        await self.release()


PROCESS_SLOTS = SlotLimiter(PROCESS_SLOT_LIMIT)


@asynccontextmanager
async def claim_process_slot(channel_key, message_id):
    """Deduplicate one message while allowing bounded cross-channel processing."""
    key = (str(channel_key), int(message_id))
    async with PROCESS_LOCK:
        claimed = key not in PROCESS_INFLIGHT
        if claimed:
            PROCESS_INFLIGHT.add(key)
    if not claimed:
        yield False
        return
    try:
        async with PROCESS_SLOTS:
            yield True
    finally:
        async with PROCESS_LOCK:
            PROCESS_INFLIGHT.discard(key)
HISTORY_LOCK = asyncio.Lock()
MAINTENANCE_LOCK = asyncio.Lock()
HEAVY_TASK_LOCK = asyncio.Lock()
DYNAMIC_TASKS = set()
NAMED_TASKS = {}
# 常驻后台任务登记表：任务名 -> task（L-12）。进程退出时按登记表统一取消。
RESIDENT_TASKS = {}

# 批次 7 · 优雅停机：状态机在 app/shutdown.py，这里只登记它需要的三样东西
# （任务名清单、取消入口 HEAVY_TASK_LOCK、长连接）。SHUTDOWN_GATE 一旦置位，
# 新任务不再受理、在途任务在下一个安全点收尾。
SHUTDOWN_GATE = _shutdown.ShutdownGate()
_MAIN_LOOP = None


def spawn_resident(coro, name):
    """启动一个常驻任务并登记，退出流程因此不需要再手工罗列它（L-12）。

    原写法是 main() 里 11 个 `asyncio.create_task(...)` 再逐个塞进一个局部列表：
    新增常驻任务只要忘了加进列表，它就会带着连接活到进程被强杀。
    """
    task = asyncio.create_task(coro, name=name)
    RESIDENT_TASKS[name] = task

    def _forget(done, key=name):
        if RESIDENT_TASKS.get(key) is done:
            RESIDENT_TASKS.pop(key, None)

    task.add_done_callback(_forget)
    return task

# 后台任务优雅取消钩子：label -> callable（设置任务自身的取消标志）。
# 未注册钩子的任务由 request_cancel 直接取消 asyncio task。
CANCEL_HOOKS = {}


def _load_background_jobs():
    path = DATA_DIR / "background-jobs.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        jobs = {str(x.get("label")): x for x in rows if isinstance(x, dict) and x.get("label")}
        for job in jobs.values():
            if job.get("state") in ("running", "queued"):
                job.update(state="interrupted", detail="容器重启时任务被中断，可重新提交")
        return jobs
    except FileNotFoundError:
        return {}  # 首次运行没有状态文件，属正常空状态
    except Exception as exc:
        # L-02：文件损坏/结构不符以前也返回 {}，面板空了却看不出原因。
        # 留一条日志，让「没有任务」和「状态文件读坏了」可区分。
        log.warning("读取后台任务状态失败（按空状态启动）：%s", exc, exc_info=True)
        return {}


def _persist_background_jobs():
    path = DATA_DIR / "background-jobs.json"
    temp = path.with_suffix(".tmp")
    try:
        rows = list(BACKGROUND_JOBS.values())[-50:]
        temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    except Exception:
        log.warning("后台任务状态持久化失败（重启后任务面板可能丢失运行标记）", exc_info=True)


BACKGROUND_JOBS = _load_background_jobs()

NOTIFIER = None


async def safe_notify(kind, *args):
    """统一安全通知：NOTIFIER 未初始化或发送失败都不影响主流程（仅记日志）。
    kind 为 TelegramNotify 的方法名：error / notify / send / reconnect。
    返回底层发送结果（失败/未初始化为 False），需要回退通道时可用。"""
    if NOTIFIER is None:
        return False
    try:
        return await getattr(NOTIFIER, kind)(*args)
    except Exception:
        log.warning("通知发送失败", exc_info=True)
        return False


BOT_NOTIFIER = BotNotifier(CFG)

INDEXER = LibraryIndexer(
    LIBRARY_DIR
)

DOWNLOAD_LIMITER = DownloadLimiter(
    CFG.get('download', {})
)

CURRENT_DC = None

STARTED_MONOTONIC = time.monotonic()


async def wait_for_background_resources(label=None, cancelled=lambda: False):
    from .runtime_utils import background_block_reason, working_memory_bytes, memory_limit_bytes
    from .model_runtime import release_all
    while True:
        if cancelled():
            return
        reason = background_block_reason(bool(PROCESS_INFLIGHT), working_memory_bytes(), memory_limit_bytes())
        if not reason:
            if label in BACKGROUND_JOBS and BACKGROUND_JOBS[label].get('state') == 'queued':
                BACKGROUND_JOBS[label].update(state='running', detail='正在执行')
                _persist_background_jobs()
            return
        if label in BACKGROUND_JOBS:
            previous = BACKGROUND_JOBS[label]
            if previous.get('detail') != reason:
                previous.update(state='queued', detail=reason)
                _persist_background_jobs()
        await asyncio.to_thread(release_all)
        await asyncio.sleep(5)


def start_background(coroutine, label=None, heavy=False, cancel_hook=None):
    if SHUTDOWN_GATE.reject(BACKGROUND_JOBS, label, persist=_persist_background_jobs,
                            stamp=local_stamp):
        # 停机中不再接单：协程直接关掉（否则它永远悬在「created but never awaited」），
        # 状态写成 cancelled，面板上能看到「容器正在停机」而不是空白或「正在执行」。
        coroutine.close()
        log.info("停机中，拒绝新的后台任务：%s", label or "未命名")
        return None
    existing = NAMED_TASKS.get(label) if label else None
    if existing is not None and not existing.done():
        coroutine.close()
        return existing
    async def runner():
        if label and cancel_hook is not None:
            CANCEL_HOOKS[label] = cancel_hook
        if label:
            BACKGROUND_JOBS[label] = {
                "label": label,
                "state": "queued" if heavy and HEAVY_TASK_LOCK.locked() else "running",
                "detail": "等待其他重任务完成" if heavy and HEAVY_TASK_LOCK.locked() else "正在执行",
                "time": local_stamp(),
            }
            _persist_background_jobs()
        try:
            if heavy:
                await wait_for_background_resources(label, cancelled=SHUTDOWN_GATE.requested)
                if SHUTDOWN_GATE.requested():
                    # 排队等锁期间收到停机：任务体一次都没跑过，标 cancelled 而不是
                    # 让它插到停机流程中间去写盘。
                    coroutine.close()
                    SHUTDOWN_GATE.reject(BACKGROUND_JOBS, label, detail="容器停机时仍在排队",
                                         persist=_persist_background_jobs, stamp=local_stamp)
                    return None
                async with HEAVY_TASK_LOCK:
                    if SHUTDOWN_GATE.requested():
                        coroutine.close()
                        SHUTDOWN_GATE.reject(BACKGROUND_JOBS, label, detail="容器停机时仍在排队",
                                             persist=_persist_background_jobs, stamp=local_stamp)
                        return None
                    if label:
                        BACKGROUND_JOBS[label].update(state="running", detail="正在执行")
                        _persist_background_jobs()
                    # M-03：重任务的 to_thread 一旦开跑，task.cancel() 只能打断
                    # 「等待」，打断不了线程本身——而 async with 会立刻放锁，下一个
                    # 重任务随即进场，两个全库计算叠加，互斥形同失效。shield 让
                    # coroutine 脱离本次取消，等它真跑完再放锁（同 ai_jobs.classify_pending）。
                    work = asyncio.ensure_future(coroutine)
                    try:
                        result = await asyncio.shield(work)
                    except asyncio.CancelledError:
                        await work
                        raise
            else:
                result = await coroutine
        except asyncio.CancelledError:
            coroutine.close()
            if label:
                BACKGROUND_JOBS[label].update(
                    state="cancelled",
                    detail="任务已取消",
                )
                _persist_background_jobs()
            raise
        except Exception as error:
            log.exception("后台任务失败：%s", label or "未命名任务")
            if label:
                BACKGROUND_JOBS[label].update(
                    state="error",
                    detail=str(error)[:300],
                    time=local_stamp(),
                )
                _persist_background_jobs()
            await safe_notify(
                "error",
                f"后台任务失败：{label or '未命名任务'}",
                repr(error),
            )
            return None
        else:
            if label:
                outcome = result if isinstance(result, dict) else {}
                state = outcome.get('state')
                if state not in ('ok', 'partial', 'error', 'paused', 'cancelled'):
                    state = 'error' if outcome.get('failed') or outcome.get('deleted') == -1 else 'ok'
                BACKGROUND_JOBS[label].update(state=state,
                    detail=outcome.get('detail') or ('执行完成' if state == 'ok' else '请查看任务日志'),
                    time=local_stamp())
                _persist_background_jobs()
            return result

    task = asyncio.create_task(runner())
    if label:
        NAMED_TASKS[label] = task
        def forget(completed):
            if NAMED_TASKS.get(label) is completed:
                NAMED_TASKS.pop(label, None)
            CANCEL_HOOKS.pop(label, None)
        task.add_done_callback(forget)
    DYNAMIC_TASKS.add(task)
    task.add_done_callback(DYNAMIC_TASKS.discard)
    return task

def request_cancel(label):
    """请求取消后台任务：优先任务自带优雅取消钩子，否则取消 asyncio task。

    返回 True 表示已受理；任务不存在或已结束返回 False。
    """
    job = BACKGROUND_JOBS.get(label)
    task = NAMED_TASKS.get(label)
    if job is None or task is None or task.done():
        return False
    hook = CANCEL_HOOKS.get(label)
    if hook is not None:
        try:
            hook()
        except Exception:
            log.warning("任务取消钩子执行失败：%s", label, exc_info=False)
    else:
        task.cancel()
    job.update(state="cancelling", detail="正在取消…")
    _persist_background_jobs()
    return True


# =========================================================
# 优雅停机（批次 7）——状态机在 app/shutdown.py，这里只做接线
# =========================================================

def begin_shutdown(reason=""):
    """停机第一步：置标志、请已在途任务收尾、请求断开 Telegram 主连接。

    重入（`docker stop` 之后又手动 kill）返回 False 且不做任何事；等待在
    `main()` 的 finally 里做，回调里不阻塞事件循环。
    """
    return SHUTDOWN_GATE.begin(
        reason=reason,
        job_names=list(NAMED_TASKS),
        cancel_job=request_cancel,
        disconnect=lambda: CLIENT.disconnect(),
        loop=_MAIN_LOOP,
    )


def install_shutdown_handlers(loop):
    """接住 SIGTERM/SIGINT 并记下主循环引用，返回实际接管的信号名列表。

    容器里没有任何人替我们处理信号：uvicorn 跑在后台线程（`app/webapi.py` 的
    start_webapi，它的 capture_signals 只在主线程安装）、telethon 1.45 的
    run_until_disconnected 也不挂处理器；compose 的 `init: true` 让 docker-init 把
    SIGTERM 转发给主线程，主线程仍是 SIG_DFL → 进程立刻以 143 退出，finally 里的
    清理一行都跑不到（2026-11-26 实测 0.643s / 退出码 143）。
    """
    global _MAIN_LOOP
    _MAIN_LOOP = loop
    return SHUTDOWN_GATE.install(loop)


# =========================================================
# 容量格式化
# =========================================================

# =========================================================
# 获取启用频道
# =========================================================

def enabled_channel_entries():

    result = []

    for item in CFG.get("channels", []):

        if not item.get(
            "enabled",
            True,
        ):
            continue

        category = safe_slug(
            item.get(
                "category",
                "uncategorized",
            )
        )

        for source in item.get(
            "sources",
            [],
        ):

            result.append(
                {
                    "name": (
                        item.get("name")
                        or category
                    ),
                    "category": category,
                    "source": normalize_source(
                        source
                    ),
                    "download": dict(
                        item.get("download", {}) or {}
                    ),
                }
            )

    return result


def effective_download_config(info):
    config = dict(CFG.get("download", {}) or {})
    config.update(info.get("download", {}) or {})
    return config


# =========================================================
# 判断 Telegram 消息是不是图片
# =========================================================

# =========================================================
# 获取图片扩展名
# =========================================================

# =========================================================
# SHA256
# =========================================================

def output_filename(message, info, digest, ext, hash_length=12):
    download_cfg = CFG.get('download', {})
    base = safe_slug(info['name'])

    if download_cfg.get('keep_original_filename', False):
        original = getattr(getattr(message, 'file', None), 'name', None)
        if original:
            original_path = Path(original)
            base = safe_slug(original_path.stem)
            original_ext = original_path.suffix.lower()
            if original_ext and len(original_ext) <= 8:
                ext = original_ext

    return f'{base}_{message.id}_{digest[:hash_length]}{ext}'


def cleanup_message_temp(channel_key, message_id):
    base = f'{safe_slug(channel_key)}_{message_id}'
    for path in TMP_DIR.glob(base + '*'):
        if path.name != base and not path.name.startswith(base + '.'):
            continue
        try:
            path.unlink()
        except OSError:
            pass


async def download_media_with_retry(message, tmp_base, channel_key, cfg):
    attempts = max(1, int(cfg.get('retry_attempts', 3) or 1))
    backoff = max(0.0, float(cfg.get('retry_backoff_seconds', 3) or 0))

    for attempt in range(1, attempts + 1):
        await DOWNLOAD_LIMITER.wait()
        try:
            return await message.download_media(file=str(tmp_base))
        except asyncio.CancelledError:
            raise
        except AuthKeyDuplicatedError:
            log.error(
                "采集器 session 因被多个 IP 同时使用，已被 Telegram 判定失效（AuthKeyDuplicated）。"
                "旧 session 已自动备份，请到 Web API 的 /tg/login 页面重新登录新账号。"
            )
            _backup_duplicated_session()
            # 退出重试，走下方“未授权”引导登录流程，避免无限重试
            break
        except Exception:
            cleanup_message_temp(channel_key, message.id)
            if attempt >= attempts:
                raise
            delay = backoff * (2 ** (attempt - 1))
            log.warning(
                '下载失败，将在 %.1f 秒后重试 (%s/%s)',
                delay,
                attempt,
                attempts,
            )
            if delay:
                await asyncio.sleep(delay)


# =========================================================
# 获取图片信息
# =========================================================

# =========================================================
# 处理单条 Telegram 图片
# =========================================================

def _resolve_library_path(category_dir, message, info, digest, ext):
    """在 category_dir 下为新图选定不冲突的最终路径（同步，供 to_thread 调用）。

    同名冲突时加长哈希前缀而不是覆盖既有图库文件：digest 相同前缀却不同
    内容的概率趋近于零，但一旦发生覆盖会静默损坏另一条 DB 记录指向的文件。
    若全长 sha256 仍同名，视为同一内容的重复入库（sha 去重漏网），返回 None
    由调用方丢弃临时文件。
    """
    final_path = category_dir / output_filename(
        message,
        info,
        digest,
        ext,
    )

    hash_length = 12
    while final_path.exists() and hash_length < 64:
        hash_length = min(hash_length * 2 + 8, 64)
        final_path = category_dir / output_filename(
            message,
            info,
            digest,
            ext,
            hash_length=hash_length,
        )

    if final_path.exists():
        return None
    return final_path


async def process_message(
    message,
    info: dict,
    channel_key: str,
    channel_title: str,
):

    if not is_image_message(message):

        return

    async with claim_process_slot(channel_key, message.id) as claimed:

        if not claimed:

            return

        if DB.is_processed(
            channel_key,
            message.id,
        ):

            return

        tmp_base = (
            TMP_DIR
            / (
                f"{safe_slug(channel_key)}"
                f"_{message.id}"
            )
        )

        try:

            download_cfg = effective_download_config(info)

            max_size = int(
                float(download_cfg.get('max_size_mb', 0) or 0)
                * 1024 * 1024
            )
            remote_size = int(
                getattr(getattr(message, "file", None), "size", 0) or 0
            )
            if max_size and remote_size and remote_size > max_size:
                DB.mark_processed(
                    channel_key,
                    message.id,
                    "skipped",
                    "too large by remote metadata",
                )
                return

            downloaded = await download_media_with_retry(
                message,
                tmp_base,
                channel_key,
                download_cfg,
            )

            if not downloaded:

                # AuthKeyDuplicated 会静默返回 None（session 已失效待重登），
                # 显式标记为 error 而不是伪装成普通空下载跳过，
                # 避免永久性故障混进"可重试"错误面板。
                DB.mark_processed(
                    channel_key,
                    message.id,
                    "error",
                    (
                        "session 失效（AuthKeyDuplicated），"
                        "请到 /tg/login 重新登录"
                    ),
                )

                return

            tmp_path = Path(
                downloaded
            )

            size_bytes = (
                tmp_path
                .stat()
                .st_size
            )

            if max_size and size_bytes > max_size:
                tmp_path.unlink(missing_ok=True)
                DB.mark_processed(
                    channel_key,
                    message.id,
                    'skipped',
                    'too large by bytes',
                )
                return

            # ---------------------------------------------
            # 文件大小过滤
            # ---------------------------------------------

            min_size = (
                int(
                    download_cfg.get(
                        "min_size_kb",
                        0,
                    )
                )
                * 1024
            )

            if size_bytes < min_size:

                tmp_path.unlink(
                    missing_ok=True
                )

                DB.mark_processed(
                    channel_key,
                    message.id,
                    "skipped",
                    "too small by bytes",
                )

                return

            # ---------------------------------------------
            # SHA256
            # ---------------------------------------------

            digest = (
                await asyncio.to_thread(
                    sha256_file,
                    tmp_path,
                )
            )

            if DB.sha_exists(digest):

                tmp_path.unlink(
                    missing_ok=True
                )

                DB.mark_processed(
                    channel_key,
                    message.id,
                    "duplicate",
                    "sha256",
                )

                log.info(
                    "重复图片 SHA256：%s message=%s",
                    channel_title,
                    message.id,
                )

                return

            # ---------------------------------------------
            # 图片尺寸 / pHash
            # ---------------------------------------------

            try:

                (
                    width,
                    height,
                    phash_value,
                    dhash_value,
                ) = await asyncio.to_thread(
                    image_meta,
                    tmp_path,
                    int(download_cfg.get('max_pixels', 0) or 0),
                    bool(download_cfg.get('phash_enabled', True)),
                    bool(download_cfg.get('dhash_enabled', True)),
                )

            except (
                UnidentifiedImageError,
                OSError,
                ValueError,
            ) as error:

                tmp_path.unlink(
                    missing_ok=True
                )

                DB.mark_processed(
                    channel_key,
                    message.id,
                    "skipped",
                    f"invalid image: {error}",
                )

                return

            # ---------------------------------------------
            # 图片宽高过滤
            # ---------------------------------------------

            min_width = int(
                download_cfg.get(
                    "min_width",
                    0,
                )
            )

            min_height = int(
                download_cfg.get(
                    "min_height",
                    0,
                )
            )

            if (
                width < min_width
                or height < min_height
            ):

                tmp_path.unlink(
                    missing_ok=True
                )

                DB.mark_processed(
                    channel_key,
                    message.id,
                    "skipped",
                    (
                        "too small by "
                        "dimensions"
                    ),
                )

                return

            # ---------------------------------------------
            # pHash 去重
            # ---------------------------------------------

            if download_cfg.get(
                "phash_enabled",
                True,
            ):

                phash_threshold = int(
                    download_cfg.get(
                        "phash_distance",
                        5,
                    )
                )

                dhash_threshold = int(
                    download_cfg.get(
                        "dhash_distance",
                        6,
                    )
                )

                # pHash/dHash 必须命中同一张已存图片才判重复（含删除墓碑）；
                # 全库比对放线程池，避免大图库时阻塞事件循环
                if await asyncio.to_thread(
                    DB.hashes_match,
                    phash_value,
                    dhash_value,
                    phash_threshold,
                    dhash_threshold,
                ):

                    tmp_path.unlink(
                        missing_ok=True
                    )

                    DB.mark_processed(
                        channel_key,
                        message.id,
                        "duplicate",
                        f"hash<={phash_threshold}/{dhash_threshold}",
                    )

                    log.info(
                        "重复图片 hash：%s message=%s",
                        channel_title,
                        message.id,
                    )

                    return

            # ---------------------------------------------
            # 创建分类目录
            # ---------------------------------------------

            category = info[
                "category"
            ]

            category_dir = (
                LIBRARY_DIR
                / category
            )

            category_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            # ---------------------------------------------
            # 文件扩展名
            # ---------------------------------------------

            ext = ext_from_message(
                message,
                tmp_path,
            )

            # H-06：路径探测（exists 循环）与移动（跨设备时退化为整文件拷贝）
            # 都是同步 IO，整体挪到线程池执行，不再阻塞事件循环。
            # M-24：先落 <name>.partial 再同目录 os.replace 原子改名，
            # 跨设备拷贝中断时图库只留 .partial 残件（iter_library_files
            # 会忽略），不会出现指向截断文件的“正常”文件名。
            final_path = await asyncio.to_thread(
                _resolve_library_path,
                category_dir,
                message,
                info,
                digest,
                ext,
            )

            if final_path is None:

                tmp_path.unlink(
                    missing_ok=True
                )

                DB.mark_processed(
                    channel_key,
                    message.id,
                    "duplicate",
                    "duplicate sha256 (filename collision)",
                )

                log.info(
                    "重复图片 sha256 文件名冲突：%s message=%s",
                    channel_title,
                    message.id,
                )

                return

            staged_path = final_path.with_name(
                final_path.name + ".partial"
            )

            await asyncio.to_thread(
                shutil.move,
                str(tmp_path),
                str(staged_path),
            )

            await asyncio.to_thread(
                os.replace,
                str(staged_path),
                str(final_path),
            )

            relative_path = (
                final_path
                .relative_to(
                    LIBRARY_DIR
                )
                .as_posix()
            )

            # ---------------------------------------------
            # Telegram 消息时间
            # ---------------------------------------------

            message_date = getattr(
                message,
                "date",
                None,
            )

            # M-32/M-20：message_date 落库统一为 UTC 无偏移串（与 SQLite
            # CURRENT_TIMESTAMP 同格式），gallery_query 的
            # substr(COALESCE(message_date, created_at),1,10) 不再靠"两种格式碰巧同前缀"。
            if message_date:
                message_date = to_utc_db(message_date)

            # ---------------------------------------------
            # 数据库入库
            # ---------------------------------------------

            try:
                auto_tags = _tag_rules.match_tags(
                    get_tag_rules(),
                    category=category,
                    channel_key=channel_key,
                    message_date=message_date or "",
                    width=width or 0,
                    height=height or 0,
                    size_bytes=size_bytes or 0,
                )
                rule_tags = list(auto_tags)
                # AI runs after durable ingestion in the independent queue.
                DB.save_image_and_mark_processed(
                    category=category,
                    channel_key=channel_key,
                    channel_title=channel_title,
                    message_id=message.id,
                    message_date=message_date,
                    file_path=relative_path,
                    sha256=digest,
                    phash=phash_value,
                    dhash=dhash_value,
                    width=width,
                    height=height,
                    size_bytes=size_bytes,
                    tags=",".join(auto_tags),
                    # 新图先入库，AI 队列按版本和重试状态处理
                    ai_scanned=0,
                    tag_sources={"rule": rule_tags},
                )
                # 新图入库后自动触发垃圾图增量扫描（未点「完成」前持续累计）
                try:
                    maybe_auto_scan_junk()
                except Exception:
                    log.warning("垃圾图增量扫描触发失败", exc_info=True)
            except Exception:
                final_path.unlink(missing_ok=True)
                raise
            

            try:
                await DOWNLOAD_LIMITER.record_download()
            except Exception:
                pass

            log.info(
                "已入库 [%s] %s (%sx%s)",
                category,
                relative_path,
                width,
                height,
            )
        
            

        except Exception as error:

            # ---------------------------------------------
            # 清理临时文件
            # ---------------------------------------------

            cleanup_message_temp(
                channel_key,
                message.id,
            )

            DB.mark_processed(
                channel_key,
                message.id,
                "error",
                repr(error),
            )

            log.exception(
                (
                    "处理消息失败 "
                    "channel=%s "
                    "message=%s"
                ),
                channel_key,
                message.id,
            )

            # ---------------------------------------------
            # 错误通知
            # ---------------------------------------------

            await safe_notify(
                "error",
                "图片处理失败",
                (
                    f"频道："
                    f"{channel_title}\n"
                    f"Channel ID："
                    f"{channel_key}\n"
                    f"Message ID："
                    f"{message.id}\n"
                    f"错误："
                    f"{repr(error)}"
                ),
            )


# =========================================================
# 解析 Telegram 频道
# =========================================================

async def resolve_channels():

    # M-02：先在局部 new_map 里完成全部解析，循环结束后原子替换全局
    # CHANNEL_BY_ID。原实现先 clear 再逐频道 await get_entity，窗口期内
    # 到达的新消息查不到频道（on_new_message 按 CHANNEL_BY_ID 路由）
    # 会被静默丢弃。
    new_map = {}

    entries = (
        enabled_channel_entries()
    )

    if not entries:

        log.warning(
            (
                "config.yaml "
                "中没有启用的频道。"
            )
        )

        CHANNEL_BY_ID.clear()
        return

    resolved_count = 0
    # L-16：整轮解析共用一本计数账，结束后一次性落盘（原来每频道读+写各一次）。
    guard_ledger = channel_guard.FailureLedger(DATA_DIR)

    for info in entries:

        source = info[
            "source"
        ]

        try:

            entity = (
                await CLIENT.get_entity(
                    source
                )
            )

            entity_id = int(
                entity.id
            )

            title = (
                getattr(
                    entity,
                    "title",
                    None,
                )
                or getattr(
                    entity,
                    "username",
                    None,
                )
                or str(
                    entity_id
                )
            )

            resolved = dict(
                info
            )

            resolved.update(
                {
                    "entity":
                        entity,

                    "entity_id":
                        entity_id,

                    "channel_key":
                        str(
                            entity_id
                        ),

                    "channel_title":
                        title,
                }
            )

            if entity_id in new_map:
                previous = new_map[entity_id]
                log.error(
                    "频道重复配置：%s 同时属于 %s 和 %s，保留前者",
                    title,
                    previous["category"],
                    resolved["category"],
                )
                await safe_notify(
                    "error",
                    "频道重复配置",
                    (
                        f"频道：{title}\n"
                        f"分类：{previous['category']} / {resolved['category']}"
                    ),
                )
                continue

            new_map[
                entity_id
            ] = resolved

            guard_ledger.record_success(source)
            resolved_count += 1

            log.info(
                (
                    "频道已解析："
                    "%s -> %s [%s]"
                ),
                source,
                title,
                info["category"],
            )

        except Exception as error:

            error_kind = channel_guard.classify_error(error)
            fail_count = guard_ledger.record_failure(source, repr(error))

            log.exception(
                (
                    "无法解析频道 %r（%s，连续第 %d 次），"
                    "请确认 TG 账号已加入"
                    "该频道且 source 正确。"
                ),
                source,
                error_kind,
                fail_count,
            )

            await safe_notify(
                "error",
                "频道解析失败",
                (
                    f"频道：{source}\n"
                    f"错误：{repr(error)}\n"
                    f"连续失败：{fail_count} 次"
                ),
            )

    # L-16：本轮计数一次性落盘，且放到工作线程——NAS 卡住时不会把主循环一起拖住，
    # 后面的 prune 判定要继续读这份最新计数。
    await asyncio.to_thread(guard_ledger.flush)

    # ── 失效频道源自动清除 ─────────────────────────────
    # M-02：原子替换——clear 与 update 之间无 await，事件循环不会观察到中间态
    CHANNEL_BY_ID.clear()
    CHANNEL_BY_ID.update(new_map)

    # 健康轮守卫：本轮至少 1 个 source 解析成功才判定（全失败 = 网络/代理故障，
    # 不能作为频道失效的证据）。达到连续失败阈值的 source 经
    # AdminServer._update_config 安全写回（备份 + dump 回验 + 热更）移除。
    runtime_cfg = CFG.get("runtime", {}) or {}
    if not bool(runtime_cfg.get("auto_prune_channels", True)):
        return
    threshold = max(2, int(runtime_cfg.get("auto_prune_threshold", 3)))
    counters = channel_guard.load_failures(DATA_DIR)
    if not counters or resolved_count < 1:
        return
    candidates = channel_guard.prune_candidates(counters, threshold)
    if not candidates:
        return
    await auto_prune_dead_sources(candidates, counters, threshold)


_AUTO_PRUNE_RUNNING = False


async def _clear_guard_counters(candidates):
    """一批候选合并成「读一次 + 写一次」，且写盘不在事件循环上（L-16）。"""
    ledger = channel_guard.FailureLedger(DATA_DIR)
    for source in candidates:
        ledger.record_success(source)
    await asyncio.to_thread(ledger.flush)


async def auto_prune_dead_sources(candidates, counters, threshold):
    """把连续解析失败的 source 从 config.yaml 安全移除并通知。

    写回走 AdminServer._update_config（备份 + dump 回验 + fsync），完成后
    _notify_config_changed → apply_runtime_config 从磁盘重读配置并重解析。
    计数器在写回之前清除：嵌套的重解析不会再把这批 source 视为候选，
    避免递归（_update_config 的热更回调会阻塞等待主循环，递归会把
    整条链拖到 future.result 超时）。
    """
    global _AUTO_PRUNE_RUNNING
    if _AUTO_PRUNE_RUNNING:
        log.info("自动清除已在进行中，跳过嵌套触发")
        return
    server = ADMIN_SERVER
    if server is None:
        log.warning(
            "检测到 %d 个连续失效频道源，但管理台未启用（无法安全写回 config.yaml），跳过自动清除：%s",
            len(candidates),
            ", ".join(candidates),
        )
        return

    # 预检：候选可能已被用户手动移出配置，此时只需清计数器，不动配置
    dead_keys = {str(source) for source in candidates}
    still_present = any(
        channel_guard.normalize(source) in dead_keys
        for group in (load_config().get("channels") or [])
        for source in (group.get("sources") or [])
    )
    if not still_present:
        log.info("自动清除候选已不在配置中（用户手动移除），仅清除计数器：%s", ", ".join(candidates))
        await _clear_guard_counters(candidates)
        return

    _AUTO_PRUNE_RUNNING = True
    try:
        # 先清计数器：写回触发的嵌套重解析不再把这批 source 视为候选；
        # 写回失败时计数从零重新累计（下一轮失败会重建），可接受。
        await _clear_guard_counters(candidates)

        report_cell = {}

        def _mutator(config):
            # _update_config 序列化的是传入的 config 本身（mutator 需就地修改），
            # 这里把修剪后的 channels 表写回传入字典。
            new_config, removed, disabled_groups = channel_guard.prune_dead_sources(config, candidates)
            config["channels"] = new_config.get("channels")
            report_cell["report"] = (removed, disabled_groups)

        try:
            await asyncio.to_thread(server._update_config, _mutator)
        except Exception:
            log.exception("自动清除失效频道源失败（config.yaml 未变更）")
            await safe_notify("error", "失效频道自动清除失败", "写回 config.yaml 时出错，已保留原配置。")
            return

        removed, disabled_groups = report_cell.get("report") or ([], [])
        if not removed:
            log.info("自动清除写回完成，但候选已不在配置中（可能被并发修改）")
            return
        detail_lines = [
            f"• {source}（连续 {int((counters.get(str(source)) or {}).get('count') or threshold)} 次解析失败）"
            for source in removed
        ]
        if disabled_groups:
            detail_lines.append("分组因无剩余来源已停用：" + "、".join(disabled_groups))
        detail_lines.append("可从 config-backups 恢复（保留最近 10 份）。")
        log.warning("已自动移除失效频道源：%s", ", ".join(removed))
        await safe_notify(
            "send",
            "🟠 已自动移除失效频道源\n\n" + "\n".join(detail_lines),
        )
    finally:
        _AUTO_PRUNE_RUNNING = False


async def apply_runtime_config(channels=None):
    """Atomically refresh the in-memory configuration after an admin save."""
    fresh = load_config()
    channels_changed = fresh.get("channels", []) != CFG.get("channels", [])
    CFG.clear()
    CFG.update(fresh)
    RUNTIME_CFG.clear()
    RUNTIME_CFG.update(CFG.get("runtime", {}) or {})
    # M-18：懒缩略图专用通道的规模跟着 runtime.thumb_workers 走
    configure_lazy_lane(thumb_workers())
    DOWNLOAD_LIMITER.reconfigure(CFG.get("download", {}) or {})
    _AI_CACHE.update(ts=0.0, cfg=None)
    _RULE_CACHE.update(ts=0.0, rules=[])
    # 下载并发数热更新：闸在导入时按旧配置创建，不重设的话该设置只能靠重启生效。
    global PROCESS_SLOT_LIMIT
    slots = max(1, int((CFG.get("download", {}) or {}).get("concurrency", 2) or 2))
    if slots != PROCESS_SLOT_LIMIT:
        PROCESS_SLOT_LIMIT = slots
        # L-03：改同一个闸的限额，不再换一个 Semaphore。
        await PROCESS_SLOTS.reconfigure(slots)
        log.info("下载并发数已调整为 %s", slots)
    try:
        _CONFIG_STATE["mtime_ns"] = CONFIG_PATH.stat().st_mtime_ns
    except OSError:
        pass
    if channels is not None or channels_changed:
        await resolve_channels()
        # L-03：补采只在频道表真的变了以后跑。以前任何一次保存（改并发数、改关键词）
        # 都会起一轮全量历史扫描——靠 cursor 兜住不重复下载，但白扫一遍旧消息。
        if channels_changed:
            start_background(download_history(), "配置补采")


async def config_watch_task():
    """Apply valid external config edits without replacing the last good snapshot."""
    while True:
        await asyncio.sleep(10)
        try:
            mtime_ns = CONFIG_PATH.stat().st_mtime_ns
            if mtime_ns != _CONFIG_STATE["mtime_ns"]:
                await apply_runtime_config()
                log.info("运行配置已热更新")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("配置热更新失败，继续使用上次有效配置")


# =========================================================
# 新消息监听
# =========================================================

@CLIENT.on(
    events.NewMessage
)
async def on_new_message(event):

    try:

        # 优先用事件自带的 chat_id（本地解析，无需网络请求）；
        # 仅在缺失时才回退 get_chat()，避免代理波动时整条新消息丢失。
        chat_id = getattr(event, "chat_id", None)
        if chat_id is None:
            peer = getattr(event.message, "peer_id", None)
            if peer is not None:
                chat_id = (
                    getattr(peer, "channel_id", None)
                    or getattr(peer, "chat_id", None)
                    or getattr(peer, "user_id", None)
                )
        if chat_id is None:
            try:
                chat = await event.get_chat()
                chat_id = getattr(chat, "id", None)
            except Exception:
                chat_id = None

        if chat_id is None:

            return

        info = CHANNEL_BY_ID.get(
            int(chat_id)
        )

        if not info:

            return

        await process_message(
            event.message,
            info,
            info["channel_key"],
            info["channel_title"],
        )

    except Exception as error:

        log.exception(
            "新消息处理失败"
        )

        await safe_notify(
            "error",
            "新消息监听异常",
            repr(error),
        )


# =========================================================
# 历史补采
# =========================================================

async def retry_failed_messages(limit=20):
    active_channel_keys = [str(channel_key) for channel_key in CHANNEL_BY_ID]
    rows = list(
        DB.recent_errors(
            limit=max(1, int(limit)),
            channel_keys=active_channel_keys,
        )
    )
    attempted = 0

    for row in rows:
        try:
            info = CHANNEL_BY_ID.get(int(row["channel_key"]))
        except (TypeError, ValueError):
            info = None

        if not info:
            continue

        try:
            message = await CLIENT.get_messages(
                info["entity"],
                ids=int(row["message_id"]),
            )
            if not message:
                continue
            attempted += 1
            await process_message(
                message,
                info,
                info["channel_key"],
                info["channel_title"],
            )
        except Exception:
            log.exception(
                "重试失败消息异常 channel=%s message=%s",
                row["channel_key"],
                row["message_id"],
            )

    return attempted


async def download_history():
    async with HISTORY_LOCK:
        await _download_history_once()


async def _download_history_once():

    download_cfg = CFG.get(
        "download",
        {},
    )

    if not download_cfg.get(
        "history_enabled",
        True,
    ):

        log.info(
            "历史补采未开启"
        )

        return

    retried = await retry_failed_messages(
        download_cfg.get("retry_error_limit", 20)
    )
    if retried:
        log.info("已重新尝试 %s 条失败消息", retried)

    for info in list(
        CHANNEL_BY_ID.values()
    ):

        channel_key = info["channel_key"]
        batch_limit = int(
            effective_download_config(info).get("history_limit", 1000)
        )
        telethon_limit = (
            None
            if batch_limit == 0
            else max(1, batch_limit)
        )
        cursor = DB.history_cursor(channel_key)
        first_scan = cursor <= 0

        log.info(
            (
                "开始补采历史：%s，"
                "cursor=%s，batch=%s"
            ),
            info[
                "channel_title"
            ],
            cursor,
            (
                "不限"
                if batch_limit == 0
                else batch_limit
            ),
        )

        try:

            while True:
                count = 0
                max_seen = cursor
                arguments = {
                    "limit": telethon_limit,
                }
                if not first_scan:
                    arguments.update(
                        {
                            "min_id": cursor,
                            "reverse": True,
                        }
                    )

                async for message in CLIENT.iter_messages(
                    info["entity"],
                    **arguments,
                ):
                    count += 1
                    max_seen = max(max_seen, int(message.id))

                    if is_image_message(message):
                        await process_message(
                            message,
                            info,
                            channel_key,
                            info["channel_title"],
                        )

                if max_seen > cursor:
                    DB.update_history_cursor(channel_key, max_seen)
                    cursor = max_seen

                if (
                    first_scan
                    or telethon_limit is None
                    or count < telethon_limit
                    or count == 0
                ):
                    break

                first_scan = False
                await asyncio.sleep(0)

            log.info(
                "历史补采完成：%s，cursor=%s",
                info[
                    "channel_title"
                ],
                cursor,
            )

        except Exception as error:

            log.exception(
                "历史补采失败：%s",
                info[
                    "channel_title"
                ],
            )

            await safe_notify(
                "error",
                "历史补采失败",
                (
                    f"频道："
                    f"{info['channel_title']}\n"
                    f"错误："
                    f"{repr(error)}"
                ),
            )


# =========================================================
# 发送日报
# =========================================================

async def send_daily_report():

    if NOTIFIER is None:

        return False

    try:

        summary = (
            DB.today_summary()
        )

        saved = summary["saved_count"]

        duplicate = summary["duplicate"]

        failed = summary["failed"]

        saved_bytes = summary["saved_bytes"]

        category_rows = (
            DB.today_category_stats()
        )

        channel_rows = (
            DB.today_channel_stats()
        )

        # ---------------------------------------------
        # 分类统计
        # ---------------------------------------------

        category_stats = []

        for row in category_rows:

            category_stats.append(
                (
                    row["category"],
                    row["count"],
                )
            )

        # ---------------------------------------------
        # 来源频道统计
        # ---------------------------------------------

        channel_stats = []

        for row in channel_rows:

            title = (
                row[
                    "channel_title"
                ]
                or "未知频道"
            )

            channel_stats.append(
                (
                    title,
                    row["count"],
                )
            )

        # ---------------------------------------------
        # 图库总统计
        # ---------------------------------------------

        total_stats = (
            DB.stats()
        )

        sent = await NOTIFIER.daily(
            report_date=now_local().strftime("%Y-%m-%d"),
            saved=saved,
            saved_size=format_size(saved_bytes),
            duplicate=duplicate,
            failed=failed,
            category_stats=category_stats,
            channel_stats=channel_stats,
            total_images=total_stats["images"],
            total_size=format_size(total_stats["bytes"]),
            channel_count=len(CHANNEL_BY_ID),
            proxy=proxy_description(CFG),
        )

        log.info(
            "日报发送完成"
        )
        return sent

    except Exception as error:

        log.exception(
            "生成日报失败"
        )

        try:

            await NOTIFIER.error(
                "日报生成失败",
                repr(error),
            )

        except Exception:

            pass

        return False


async def admin_status_snapshot():
    from .ai_jobs import queue_summary
    from .model_runtime import backend_info
    database_ok = False
    library_stats = {
        "total": {
            "count": 0,
            "size": 0,
        },
        "categories": {},
    }
    category_rows = []
    recent_errors = []
    recent_events = []
    channel_health = []
    last_image = None

    try:
        database_ok = DB.health_check()
        recent_errors = [
            {
                "channel_key": row["channel_key"],
                "message_id": row["message_id"],
                "reason": row["reason"],
                "time": row["created_at"],
            }
            for row in DB.recent_errors(8)
        ]
        recent_events = [
            {
                "channel_key": row["channel_key"],
                "message_id": row["message_id"],
                "status": row["status"],
                "reason": row["reason"],
                "time": row["time"],
            }
            for row in DB.recent_processed(
                ["error", "skipped", "duplicate"],
                30,
            )
        ]
        channel_health = DB.channel_health(200)
        last_row = DB.last_image()
        if last_row:
            last_image = {
                "category": last_row["category"],
                "channel": last_row["channel_title"] or "未知频道",
                "path": last_row["file_path"],
                "time": last_row["created_at"],
            }
    except Exception:
        log.exception("生成管理页数据库状态失败")

    try:
        library_stats = await asyncio.to_thread(
            INDEXER.scan_filesystem,
        )
        category_rows = [
            {
                "category": category,
                "count": values["count"],
                "size": format_size(values["size"]),
            }
            for category, values in sorted(
                library_stats["categories"].items(),
                key=lambda item: (-item[1]["count"], item[0]),
            )
        ]
    except Exception:
        log.exception("扫描管理页图库统计失败")

    disk_free_bytes = None
    disk_free_percent = None
    # M-16：today_count 内部是同步 Redis 调用（连接/命令各 2s 超时）。
    # 本快照在主循环上执行，Redis 宕机时每 30s 阻塞一次主循环；挪进线程池。
    try:
        _today_downloads = await asyncio.to_thread(DOWNLOAD_LIMITER.today_count)
    except Exception:
        _today_downloads = 0
    try:
        disk_usage = shutil.disk_usage(LIBRARY_DIR)
        disk_free_bytes = disk_usage.free
        disk_free = format_size(disk_free_bytes)
        if disk_usage.total:
            disk_free_percent = round(disk_free_bytes / disk_usage.total * 100, 1)
    except OSError:
        disk_free = "不可用"

    library_writable = LIBRARY_DIR.is_dir() and os.access(
        LIBRARY_DIR,
        os.W_OK,
    )
    memory_bytes = current_memory_bytes()
    memory_limit = memory_limit_bytes()
    memory_percent = (
        round(memory_bytes / memory_limit * 100, 1)
        if memory_bytes is not None and memory_limit
        else None
    )
    try:
        database_bytes = sum(
            path.stat().st_size
            for path in DB.path.parent.glob(f"{DB.path.name}*")
            if path.is_file()
        )
    except OSError:
        database_bytes = 0
    backup_files = sorted(
        (DATA_DIR / "db-backups").glob("collector-*.db"),
        reverse=True,
    )

    # 频道健康：合并配置频道与 DB 入库统计，计算状态
    health_map = {}
    for item in channel_health:
        health_map[item["channel_key"]] = item
    merged_health = []
    now_ts = time.time()
    for entity_id, resolved in CHANNEL_BY_ID.items():
        channel_key = resolved.get("channel_key") or str(entity_id)
        entry = health_map.get(channel_key)
        title = resolved.get("channel_title") or channel_key
        category = resolved.get("category") or ""
        last_at = entry["last_at"] if entry else None
        today_count = entry["today_count"] if entry else 0
        total = entry["total"] if entry else 0
        last_scan = entry["last_scan"] if entry else None
        # 状态判定：掉线(红) / 静默(黄) / 正常(绿)
        status = "ok"
        status_text = "正常"
        # age_hours 必须在分支外初始化：TG 掉线分支不赋值，而 merged_health 会读取它
        age_hours = None
        if not CLIENT.is_connected():
            status = "down"
            status_text = "TG 掉线"
        else:
            if last_at:
                try:
                    # M-32：last_at 由 channel_guard 以 UTC ISO(Z) 落盘，读取统一走 parse_utc()
                    last_dt = parse_utc(last_at)
                    age_hours = (now_ts - last_dt.timestamp()) / 3600.0
                except Exception:
                    age_hours = None
            if age_hours is None or age_hours > 48:
                status = "idle" if last_at else "empty"
                status_text = ">48h 无更新" if last_at else "暂无入库"
            elif age_hours > 12:
                status = "warn"
                status_text = f"{age_hours:.1f}h 前更新"
        merged_health.append({
            "channel_key": channel_key,
            "channel": title,
            "category": category,
            "total": total,
            "today_count": today_count,
            "last_at": last_at,
            "last_scan": last_scan,
            "status": status,
            "status_text": status_text,
            "age_hours": age_hours if entry and last_at else None,
        })
    merged_health.sort(key=lambda x: (x["status"] != "ok", x["status"] == "down", x["channel"]))
    channel_health = merged_health

    _today = DB.today_summary() if database_ok else {}
    return {
        "healthy": database_ok and library_writable,
        "database_ok": database_ok,
        "library_writable": library_writable,
        "telegram_connected": CLIENT.is_connected(),
        "uptime": format_duration(time.monotonic() - STARTED_MONOTONIC),
        "monitored_channels": len(CHANNEL_BY_ID),
        "today_saved": _today.get("saved_count", 0),
        "today_failed": _today.get("failed", 0),
        "today_duplicate": _today.get("duplicate", 0),
        "today_skipped": _today.get("skipped", 0),
        "total_images": library_stats["total"]["count"],
        "total_size": format_size(library_stats["total"]["size"]),
        "disk_free": disk_free,
        "disk_free_bytes": disk_free_bytes,
        "disk_free_percent": disk_free_percent,
        "memory": format_size(memory_bytes) if memory_bytes is not None else "不可用",
        "memory_bytes": memory_bytes,
        "memory_limit": format_size(memory_limit) if memory_limit else None,
        "memory_limit_bytes": memory_limit,
        "memory_percent": memory_percent,
        "database_size": format_size(database_bytes),
        "database_backups": len(backup_files),
        "last_image": last_image,
        "background_jobs": list(BACKGROUND_JOBS.values()),
        "category_rows": category_rows,
        "recent_errors": recent_errors,
        "recent_events": recent_events,
        "channel_health": channel_health,
        "similar_scan": dict(SIMILAR_SCAN_RESULT),
        "ai_classify": dict(AI_CLASSIFY_RESULT, queue=queue_summary(
            DB, paused=ai_classify_paused() or not get_ai_classify_cfg().get('enabled', True),
            reason=BACKGROUND_JOBS.get('AI 自动分类', {}).get('detail', '')
            if BACKGROUND_JOBS.get('AI 自动分类', {}).get('state') == 'queued' else '') if database_ok else {}),
        "inference_backend": backend_info().get("backend"),
        "inference_fallback_count": backend_info().get("fallback_count", 0),
        "inference_last_fallback": backend_info().get("last_fallback_at", ""),
        "quota": {
            "today_downloads": _today_downloads,
            "daily_limit": DOWNLOAD_LIMITER.limits.get("day", 0),
            "hour_limit": DOWNLOAD_LIMITER.limits.get("hour", 0),
            "minute_limit": DOWNLOAD_LIMITER.limits.get("minute", 0),
            "rate_windows": DOWNLOAD_LIMITER.window_usage(),
            "dc_id": CURRENT_DC,
            "redis_ok": redis_conn.redis_ok(),
        },
    }


async def admin_health_snapshot():
    try:
        database_ok = DB.health_check()
    except Exception:
        database_ok = False

    library_writable = LIBRARY_DIR.is_dir() and os.access(
        LIBRARY_DIR,
        os.W_OK,
    )
    telegram_connected = CLIENT.is_connected()

    return {
        "healthy": database_ok and library_writable,
        "database_ok": database_ok,
        "library_writable": library_writable,
        "telegram_connected": telegram_connected,
    }


async def handle_admin_action(action, label=""):
    # 一动作一后台任务的动作表：action → (任务标签, 协程工厂, 是否重任务)
    background_actions = {
        "resolve_channels": ("频道解析", lambda: resolve_channels(), False),
        "retry_errors": ("失败重试", lambda: retry_failed_messages(20), False),
        "run_maintenance": ("数据库维护", lambda: run_database_maintenance(force=True), True),
        "rebuild_orphan_index": ("孤儿索引重建", lambda: rebuild_orphan_index(), True),
        "generate_thumbs": ("缩略图生成", lambda: generate_thumbnails(), True),
        "repair_thumbs": ("缩略图修复", lambda: generate_thumbnails(repair=True), True),
        "apply_tag_rules": ("标签规则应用", lambda: apply_tag_rules_to_all(), True),
        "run_cleanup": ("磁盘清理", lambda: run_cleanup(force=True), True),
        "rebuild_dhash": ("感知哈希重建", lambda: rebuild_dhash_all(), True),
        "scan_similar": ("相似图检测", lambda: scan_similar_all(), True),
        "junk_complete": ("垃圾图批次归档", lambda: complete_junk_batch(), False),
    }
    if action == "test_notify":
        if NOTIFIER is None or not await NOTIFIER.test_message():
            raise RuntimeError("通知未启用、目标未配置或发送失败。")
        return

    if action == "daily_report":
        if not await send_daily_report():
            raise RuntimeError("日报未启用或发送失败。")
        return

    entry = background_actions.get(action)
    if entry is not None:
        job_label, factory, heavy = entry
        start_background(factory(), job_label, heavy=heavy)
        return

    if action == "ai_classify":
        _AI_CLASSIFY_CANCEL["stop"] = False
        set_ai_classify_paused(False)
        start_background(run_ai_classify_all(), "AI 自动分类", heavy=False,
                         cancel_hook=lambda: _AI_CLASSIFY_CANCEL.__setitem__("stop", True))
        return

    if action == "ai_classify_stop":
        # 手动暂停：运行中的任务在下一张图前收批退出；写入持久标记，
        # 防止容器重启后自动续跑。
        _AI_CLASSIFY_CANCEL["stop"] = True
        set_ai_classify_paused(True)
        if AI_CLASSIFY_RESULT.get("running"):
            AI_CLASSIFY_RESULT["detail"] = "正在暂停…当前图片处理完后停止"
        return

    if action == "rebuild_embeddings":
        # 重建 CLIP 标签向量（text encoder 编码每个标签的识别词）
        async def _do_rebuild():
            cfg = get_ai_classify_cfg()
            r = await asyncio.to_thread(_ai.rebuild_label_embeddings, cfg)
            log.info("重建标签向量结果：%s", r)
            if r.get("ok"):
                AI_CLASSIFY_RESULT.update(
                    running=False, time=local_stamp(),
                    detail=f"已重建标签向量：{r.get('labels')} 个标签 → {r.get('path')}",
                )
            else:
                AI_CLASSIFY_RESULT.update(
                    running=False, time=local_stamp(),
                    detail=f"重建标签向量失败：{r.get('error')}",
                )
        start_background(_do_rebuild(), "重建标签向量", heavy=True)
        return

    if action == "ai_validation_evaluate":
        current = BACKGROUND_JOBS.get("AI 验证集评估") or {}
        if current.get("state") in ("queued", "running"):
            return
        async def _do_validation():
            await asyncio.to_thread(
                _ai_validation.evaluate, DB, LIBRARY_DIR, get_ai_classify_cfg(), DATA_DIR,
            )
        _ai_validation.EVAL_STATE["cancelled"] = False
        start_background(
            _do_validation(), "AI 验证集评估", heavy=True,
            cancel_hook=lambda: _ai_validation.EVAL_STATE.__setitem__("cancelled", True),
        )
        return

    if action == "ai_validation_generate":
        current_job = BACKGROUND_JOBS.get("AI 验证候选生成") or {}
        if current_job.get("state") in ("queued", "running"):
            return
        current = _ai_validation.summary(_ai_validation.load(DATA_DIR))
        if int(current.get("pending") or 0):
            raise ValueError("请先完成当前待复核样本，再生成下一轮候选。")
        cfg = get_ai_classify_cfg()
        gen_labels = [label] if label else _ai.get_label_names(cfg)
        gen_per_label = 30 if label else 18
        _ai_validation.GEN_STATE.update(
            running=True, done=0, total=0, error="", added=0,
            labels=gen_labels, time=local_stamp(),
        )
        async def _do_generation():
            await asyncio.to_thread(
                _ai_validation.generate_stratified_candidates,
                DB, gen_labels, DATA_DIR, LIBRARY_DIR, cfg,
                per_label=gen_per_label, explicit=bool(label),
            )
        start_background(_do_generation(), "AI 验证候选生成", heavy=True)
        return

    if action == "ai_validation_reset":
        current_eval = BACKGROUND_JOBS.get("AI 验证集评估") or {}
        if current_eval.get("state") in ("queued", "running"):
            raise ValueError("评估任务运行中，请先等待完成。")
        current_gen = BACKGROUND_JOBS.get("AI 验证候选生成") or {}
        if current_gen.get("state") in ("queued", "running"):
            raise ValueError("候选生成中，请稍后再试。")
        cfg = get_ai_classify_cfg()
        # 清空验证集与评估状态（labels 为空时只清空不生成）
        _ai_validation.reset(DB, [], DATA_DIR)
        # 后台分层生成第一轮候选（与「生成候选」同一套分层+分数策略）
        _ai_validation.GEN_STATE.update(
            running=True, done=0, total=0, error="", added=0,
            labels=[], time=local_stamp(),
        )
        async def _do_generation_after_reset():
            await asyncio.to_thread(
                _ai_validation.generate_stratified_candidates,
                DB, _ai.get_label_names(cfg), DATA_DIR, LIBRARY_DIR, cfg,
            )
        start_background(_do_generation_after_reset(), "AI 验证候选生成", heavy=True)
        return

    if action == "reset_ai_classify":
        # Drain active work before resetting version and labels.
        _AI_CLASSIFY_CANCEL["stop"] = True
        active = NAMED_TASKS.get('AI 自动分类')
        if active is not None and not active.done():
            await active
        _AI_CLASSIFY_CANCEL["stop"] = False
        set_ai_classify_paused(False)
        DB.reset_ai_classify(_ai.get_label_names(get_ai_classify_cfg()))
        start_background(run_ai_classify_all(), "AI 自动分类", heavy=False,
                         cancel_hook=lambda: _AI_CLASSIFY_CANCEL.__setitem__("stop", True))
        return

    if action == "junk_scan":
        start_background(scan_junk_all(), "垃圾图扫描", heavy=True,
                         cancel_hook=lambda: _junk.SCAN_STATE.__setitem__("cancelled", True))
        return

    if action == "junk_stop":
        _junk.SCAN_STATE["cancelled"] = True
        return

    raise ValueError("不支持的操作。")



# =========================================================
# OCR 垃圾图检测（聊天截屏 / 文字广告）
# =========================================================

async def scan_junk_all(auto=False):
    """增量 OCR 垃圾图扫描：只扫描未标记新图（聊天截屏 / 文字广告）。命中后列入疑似清单，由管理台确认删除。"""
    _junk.set_runtime(db=DB, library_dir=LIBRARY_DIR, data_dir=DATA_DIR)

    async def _do():
        return await asyncio.to_thread(
            _junk.scan_all_images,
            DB,
            LIBRARY_DIR,
            DATA_DIR,
            log=log,
            notifier=None,
            full=not auto,
        )

    # 异常直接上抛：统一由后台任务 runner 记日志并通知，避免同一错误多份输出
    scanned, found = await _do()
    if _junk.SCAN_STATE.get("error"):
        raise RuntimeError(_junk.SCAN_STATE["error"])
    if _junk.SCAN_STATE.get("cancelled"):
        raise asyncio.CancelledError("垃圾图扫描已停止")
    log.info("垃圾图扫描完成：扫描 %d 张，发现疑似 %d 张", scanned, found)
    if found:
        await safe_notify(
            "notify",
            f"垃圾图扫描完成：扫描 {scanned} 张，发现疑似 {found} 张"
            "（聊天截屏 / 文字广告），可在管理台「垃圾图检测」页确认删除。",
        )


# 自动扫描防抖标志：避免每次入库都重复创建扫描任务
_AUTO_SCAN_FLAG = {"active": False}


async def _auto_scan_junk():
    """新图入库后自动触发的增量扫描。"""
    # M-04：置位放进协程首行。此前在调用方 start_background 之前置 True，
    # 若同名任务仍在跑（finally 已复位但 task 未 done），新协程会被
    # .close() 丢弃、finally 永不执行 → 标志永久卡 True、自动扫描静默停用。
    # 只有真正开始执行的协程才置位，而被 .close() 的协程根本没跑到这一行。
    _AUTO_SCAN_FLAG["active"] = True
    try:
        await scan_junk_all(auto=True)
    finally:
        _AUTO_SCAN_FLAG["active"] = False


def maybe_auto_scan_junk():
    """入库钩子：有未扫描新图且当前无扫描在跑时，启动增量扫描（未点「完成」前持续累计）。"""
    try:
        if _junk.SCAN_STATE["running"] or _AUTO_SCAN_FLAG["active"]:
            return
        if DB.unscanned_count() > 0:
            # M-04：不再在此置位（改由 _auto_scan_junk 首行），避免去重丢协程时卡标志
            start_background(_auto_scan_junk(), "垃圾图自动扫描", heavy=True,
                             cancel_hook=lambda: _junk.SCAN_STATE.__setitem__("cancelled", True))
    except Exception:
        pass


async def complete_junk_batch():
    """归档当前垃圾图批次：待确认全部标记为保留，本轮结束，之后新图自动开始新一轮扫描。"""
    _junk.set_runtime(db=DB, library_dir=LIBRARY_DIR, data_dir=DATA_DIR)
    try:
        n = await asyncio.to_thread(_junk.complete_batch, DATA_DIR)
        log.info("垃圾图批次归档完成：归档 %d 张", n)
        await safe_notify(
            "notify",
            f"垃圾图批次已归档：保留 {n} 张，本轮结束。新入库图片将自动开始新一轮扫描。",
        )
    except Exception:
        log.exception("垃圾图批次归档失败")

# =========================================================
# dHash 索引重建 + 相似图检测（序号 9 相似图增强）
# =========================================================

SIMILAR_SCAN_RESULT = {
    "count": 0,
    "time": "",
    "detail": "",
}


async def rebuild_dhash_all():
    """为库内缺失 pHash / dHash 的图片补算双感知哈希，补齐近似去重覆盖。"""
    def _rebuild():
        from PIL import Image
        scanned = 0
        updated = 0
        missing = 0
        failed = 0
        pending = []

        def _flush():
            if pending:
                DB.bulk_set_hashes(pending)
                pending.clear()

        for row in iter_image_records():
            if row.get("status") != "active":
                continue
            scanned += 1
            phash_value = (row.get("phash") or "").strip()
            dhash_value = (row.get("dhash") or "").strip()
            if phash_value and dhash_value:
                continue
            rel = row.get("file_path") or ""
            path = LIBRARY_DIR / rel
            if not path.is_file():
                missing += 1
                continue
            try:
                with Image.open(path) as img:
                    if not phash_value:
                        phash_value = perceptual_hash(img)
                    if not dhash_value:
                        dhash_value = difference_hash(img)
            except Exception:
                failed += 1
                continue
            pending.append((row["id"], phash_value, dhash_value))
            updated += 1
            if len(pending) >= 512:
                _flush()
        _flush()
        try:
            DB.checkpoint()
        except Exception:
            pass
        return {"scanned": scanned, "updated": updated,
                "missing": missing, "failed": failed}

    try:
        stats = await asyncio.to_thread(_rebuild)
        log.info(
            "感知哈希重建完成：扫描 %d，补算 %d，文件缺失 %d，失败 %d",
            stats["scanned"], stats["updated"], stats["missing"], stats["failed"],
        )
        await safe_notify(
            "notify",
            f"感知哈希重建完成：补算 {stats['updated']} 张"
            f"（文件缺失 {stats['missing']}，失败 {stats['failed']}）",
        )
    except Exception:
        log.exception("感知哈希重建失败")


async def scan_similar_all():
    """生成相似图候选，人工确认后移入回收站。"""
    global SIMILAR_SCAN_RESULT
    # 函数作用域导入：save_candidates 与 _plan_candidates 同用（曾因把导入
    # 收进 _plan_candidates 局部作用域，导致此处 NameError 使扫描必失败）。
    from . import similar_review

    def _do_scan():
        """召回阶段：窄列流式扫描（M-10）。

        旧路径先把全库 13 列 dict 收成 list 再交给 similar_hash_pairs，峰值内存
        随图库线性增长；现在只流式取 (id, phash, dhash)，band 桶里驻留的是 id，
        整行留到 _plan_candidates 按候选对分块取。
        """
        scanned = 0

        def counted():
            nonlocal scanned
            for row in DB.iter_hash_records():
                scanned += 1
                yield row

        download_cfg = CFG.get("download") or {}
        phash_threshold = max(0, min(64, int(download_cfg.get("phash_distance", 12))))
        dhash_threshold = max(0, min(64, int(download_cfg.get("dhash_distance", 12))))
        pairs, candidate_count = similar_hash_pairs(
            counted(),
            phash_threshold=phash_threshold,
            dhash_threshold=dhash_threshold,
        )
        return scanned, candidate_count, pairs, phash_threshold, dhash_threshold

    def _decide_keep(drop, keep):
        """返回 (保留记录, 删除记录)：收藏、分辨率、文件大小、较早入库依次优先。"""
        def quality(row):
            return (
                int(bool(row.get("favorite"))),
                int(row.get("width") or 0) * int(row.get("height") or 0),
                int(row.get("size_bytes") or 0),
                -int(row.get("id") or 0),
            )
        return (drop, keep) if quality(drop) >= quality(keep) else (keep, drop)

    def _plan_candidates(pairs):
        """候选规划同步主体：批量取整行 + 文件存在性检查，在线程池执行，
        不再在事件循环上逐对阻塞 IO。"""
        records = DB.get_images_full([i for pair in pairs for i in pair])
        candidates = []
        planned_drops = set()
        protected_keepers = set()
        for a_id, b_id in pairs:
            a, b = records.get(a_id), records.get(b_id)
            if not a or not b or a['status'] != 'active' or b['status'] != 'active':
                continue
            keep, drop = _decide_keep(a, b)
            if keep['id'] in planned_drops or drop['id'] in planned_drops or drop['id'] in protected_keepers:
                continue
            if not (LIBRARY_DIR / keep['file_path']).is_file():
                continue
            candidates.append((drop['id'], keep['id'],
                (int(drop['phash'],16)^int(keep['phash'],16)).bit_count(),
                (int(drop['dhash'],16)^int(keep['dhash'],16)).bit_count()))
            planned_drops.add(drop['id'])
            protected_keepers.add(keep['id'])
        return candidates

    try:
        scanned, candidate_count, pairs, phash_threshold, dhash_threshold = await asyncio.to_thread(_do_scan)
        pairs.sort(key=lambda x: (x[0], x[1]))
        candidates = await asyncio.to_thread(_plan_candidates, pairs)
        await asyncio.to_thread(similar_review.save_candidates, DATA_DIR, candidates)
        detail = f"扫描 {scanned} 张，发现 {len(pairs)} 对相似图，生成 {len(candidates)} 项待确认候选。确认后移入回收站，保留 7 天。"
        SIMILAR_SCAN_RESULT = dict(count=len(candidates), removed=0,
            time=local_stamp(), detail=detail)
        log.info(detail)
    except Exception:
        log.exception("相似图检测失败")
        raise


# =========================================================
# AI 自动分类全库应用（序号 12）
# =========================================================

AI_CLASSIFY_RESULT = {
    "count": 0,
    "time": "",
    "detail": "尚未运行",
    "running": False,
    "scanned": 0,
    "total": 0,
    "pct": 0,
}
_AUTO_AI_FLAG = {"active": False}

# AI 全库分类：手动暂停支持。取消标志控制运行中的任务尽快收批退出；
# 持久化暂停标记防止容器重启后自动续跑（显式开始/重置时清除）。
_AI_CLASSIFY_CANCEL = {"stop": False}
AI_CLASSIFY_PAUSE_FILE = DATA_DIR / ".ai_classify_paused"
AI_CLASSIFY_ENABLE_FILE = DATA_DIR / ".ai_classify_enabled"


def ai_classify_paused() -> bool:
    try:
        return AI_CLASSIFY_PAUSE_FILE.exists() or not AI_CLASSIFY_ENABLE_FILE.exists()
    except OSError:
        return True


def set_ai_classify_paused(paused: bool) -> None:
    try:
        if paused:
            AI_CLASSIFY_PAUSE_FILE.write_text("paused\n", encoding="utf-8")
            AI_CLASSIFY_ENABLE_FILE.unlink(missing_ok=True)
        else:
            AI_CLASSIFY_ENABLE_FILE.write_text("enabled\n", encoding="utf-8")
            AI_CLASSIFY_PAUSE_FILE.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError("无法保存 AI 启停状态") from exc


async def run_ai_classify_all():
    """Process a snapshot of pending AI work without blocking ingestion."""
    global AI_CLASSIFY_RESULT
    from .ai_jobs import classify_pending
    def progress(result):
        AI_CLASSIFY_RESULT.update(result, running=True, count=result['updated'],
                                  detail=f"已处理 {result['scanned']} 张", time=local_stamp())
    _AUTO_AI_FLAG['active'] = True
    try:
        cfg = get_ai_classify_cfg()
        stopped = lambda: (_AI_CLASSIFY_CANCEL['stop'] or ai_classify_paused()
                           or get_ai_classify_cfg() != cfg)
        result = await classify_pending(DB, LIBRARY_DIR, cfg, HEAVY_TASK_LOCK,
            stopped, progress,
            wait_ready=lambda: wait_for_background_resources('AI 自动分类', stopped))
        AI_CLASSIFY_RESULT = dict(result, running=False, count=result['updated'],
                                 time=local_stamp())
        _ai_metrics.record(DATA_DIR, dict(result, status=result['state']))
        return result
    except Exception:
        AI_CLASSIFY_RESULT.update(running=False, state='error', detail='AI 分类失败，详见日志')
        raise
    finally:
        _AUTO_AI_FLAG['active'] = False


async def ai_queue_task():
    """Poll durable work, including new images and changed classifier versions."""
    from .ai_jobs import pending_rows, version_for
    while True:
        try:
            from .model_runtime import release_idle
            await asyncio.to_thread(release_idle)
            cfg = get_ai_classify_cfg()
            active = NAMED_TASKS.get('AI 自动分类')
            if (cfg.get('enabled', True) and not ai_classify_paused()
                    and (active is None or active.done())
                    and pending_rows(DB, version_for(cfg), limit=1)):
                _AI_CLASSIFY_CANCEL['stop'] = False
                start_background(run_ai_classify_all(), 'AI 自动分类',
                    cancel_hook=lambda: _AI_CLASSIFY_CANCEL.__setitem__('stop', True))
        except Exception:
            log.exception('AI 队列检查失败')
        await asyncio.sleep(30)


# =========================================================
# 标签规则全库应用
# =========================================================

def _apply_tag_rules_worker():
    """标签规则全库应用同步主体：在线程池执行，不占用事件循环。"""
    rules = get_tag_rules()
    updated = 0
    scanned = 0
    for row in iter_image_records():
        if row.get("status") != "active":
            continue
        scanned += 1
        new_tags = _tag_rules.match_tags(
            rules,
            category=row.get("category") or "",
            channel_key=row.get("channel_key") or "",
            message_date=row.get("message_date") or "",
            width=row.get("width") or 0,
            height=row.get("height") or 0,
            size_bytes=row.get("size_bytes") or 0,
        )
        if not new_tags:
            continue
        existing = (row.get("tags") or "").strip()
        existing_set = {t for t in existing.split(",") if t.strip()}
        # M-25：set_tags 一次是 5 条语句的写事务，全库 1 万张就白写 1 万次。
        # 规则来源已经等于 new_tags、且合并缓存也确实带着这些标签时直接跳过；
        # 仍要读来源而不是只看缓存，规则收窄（该删的旧标签）才不会被跳过。
        rule_tags = sorted(set(new_tags))
        if set(new_tags) <= existing_set and DB.tags_of_source(row["id"], "rule") == rule_tags:
            continue
        merged = DB.set_tags(row["id"], ",".join(new_tags), source="rule")
        # M-25：是否算「更新」以 set_tags 真正合并出来的结果为准，
        # 而不是另算一遍 merge_tags（口径不同，多来源合并可能被它算漏）。
        if set(merged) != existing_set:
            updated += 1
    try:
        DB.checkpoint()
    except Exception as exc:  # noqa: BLE001 - 收尾 WAL 不是主流程，但不能静默失败
        log.warning("标签规则应用后 wal_checkpoint 失败（不影响本次结果）：%s", exc)
    log.info("标签规则应用完成：扫描 %d 张，更新 %d 张", scanned, updated)
    return scanned, updated


async def apply_tag_rules_to_all():
    """按当前标签规则重扫全库，合并更新每张图片的标签。

    全库逐行写库：heavy=True 进重任务锁，主体放 to_thread，
    执行期间采集与 Web 不再被阻塞。"""
    try:
        scanned, updated = await asyncio.to_thread(_apply_tag_rules_worker)
        await safe_notify(
            "notify",
            f"标签规则应用完成：扫描 {scanned} 张，更新 {updated} 张",
        )
    except Exception:
        log.exception("标签规则应用失败")


# =========================================================
# 缩略图批量生成
# =========================================================

def thumb_workers():
    """缩略图工线程数：优先 runtime.thumb_workers 配置（热更生效），兼容旧 THUMB_WORKERS 环境变量。

    同一份配置喂两个地方：批量预热的 workers，和 M-18 的懒生成专用通道。
    """
    return max(
        1,
        int((CFG.get("runtime", {}) or {}).get("thumb_workers", 0) or 0)
        or int(os.getenv("THUMB_WORKERS", "2") or 2),
    )


async def generate_thumbnails(repair=False):
    """扫描图库目录，为所有图片生成缩略图（懒生成缓存预热）。repair=True 时校验并修复损坏缩略图。"""
    from pathlib import Path
    from .thumbs import THUMB_MAX_EDGE, scan_for_thumbnails
    THUMB_WORKERS = thumb_workers()

    # M-26：缩略图根目录取 common.THUMBS_DIR，不再自己读环境变量拼路径
    thumb_root = THUMBS_DIR
    def progress(done, total, ok, fail):
        label = "缩略图生成"
        job = BACKGROUND_JOBS.get(label)
        if job is not None:
            job.update(
                state="running",
                detail=f"已处理 {done}/{total}（成功 {ok}，失败 {fail}）",
                time=local_stamp(),
            )

    thumb_root.mkdir(parents=True, exist_ok=True)
    done, failed, total = await asyncio.to_thread(
        scan_for_thumbnails,
        LIBRARY_DIR,
        thumb_root,
        THUMB_MAX_EDGE,
        progress,
        repair,
        DB.all_file_paths(),
        THUMB_WORKERS,
    )
    return {"done": done, "failed": failed, "total": total}


# =========================================================
# 日报定时任务
# =========================================================

# =========================================================
# 图库索引定时任务
# =========================================================

def iter_library_files():
    """遍历图库一级分类目录下的文件，yield (category, path, 相对路径)。

    跳过隐藏目录与 *.partial 残件（M-24：跨设备落盘的中转文件，
    正常完成后已被 os.replace 改名，中断残留的不应被当作图库文件统计/入库）。
    """
    for folder in sorted(
        d for d in LIBRARY_DIR.iterdir()
        if d.is_dir() and not d.name.startswith(".")
    ):
        for p in folder.iterdir():
            if p.is_file() and not p.name.endswith(".partial"):
                yield folder.name, p, f"{folder.name}/{p.name}"


def load_known_library_sets():
    """一次读取 db 的已知文件路径集合与 sha256 集合（孤儿/去重维护任务共用）。"""
    known = DB.all_file_paths()
    known_sha = {r["sha256"] for r in DB.all_sha256s()}
    return known, known_sha


def _count_orphan_files():
    """统计图库目录中 db 未记录的文件（孤儿文件），仅报告不删除。

    区分两类：
    - duplicate：sha256 已在 db 中存在（磁盘上的重复副本）
    - missing  ：sha256 也不在 db（真正缺失，可能未入库）

    返回 (total, duplicate_count, missing_count, 示例列表)；db 读取失败返回 (-1, 0, 0, [])。
    """
    try:
        known, known_sha = load_known_library_sets()
    except Exception:
        log.exception("读取 db 文件清单失败")
        return -1, 0, 0, []
    duplicates = []
    missing = []
    try:
        for _, p, rel in iter_library_files():
            if rel in known:
                continue
            try:
                if sha256_file(p) in known_sha:
                    duplicates.append(rel)
                else:
                    missing.append(rel)
            except Exception:
                missing.append(rel)
    except OSError:
        log.exception("扫描图库目录失败")
        return -1, 0, 0, []
    return (
        len(duplicates) + len(missing),
        len(duplicates),
        len(missing),
        (duplicates + missing)[:5],
    )


def _rebuild_orphan_index_sync():
    """同步执行：把图库中 db 未记录的文件重建索引进 db。重复 sha 跳过，损坏文件跳过。"""
    try:
        known_paths, known_sha = load_known_library_sets()
    except Exception:
        log.exception("读取 db 清单失败")
        return {"scanned": 0, "rebuilt": 0, "duplicate": 0, "failed": 0}
    orphans = []
    try:
        for cat, path, rel in iter_library_files():
            if rel not in known_paths:
                orphans.append((cat, path, rel))
    except OSError:
        log.exception("扫描图库目录失败")
    if not orphans:
        return {"scanned": 0, "rebuilt": 0, "duplicate": 0, "failed": 0}
    base = int(time.time() * 1000)
    rebuilt = duplicate = failed = 0
    log.info("孤儿索引重建开始：%s 个文件", len(orphans))
    for idx, (cat, path, rel) in enumerate(orphans):
        try:
            sha = sha256_file(path)
            if sha in known_sha:
                duplicate += 1
                continue
            with Image.open(path) as image:
                width, height = image.size
                phash_value = perceptual_hash(image)
            size = path.stat().st_size
            # 文件 mtime 是 epoch（绝对时刻），统一经 to_utc_db 落成 UTC 文本，
            # 与 created_at 的其它写入方同格式（M-32）。
            mtime = to_utc_db(path.stat().st_mtime)
            DB.insert_orphan(
                category=cat,
                channel_key=f"orphan-{cat}",
                channel_title=f"索引重建-{cat}",
                message_id=base + idx,
                file_path=rel,
                sha256=sha,
                phash=phash_value,
                width=width,
                height=height,
                size_bytes=size,
                created_at=mtime,
            )
            rebuilt += 1
        except UnidentifiedImageError:
            failed += 1
        except Exception:
            log.exception("孤儿重建失败：%s", rel)
            failed += 1
        if (idx + 1) % 100 == 0:
            log.info("孤儿重建进度：%s/%s", idx + 1, len(orphans))
    return {
        "scanned": len(orphans),
        "rebuilt": rebuilt,
        "duplicate": duplicate,
        "failed": failed,
    }


async def rebuild_orphan_index():
    """重建孤儿文件索引（后台执行，不阻塞事件循环）。"""
    stats = await asyncio.to_thread(_rebuild_orphan_index_sync)
    log.info(
        "孤儿索引重建完成：扫描 %s，重建 %s，重复跳过 %s，失败 %s",
        stats.get("scanned", 0),
        stats.get("rebuilt", 0),
        stats.get("duplicate", 0),
        stats.get("failed", 0),
    )
    return stats



def _dedupe_duplicates_sync():
    """自动去重：删除图库中 sha256 已在 db 存在、但未入库的重复副本（保留首次入库）。"""
    try:
        known, known_sha = load_known_library_sets()
    except Exception:
        log.exception("读取 db 清单失败")
        return {"scanned": 0, "deleted": 0, "failed": 0, "freed_bytes": 0}
    scanned = deleted = failed = 0
    freed = 0
    try:
        for _, p, rel in iter_library_files():
            if rel in known:
                continue
            scanned += 1
            try:
                if sha256_file(p) in known_sha:
                    size = p.stat().st_size
                    p.unlink()
                    deleted += 1
                    freed += size
            except OSError:
                failed += 1
    except OSError:
        log.exception("扫描图库目录失败")
    return {
        "scanned": scanned,
        "deleted": deleted,
        "failed": failed,
        "freed_bytes": freed,
    }


async def interval_task(name, run, *, is_enabled, get_interval, heavy=True):
    """通用周期任务骨架：开关 → 等资源 → 抢重任务锁 → 执行 → 失败通知 → 睡到下轮。
    每轮重新读配置，配置热更新后行为自动跟随。"""
    log.info("%s调度启动，配置变化后自动调整", name)
    while True:
        if not is_enabled():
            await asyncio.sleep(60)
            continue
        try:
            if heavy:
                await wait_for_background_resources()
                async with HEAVY_TASK_LOCK:
                    await run()
            else:
                await run()
        except Exception as error:
            log.exception("%s失败", name)
            await safe_notify("error", f"{name}失败", repr(error))
        await asyncio.sleep(get_interval())


# M-14 补跑判定要跨重启生效：日期只记在内存里的话，每次容器重启都会把
# 「今天已经过了点」当成新的一天——日报重复推送、全库去重反复重跑。
DAILY_RUN_FILE = DATA_DIR / "daily-last-run.json"
# 失败后当日再试的间隔：窗口从「正好那一分钟」放开成「过点即试」之后，
# 不节流会把网络故障刷成忙循环（每 30 s 一次直到午夜）。
DAILY_RETRY_SECONDS = 600


def _load_daily_runs():
    try:
        rows = json.loads(DAILY_RUN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(rows, dict):
        return {}
    return {str(key): str(value) for key, value in rows.items()}


def _mark_daily_run(name, date_str):
    runs = _load_daily_runs()
    runs[str(name)] = str(date_str)
    temp = DAILY_RUN_FILE.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, DAILY_RUN_FILE)  # M-24：同目录原子改名
    except Exception:
        log.warning("每日任务运行日期落盘失败（重启后当天可能重复补跑）", exc_info=True)


async def daily_task(name, run, *, get_schedule, heavy=True, mark_before_run=False):
    """每天 hour:minute 之后执行一次（按日期去重，补跑跨重启）。
    mark_before_run=True 时失败当天不重试（去重类任务），False 时失败在窗口内重试（日报类）。"""
    log.info("%s任务启动，配置变化后自动调整", name)
    # M-14：触发条件从「时钟正好等于 hour:minute」改成「已过当日计划时刻且当天没跑成」。
    # 事件循环被卡住超过 60 秒时，旧写法会整段错过窗口——当天既不补跑也不留一行日志。
    last_date = _load_daily_runs().get(str(name))
    next_try = 0.0
    while True:
        enabled, hour, minute = get_schedule()
        # get_schedule 的值不一定经过 load_config 的区间校验（这两项不在
        # numeric_settings 清单里），越界值会把 replace 打成 ValueError 杀死任务。
        now = now_local()
        due = now.replace(
            hour=min(23, max(0, int(hour))),
            minute=min(59, max(0, int(minute))),
            second=0,
            microsecond=0,
        )
        current_date = now.strftime("%Y-%m-%d")
        if (enabled and now >= due and last_date != current_date
                and time.monotonic() >= next_try):
            if mark_before_run:
                last_date = current_date
                _mark_daily_run(name, current_date)
            try:
                if heavy:
                    await wait_for_background_resources()
                    async with HEAVY_TASK_LOCK:
                        await run()
                else:
                    await run()
                if not mark_before_run:
                    last_date = current_date
                    _mark_daily_run(name, current_date)
            except Exception:
                log.exception("%s执行失败", name)
                next_try = time.monotonic() + DAILY_RETRY_SECONDS
        await asyncio.sleep(30)


def iter_image_records(batch=512):
    """按 id 升序分页遍历全库图片记录（口径在 Database.iter_image_records，L-11）。"""
    yield from DB.iter_image_records(batch)


async def dedupe_task():
    """图库重复副本自动清理：每天 dedupe_hour:dedupe_minute 执行一次（可配置开关）。"""
    async def run():
        result = await asyncio.to_thread(_dedupe_duplicates_sync)
        log.info(
            "图库自动去重完成：扫描 %d，删除重复副本 %d，失败 %d，释放 %s",
            result["scanned"],
            result["deleted"],
            result["failed"],
            format_size(result["freed_bytes"]),
        )
        if result["deleted"]:
            await safe_notify(
                "send",
                "🧹 <b>TG 图库采集器 · 自动去重</b>\n\n"
                f"已删除 <b>{result['deleted']}</b> 个重复副本，"
                f"释放 <b>{format_size(result['freed_bytes'])}</b>。",
            )

    def cfg():
        return CFG.get("maintenance", {}) or {}

    await daily_task(
        "图库自动去重",
        run,
        get_schedule=lambda: (
            bool(cfg().get("dedupe_enabled", True)),
            int(cfg().get("dedupe_hour", 3) or 3),
            int(cfg().get("dedupe_minute", 30) or 30),
        ),
        mark_before_run=True,
    )


async def repair_missing_library_records():
    last_id = 0
    repaired = 0
    stale_orphan_errors = DB.cleanup_orphan_missing_errors()

    while True:
        rows = [
            dict(row)
            for row in DB.image_records_after(last_id, limit=256)
        ]
        if not rows:
            break

        missing_ids = await asyncio.to_thread(
            lambda: {
                row["id"]
                for row in rows
                if row["status"] == "active" and not (LIBRARY_DIR / row["file_path"]).is_file()
            }
        )
        for row in rows:
            if row["id"] in missing_ids:
                DB.mark_image_missing(
                    row["id"],
                    row["channel_key"],
                    row["message_id"],
                )
                repaired += 1

        last_id = rows[-1]["id"]
        await asyncio.sleep(0)

    if repaired:
        log.warning(
            "图库一致性修复：%s 条缺失文件记录已转为待重试",
            repaired,
        )
    if stale_orphan_errors:
        log.info("已清理 %s 条不可重试的孤儿索引错误", stale_orphan_errors)
    return repaired


async def run_database_maintenance(force=False):
    from . import similar_review
    # M-13：审核数据维护失败（NAS 只读/权限导致 unlink 反复失败）不能拖垮整个维护窗口。
    # 这里单独 try/except 并告警，让 quick_check、孤儿统计、每日备份照常跑——
    # 备份是最后防线，绝不能因为候选清理失败而被跳过，还每天重复报同一个错。
    try:
        await asyncio.to_thread(similar_review.maintain, DB, LIBRARY_DIR, DATA_DIR)
    except Exception as exc:  # noqa: BLE001
        log.exception("审核数据维护失败（跳过该步，继续数据库维护）：%s", exc)
        await safe_notify("error", "审核数据维护失败", repr(exc))
    backup_dir = DATA_DIR / "db-backups"
    maintenance_cfg = CFG.get("maintenance", {}) or {}

    if not force and not maintenance_cfg.get("enabled", True):
        return {
            "skipped": True,
            "reason": "disabled",
        }
    keep = max(1, int(maintenance_cfg.get("backup_keep", 7)))
    # M-19：processed 记账保留期（0 = 该组不清理），数值合法性由 load_config 把关
    prune_keep = int(maintenance_cfg.get("processed_keep_days", DB.DEFAULT_PROCESSED_KEEP_DAYS))
    prune_error_keep = int(
        maintenance_cfg.get("processed_error_keep_days", DB.DEFAULT_PROCESSED_ERROR_KEEP_DAYS)
    )

    async with MAINTENANCE_LOCK:
        repaired = 0
        backup_path = None
        if maintenance_cfg.get("repair_missing", True):
            repaired = await repair_missing_library_records()

        if not await asyncio.to_thread(DB.integrity_check):
            raise RuntimeError("SQLite quick_check 未通过")

        # M-22：维护窗口用 TRUNCATE 把 WAL 清空（PASSIVE 在有并发读时推不动，
        # WAL 会长到几百 MB），并整体放线程池执行。
        await asyncio.to_thread(DB.checkpoint, "TRUNCATE")
        await asyncio.to_thread(DB.optimize)

        orphan_total, orphan_dup, orphan_missing, orphan_sample = (
            await asyncio.to_thread(_count_orphan_files)
        )
        if orphan_total > 0:
            log.warning(
                "图库孤儿文件：%s 个（重复副本 %s，真正缺失 %s），示例：%s",
                orphan_total,
                orphan_dup,
                orphan_missing,
                orphan_sample,
            )
        elif orphan_total == 0:
            log.info("图库孤儿文件：0 个（磁盘与 db 一致）")


        # M-19：先裁剪记账再备份，维护产物（backup）也跟着变小
        pruned = await asyncio.to_thread(DB.prune_processed, prune_keep, prune_error_keep)

        if maintenance_cfg.get("backup_enabled", True):
            stamp = now_local().strftime("%Y%m%d-%H%M%S-%f")
            backup_path = backup_dir / f"collector-{stamp}.db"
            await asyncio.to_thread(DB.backup_to, backup_path)

            backups = sorted(
                backup_dir.glob("collector-*.db"),
                reverse=True,
            )
            for old_backup in backups[keep:]:
                old_backup.unlink(missing_ok=True)

            log.info("数据库维护完成：%s", backup_path)
        else:
            log.info("数据库检查与优化完成")

        return {
            "skipped": False,
            "repaired": repaired,
            "orphan_files": orphan_total,
            "orphan_duplicate": orphan_dup,
            "orphan_missing": orphan_missing,
            "processed_pruned": pruned,
            "backup": str(backup_path) if backup_path else None,
        }


async def disk_alert_task():
    """磁盘水位监控：图库所在卷使用率超过阈值时向 TG 推送告警（含冷却去重）。"""
    alerting = False
    last_alert = 0.0
    log.info("磁盘水位监控启动，配置变化后自动调整")
    while True:
        maintenance_cfg = CFG.get("maintenance", {}) or {}
        threshold = max(
            50.0,
            min(99.0, float(maintenance_cfg.get("disk_alert_percent", 85) or 85)),
        )
        cooldown = max(
            300,
            int(maintenance_cfg.get("disk_alert_cooldown_seconds", 3600) or 3600),
        )
        try:
            usage = shutil.disk_usage(LIBRARY_DIR)
            used_percent = (
                usage.used / usage.total * 100.0
                if usage.total
                else 0.0
            )
            if used_percent >= threshold:
                if not alerting or (time.monotonic() - last_alert) >= cooldown:
                    last_alert = time.monotonic()
                    alerting = True
                    await safe_notify(
                        "send",
                        "⚠️ <b>TG 图库采集器 · 磁盘水位告警</b>\n\n"
                        f"📀 已用 <b>{used_percent:.1f}%</b>"
                        f"（{format_size(usage.used)} / {format_size(usage.total)}）\n"
                        f"📉 剩余 <b>{format_size(usage.free)}</b>\n"
                        f"🕒 <code>{local_stamp()}</code>",
                    )
                else:
                    log.warning("磁盘水位持续超阈值：%.1f%%", used_percent)
            elif alerting:
                alerting = False
                log.info("磁盘水位已回落：%.1f%%", used_percent)
        except OSError:
            log.exception("磁盘用量检查失败")
        except Exception:
            log.exception("磁盘水位监控异常")
        await asyncio.sleep(600)



# =========================================================
# 磁盘自动清理
# =========================================================

async def run_cleanup(force=False):
    """按 cleanup 配置删除过期图片（入库超过 keep_days 天，可选体积/宽度上限）。"""
    cfg = (CFG.get("cleanup", {}) or {})
    if not force and not cfg.get("enabled", False):
        log.info("磁盘清理未启用")
        return {"enabled": False, "deleted": 0, "freed": 0}
    try:
        keep_days = max(1, int(cfg.get("keep_days", 90)))
        min_size_mb = float(cfg.get("min_size_mb", 0) or 0)
        max_width = int(cfg.get("max_width", 0) or 0)
        older_than = to_utc_db(utc_now() - timedelta(days=keep_days))
        min_size_bytes = int(min_size_mb * 1024 * 1024) if min_size_mb > 0 else 0
        deleted = 0
        freed = 0
        failed = 0
        # Recover an interruption between the database claim and file deletion.
        for pending in DB.cleanup_pending_rows():
            pending_path = LIBRARY_DIR / pending["file_path"]
            if pending_path.is_file():
                DB.release_cleanup_image(pending["id"])
            else:
                DB.delete_image_record(pending["id"])
        cursor_id = 0
        while True:
            rows = DB.cleanup_candidates(older_than, min_size_bytes, max_width, limit=200, after_id=cursor_id)
            if not rows:
                break
            for row in rows:
                cursor_id = row["id"]
                if not DB.claim_cleanup_image(row["id"]):
                    continue
                fp = LIBRARY_DIR / row["file_path"]
                try:
                    size = 0
                    if fp.is_file():
                        size = fp.stat().st_size
                        fp.unlink(missing_ok=True)
                    DB.delete_image_record(row["id"])
                    try:
                        (THUMBS_DIR / (row["file_path"] + ".webp")).unlink(missing_ok=True)
                    except OSError:
                        log.warning("缩略图清理失败：%s", row["file_path"])
                    deleted += 1
                    freed += size
                except Exception:
                    failed += 1
                    try:
                        if fp.is_file():
                            DB.release_cleanup_image(row["id"])
                    except OSError:
                        pass
                    log.exception("清理图片失败 id=%s", row["id"])
            await asyncio.sleep(0.05)
        await asyncio.to_thread(DB.checkpoint)
        log.info("磁盘清理完成：删除 %d 张，释放 %s", deleted, format_size(freed))
        if deleted:
            await safe_notify(
                "notify",
                f"磁盘清理完成：删除 {deleted} 张，释放 {format_size(freed)}",
            )
        return {"enabled": True, "deleted": deleted, "freed": freed, "failed": failed}
    except Exception:
        log.exception("磁盘清理失败")
        return {"enabled": True, "deleted": -1, "freed": 0}


async def cleanup_task():
    def cfg():
        return CFG.get("cleanup", {}) or {}

    await interval_task(
        "磁盘自动清理",
        run_cleanup,
        is_enabled=lambda: bool(cfg().get("enabled", False)),
        get_interval=lambda: max(1, int(cfg().get("interval_hours", 24))) * 3600,
    )


async def channel_recheck_task():
    """定时重检频道解析：发现运行中失效的频道（被移出群组/频道删除等），
    累计失败计数并触发自动清除。间隔 0 = 禁用（可热更新，改回非 0 即恢复）。"""

    def cfg():
        return CFG.get("runtime", {}) or {}

    def recheck_seconds():
        """is_enabled 与 get_interval 的唯一口径：<=0 禁用；启用后最低 600s。

        M-15：此前 is_enabled 用 `> 0`、get_interval 又 `max(600, …)`，两处口径
        不一致（300 秒会被判启用却睡 600 秒）；且启动时读到 0 就 return 会让
        任务永久消失，之后改成非 0 也不复活。现禁用判断完全交给 is_enabled 每轮重读。
        """
        raw = int(cfg().get("channel_recheck_seconds", 21600) or 0)
        return 0 if raw <= 0 else max(600, raw)

    async def run():
        # 未连接时 get_entity 必然全失败，重检无意义且会污染失败计数
        if not CLIENT.is_connected():
            log.info("频道重检跳过：Telegram 未连接")
            return
        log.info("频道重检开始（%d 个已解析频道）", len(CHANNEL_BY_ID))
        await resolve_channels()

    await interval_task(
        "频道重检",
        run,
        is_enabled=lambda: bool(cfg().get("auto_prune_channels", True))
        and recheck_seconds() > 0,
        get_interval=recheck_seconds,
        heavy=False,
    )


async def database_maintenance_task():
    def cfg():
        return CFG.get("maintenance", {}) or {}

    await interval_task(
        "数据库维护",
        run_database_maintenance,
        is_enabled=lambda: bool(cfg().get("enabled", True)),
        get_interval=lambda: max(3600, int(cfg().get("interval_seconds", 86400))),
    )


async def daily_report_task():
    def cfg():
        notify_cfg = CFG.get("notify", {}) or {}
        return notify_cfg.get("report", {}) or {}

    await daily_task(
        "日报",
        send_daily_report,
        heavy=False,
        get_schedule=lambda: (
            bool((CFG.get("notify", {}) or {}).get("enabled", False)
                 and cfg().get("daily", False)),
            int(cfg().get("hour", 23)),
            int(cfg().get("minute", 59)),
        ),
    )


async def stall_monitor_task():
    """采集停滞监控：连续 N 小时无新入库时向 TG 推送告警（含冷却去重）。

    notify.stall_alert 控制开关（默认跟随 notify.enabled），
    notify.stall_hours 停滞判定小时数（默认 2），
    notify.stall_cooldown_seconds 同类告警最小间隔（默认 6 小时）。
    """

    last_alert = 0.0
    log.info("采集停滞监控启动，配置变化后自动调整")

    while True:

        notify_cfg = CFG.get("notify", {}) or {}
        enabled = bool(notify_cfg.get("stall_alert", notify_cfg.get("enabled", False)))
        hours = max(1, int(notify_cfg.get("stall_hours", 2) or 2))
        check_interval = max(600, int(hours * 3600 // 2))
        cooldown = max(
            3600,
            int(notify_cfg.get("stall_cooldown_seconds", 6 * 3600) or 6 * 3600),
        )

        if not enabled:
            last_alert = 0.0
            await asyncio.sleep(60)
            continue

        try:

            cutoff = to_utc_db(utc_now() - timedelta(hours=hours))
            recent = DB.count_since(cutoff)

            if recent <= 0:

                if (
                    time.monotonic() - last_alert
                ) >= cooldown:

                    last_alert = time.monotonic()

                    await safe_notify(
                        "send",
                        "🟥 <b>TG 图库采集器 · 采集停滞告警</b>\n\n"
                        f"⏸ 最近 <b>{hours} 小时</b>无任何新图片入库\n"
                        f"📦 图库总量　<b>{DB.count_active_images():,}</b> 张\n"
                        f"🕒 <code>{local_stamp()}</code>\n\n"
                        "可能原因：频道无新消息 / 代理异常 / 会话失效",
                    )

            elif last_alert:

                last_alert = 0.0
                log.info(
                    "采集已恢复，重置停滞告警冷却"
                )

        except Exception:

            log.exception(
                "采集停滞监控异常"
            )

        await asyncio.sleep(
            check_interval
        )


async def _reload_tg_session():
    """网页登录已更新 session，断开连接以触发进程优雅退出，由 Docker 重启应用新账号。"""
    log.warning("网页登录已更新采集器 session，即将重启进程以应用新账号")
    try:
        await CLIENT.disconnect()
    except Exception:
        log.exception("断开采集器连接失败")


async def connection_monitor_task():
    """Notify only after a connection state remains changed for two checks."""
    reported = bool(CLIENT.is_connected())
    candidate = reported
    stable_checks = 0

    while True:
        await asyncio.sleep(10)
        current = bool(CLIENT.is_connected())

        if current != candidate:
            candidate = current
            stable_checks = 1
            continue

        if current == reported:
            stable_checks = 0
            continue

        stable_checks += 1
        if stable_checks < 2:
            continue

        reported = current
        stable_checks = 0
        await safe_notify("reconnect", "ok" if current else "lost")


# =========================================================
# 主程序
# =========================================================

async def main():

    global NOTIFIER

    # GC 调优（容器额度以 docker-compose.yml 的 mem_limit 为准，当前 1g）：
    # 1) 提高 gen0 阈值，降低 GC 触发频率（对象大多长命，频繁 young GC 白扫）；
    # 2) freeze 把启动期加载的长命对象（模块/配置/模型骨架）移出回收集，
    #    后续 GC 不再扫描它们，CPU 开销随对象规模显著下降。
    import gc
    gc.set_threshold(20000, 50, 100)
    gc.freeze()

    # 注入垃圾图检测运行时依赖（db / 图库 / 数据目录）
    _junk.set_runtime(db=DB, library_dir=LIBRARY_DIR, data_dir=DATA_DIR)

    log.info(
        "TG Image Ingestor 启动"
    )

    log.info(
        "Telegram 代理：%s",
        proxy_description(
            CFG
        ),
    )

    log.info(
        "容器图库目录：%s",
        LIBRARY_DIR,
    )

    # 管理控制台由 FastAPI 挂载到门户同一端口 /admin。
    admin_server = None
    _admin_password = os.getenv("TG_ADMIN_PASSWORD", "")
    if CFG.get("admin", {}).get("enabled", False) and len(_admin_password) >= 12:
        global ADMIN_SERVER
        admin_server = AdminServer(
            CFG.get("admin", {}),
            CONFIG_PATH,
            DATA_DIR,
            asyncio.get_running_loop(),
            apply_runtime_config,
            admin_status_snapshot,
            handle_admin_action,
            health_callback=admin_health_snapshot,
            db_callback=lambda: DB,
            request_cancel_callback=request_cancel,
            client_callback=lambda: CLIENT,
        )
    else:
        log.warning(
            "管理控制台未启用：admin.enabled 为假或 TG_ADMIN_PASSWORD 必须至少 12 位。"
        )
    main_loop = asyncio.get_running_loop()
    # 尽早接管信号：启动阶段（连接重试、模型加载）也要能干净退出。
    # 进入「保持运行」之前还会再装一次，因为 webapi/botproxy 的 uvicorn 与
    # telethon 在此期间可能被拉起，谁最后登记谁生效。
    install_shutdown_handlers(main_loop)

    if admin_server is not None:
        ADMIN_SERVER = admin_server
        try:
            mount_admin_router(admin_server)
            log.info("管理控制台已挂载到 Web API 同端口（/admin）")
        except Exception:
            log.exception("管理控制台路由挂载失败，继续运行")

    _session_reload_event = threading.Event()

    def _on_session_updated():
        _session_reload_event.set()
        try:
            asyncio.run_coroutine_threadsafe(_reload_tg_session(), main_loop)
        except Exception:
            log.exception("调度 session 更新失败")

    # M-18：懒缩略图通道在 webapi 起线程之前建好，首个画廊请求不再临时拉池
    configure_lazy_lane(thumb_workers())
    start_webapi(
        host=str(CFG.get("admin", {}).get("host", "0.0.0.0")),
        port=int(CFG.get("webapi", {}).get("port", 8090)),
        on_session_updated=_on_session_updated,
    )
    if CFG.get("botproxy", {}).get("enabled", True):
        try:
            start_botproxy(
                host=str(CFG.get("admin", {}).get("host", "0.0.0.0")),
                port=int(CFG.get("botproxy", {}).get("port", 8091)),
            )
        except Exception:
            log.exception("Bot API 代理服务启动失败，继续运行")

    start_background(ai_queue_task(), 'AI 队列调度')

    # -----------------------------------------------------
    # 连接 Telegram
    # -----------------------------------------------------

    retry_seconds = max(
        5,
        int(RUNTIME_CFG.get("connect_retry_seconds", 30)),
    )
    max_retries = max(
        1,
        int(RUNTIME_CFG.get("connect_max_retries", 10)),
    )
    # 上次退出原因（读并清除标记；连接成功后据此补发恢复告警）
    prev_failure = _consume_connect_failure()
    prev_fatal = bool(prev_failure and prev_failure[1])
    fail_count = 0
    while True:
        try:
            await CLIENT.connect()
            global CURRENT_DC
            try:
                CURRENT_DC = CLIENT.session.dc_id
            except Exception:
                CURRENT_DC = None
            break
        except asyncio.CancelledError:
            raise
        except Exception as error:
            fail_count += 1
            fatal = _is_fatal_connect_error(error)
            log.error(
                "Telegram 连接失败（第 %d/%d 次）：%s%s",
                fail_count,
                max_retries,
                type(error).__name__,
                "（不可重试，建议到 /tg/login 重新登录）" if fatal else "",
            )
            try:
                await CLIENT.disconnect()
            except Exception:
                pass
            if fatal:
                if "AuthKeyDuplicated" in type(error).__name__:
                    _backup_duplicated_session()
                if prev_fatal:
                    # 重启后仍遇不可重试错误：停止自动重启，保留管理页等待重新登录
                    log.critical(
                        "重启后仍遇不可重试连接错误，暂停自动重启；"
                        "请到 Web API 的 /tg/login 页面重新登录后由 Docker 恢复运行。"
                    )
                    while not _session_reload_event.is_set():
                        await asyncio.sleep(5)
                    log.info("网页登录已落地，退出进程由 Docker 重启应用新账号")
                    return
                _mark_connect_failure(fail_count, True)
                log.critical(
                    "Telegram 连接出现不可重试错误（%s），进程退出由 Docker 重启。",
                    type(error).__name__,
                )
                try:
                    await BOT_NOTIFIER.send(
                        "🔴 <b>TG 图库采集器 · 连接异常</b>\n\n"
                        "Telegram 连接出现不可重试错误（<code>"
                        + str(type(error).__name__)
                        + "</code>），进程将退出并由 Docker 自动重启。\n"
                        "若反复出现，请到管理页 /tg/login 重新登录。"
                    )
                except Exception:
                    pass
                raise SystemExit(3)
            if fail_count >= max_retries:
                _mark_connect_failure(fail_count, False)
                log.critical(
                    "Telegram 连续 %d 次连接失败，进程退出由 Docker 重启。",
                    fail_count,
                )
                try:
                    await BOT_NOTIFIER.send(
                        "🟠 <b>TG 图库采集器 · 连接中断</b>\n\n"
                        "Telegram 连续 "
                        + str(fail_count)
                        + " 次连接失败，进程将退出并由 Docker 自动重启。"
                    )
                except Exception:
                    pass
                raise SystemExit(3)
            await asyncio.sleep(retry_seconds)

    if not await CLIENT.is_user_authorized():
        log.warning(
            "采集器 session 未授权：请在 Web API 的 /tg/login 页面完成登录，"
            "登录成功后进程将自动退出并由 Docker 重启应用新账号。服务保持运行中。"
        )
        # 保持 admin/webapi 运行，等待网页登录落地（回调会置位事件）
        while not _session_reload_event.is_set():
            await asyncio.sleep(5)
        log.info("网页登录已落地，退出进程由 Docker 重启应用新账号")
        return

    # -----------------------------------------------------
    # 初始化通知
    # -----------------------------------------------------

    NOTIFIER = TelegramNotify(
        CLIENT,
        CFG,
    )

    log.info(
        "通知配置：%s",
        CFG.get(
            "notify",
            {},
        ),
    )

    if prev_failure:
        _pf_count = int(prev_failure[0] or 0)
        await safe_notify(
            "send",
            "🟠 <b>TG 图库采集器 · 已自动恢复</b>\n\n"
            "曾因 Telegram 连接问题（连续 "
            + str(_pf_count)
            + " 次失败）自动重启，现已恢复运行。",
        )

    # -----------------------------------------------------
    # 解析频道
    # -----------------------------------------------------

    await resolve_channels()

    spawn_resident(config_watch_task(), "config_watch")

    # -----------------------------------------------------
    # 启动通知
    # -----------------------------------------------------

    try:

        await NOTIFIER.startup(
            channel_count=len(
                CHANNEL_BY_ID
            ),
            proxy=proxy_description(
                CFG
            ),
            library=str(LIBRARY_DIR),
        )

    except Exception:

        log.exception(
            "启动通知发送失败"
        )

    # -----------------------------------------------------
    # 启动常驻后台任务（L-12：登记在 RESIDENT_TASKS，退出时统一取消）
    # -----------------------------------------------------

    spawn_resident(download_history(), "history_backfill")
    spawn_resident(connection_monitor_task(), "connection_monitor")
    spawn_resident(database_maintenance_task(), "db_maintenance")
    spawn_resident(disk_alert_task(), "disk_alert")
    spawn_resident(dedupe_task(), "dedupe")
    spawn_resident(channel_recheck_task(), "channel_recheck")
    spawn_resident(cleanup_task(), "cleanup")
    spawn_resident(stall_monitor_task(), "stall_monitor")
    spawn_resident(daily_report_task(), "daily_report")

    # -----------------------------------------------------
    # 保持运行
    # -----------------------------------------------------

    try:

        # 再登记一次：webapi/botproxy 的 uvicorn 是在后台线程起的（它的
        # capture_signals 只在主线程生效），但 telethon 等依赖仍可能在启动过程中
        # 动过主线程的信号处置，这里保证最后登记的是我们。
        install_shutdown_handlers(main_loop)
        await SHUTDOWN_GATE.until_stopped(CLIENT.run_until_disconnected())

    except Exception as error:

        log.exception(
            "Telegram 主连接异常"
        )

        _main_err_sent = await safe_notify(
            "error",
            "Telegram 主连接异常",
            repr(error),
        )

        if not _main_err_sent:

            try:

                await BOT_NOTIFIER.send(
                    "🔴 <b>TG 图库采集器 · 主连接异常</b>\n\n"
                    "Telegram 主连接已断开，进程将退出并由 Docker 自动重启。"
                )

            except Exception:

                pass

        raise

    finally:

        # 停机顺序：停止接单 → 等在途重任务收尾 → 取消常驻 → checkpoint → 关库。
        # 异常退出（主连接炸掉）也走同一套：先置闸门，清理期间不会再有新任务进来。
        SHUTDOWN_GATE.begin("进程退出清理")

        if admin_server is not None:
            await asyncio.to_thread(
                admin_server.stop
            )

        # 等在途重任务：M-03 之后锁释放就等于线程真跑完，任务自己的状态落盘也就完成了。
        try:
            await SHUTDOWN_GATE.drain(HEAVY_TASK_LOCK)
        except Exception:
            log.warning("等待在途重任务时出错，直接继续停机", exc_info=True)

        # L-12：取消清单来自登记结果，不再手工罗列——新增常驻任务忘了加列表，
        # 以前会一直活到进程被强杀。
        residents = [t for t in RESIDENT_TASKS.values() if not t.done()]
        for task in residents:
            task.cancel()
        if residents:
            await asyncio.gather(
                *residents,
                return_exceptions=True,
            )

        dynamic_tasks = list(DYNAMIC_TASKS)
        for task in dynamic_tasks:
            task.cancel()
        if dynamic_tasks:
            await asyncio.gather(
                *dynamic_tasks,
                return_exceptions=True,
            )

        try:
            await CLIENT.disconnect()
        except Exception:
            # 远端不配合不能连带跳过 checkpoint 与关库。
            log.warning("停机断开 Telegram 连接失败", exc_info=True)
        # 停机前把 WAL 归并回主库：容器是 ZFS 上的 bind 挂载，残留的 -wal/-shm 会让
        # 下一次启动（或备份脚本）先看到不一致的边车文件。TRUNCATE 而不是 PASSIVE，
        # 因为维护窗口的备份也按「WAL 已清空」为前提（app/db.py 的 checkpoint 注释）。
        try:
            # TRUNCATE 要把 WAL 真清空，15k 行的库上不是零成本；和其余维护一样
            # 走 to_thread，别在收尾这一刻卡住事件循环（tests/test_db_maintenance_locks.py 钉着）。
            await asyncio.to_thread(DB.checkpoint, "TRUNCATE")
        except Exception:
            log.warning("停机 WAL checkpoint 失败（下次启动会自行恢复 WAL）", exc_info=True)
        DB.close()


# =========================================================
# 入口
# =========================================================

if __name__ == "__main__":

    asyncio.run(
        main()
    )
