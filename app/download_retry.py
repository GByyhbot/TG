# -*- coding: utf-8 -*-
"""下载重试退避 + 临时文件清理（T-04，批次 7：从 `app/main.py` 抽出）。

抽出来的唯一动机是可测：`app.main` 在 import 期就 `load_config()` / `ensure_dirs()`，
测试没法真实 import，只能把函数节点 AST 抽出来 `exec`——那种测法既测不到「main 有没有
调用它」，改了签名也照样绿（`docs/review/2026-11-24/ops.md` 的 T-04 就是这么说的）。
本模块把协作者全部显式传入（临时目录、下载闸、日志、session 备份回调），`app/main.py`
只剩参数绑定，`tests/test_resource_recovery.py` 因此改成 `from app.download_retry import ...`。

三条不变的行为口径（迁移前后逐条对拍过）：
1. `asyncio.CancelledError` 必须先于 `except Exception` 重抛，否则优雅停机取消下载会被当成
   一次普通失败继续重试（§24 的停机链路依赖这一点）。
2. `AuthKeyDuplicatedError` 走 `break` → 函数返回 `None`，调用方按「session 已失效待重登」处理，
   不进无限重试。
3. 清理临时文件只删本条消息的：前缀 `c_1` 不得带走 `c_10`，所以名字必须等于 base 或 `base.` 开头。
"""
import asyncio
import logging
from pathlib import Path

from telethon.errors import AuthKeyDuplicatedError

from .common import safe_slug

log = logging.getLogger("tgcollector")


def cleanup_message_temp(tmp_dir, channel_key, message_id, *, slug=safe_slug):
    """删掉本条消息留下的临时文件（含无扩展名的半成品），不碰同前缀的其它消息。"""
    base = f'{slug(channel_key)}_{message_id}'
    for path in Path(tmp_dir).glob(base + '*'):
        if path.name != base and not path.name.startswith(base + '.'):
            continue
        try:
            path.unlink()
        except OSError:
            pass


async def download_media_with_retry(message, tmp_base, channel_key, cfg, *,
                                    tmp_dir, limiter, backup_session=None, logger=None):
    """按 `retry_attempts` / `retry_backoff_seconds` 指数退避重试一次下载。

    `limiter` 是 `DownloadLimiter`（等限速窗口，不是并发闸）；`backup_session` 只在
    AuthKeyDuplicated 时调用，把已作废的 session 文件改名备份。
    """
    logger = logger or log
    attempts = max(1, int(cfg.get('retry_attempts', 3) or 1))
    backoff = max(0.0, float(cfg.get('retry_backoff_seconds', 3) or 0))

    for attempt in range(1, attempts + 1):
        await limiter.wait()
        try:
            return await message.download_media(file=str(tmp_base))
        except asyncio.CancelledError:
            raise
        except AuthKeyDuplicatedError:
            logger.error(
                "采集器 session 因被多个 IP 同时使用，已被 Telegram 判定失效（AuthKeyDuplicated）。"
                "旧 session 已自动备份，请到 Web API 的 /tg/login 页面重新登录新账号。"
            )
            if backup_session is not None:
                backup_session()
            # 退出重试，走下方“未授权”引导登录流程，避免无限重试
            break
        except Exception:
            cleanup_message_temp(tmp_dir, channel_key, message.id)
            if attempt >= attempts:
                raise
            delay = backoff * (2 ** (attempt - 1))
            logger.warning(
                '下载失败，将在 %.1f 秒后重试 (%s/%s)',
                delay,
                attempt,
                attempts,
            )
            if delay:
                await asyncio.sleep(delay)
