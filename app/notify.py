import asyncio
import logging
import os
from html import escape
from time import monotonic

from .common import local_stamp


log = logging.getLogger("notify")

SEPARATOR = "━━━━━━━━━━━━━━"

# Bot API 对同一会话约 1 条/秒；切块通知必须按这个间隔顺序发（L-15）。
BOT_CHUNK_INTERVAL = 1.0


def _html(value):
    return escape(str(value), quote=False)


def _now():
    return local_stamp()  # M-32：告警正文给人看，显式取 TZ 本地时间


def _stats(rows, limit=20):
    if not rows:
        return "<i>暂无新增</i>"

    rows = list(rows)
    lines = [
        f"• {_html(label)}　<b>{int(count)}</b> 张"
        for label, count in rows[:limit]
    ]
    if len(rows) > limit:
        lines.append(f"<i>另有 {len(rows) - limit} 项未展开</i>")
    return "\n".join(lines)


class TelegramNotify:

    def __init__(self, client, cfg):
        self.client = client
        self.cfg = cfg
        self._error_state = {}
        self._bot = BotNotifier(cfg)

    def _config(self):
        return self.cfg.get("notify", {})

    def _report_config(self):
        return self._config().get("report", {})

    def enabled(self):
        return bool(self._config().get("enabled", False))

    def target(self):
        return self._config().get("target", "")

    @staticmethod
    def _split_chunks(text, limit=4000):
        """按 Telegram 4096 消息上限切块（优先在换行处断开）。

        日报/长通知超限时 bot 与 userbot 两条通道都会整条失败——先切块再发送。
        """
        if len(text) <= limit:
            return [text]
        chunks = []
        current = ""
        for line in text.split("\n"):
            candidate = (current + "\n" + line) if current else line
            if len(candidate) > limit:
                if current:
                    chunks.append(current)
                while len(line) > limit:
                    chunks.append(line[:limit])
                    line = line[limit:]
                current = line
            else:
                current = candidate
        if current:
            chunks.append(current)
        return chunks or [text]

    def report_enabled(self, name):
        return bool(self._report_config().get(name, False))

    async def send(self, text):
        if not self.enabled():
            return False

        target = self.target()

        if not target:
            log.warning("notify.target 未配置")
            return False

        # 统一走 bot 通道（不依赖 userbot 会话状态）；bot 失败时回退 userbot。
        # 超 4096 上限先切块，避免整条消息在两条通道上同时静默失败。
        chunks = self._split_chunks(text)
        # L-15：切块以前用 gather 并发发往同一 chat，直接撞 Bot API 的
        # 「同一会话每秒 1 条」限制——all() 为假后整条走 userbot 回退，
        # 而 bot 那几块其实已经送达，用户收到重复且乱序的通知。
        sent = await self._send_bot_chunks(chunks)
        if sent == len(chunks):
            return True
        if sent:
            # 已送达的前缀不能重发，否则又变成双倍消息。
            log.warning("bot 通知仅送达 %d/%d 块，剩余部分走 userbot 回退", sent, len(chunks))

        try:
            for chunk in chunks[sent:]:
                await self.client.send_message(
                    target,
                    chunk.strip(),
                    parse_mode="html",
                    link_preview=False,
                )
            log.info("通知发送成功（userbot 回退）：%s", target)
            return True

        except Exception:
            log.exception("通知发送失败：%s", target)
            return False

    async def _send_bot_chunks(self, chunks):
        """顺序发送切块，失败块间隔后重试一次；返回已成功送达的块数。"""
        sent = 0
        for chunk in chunks:
            if not await self._bot.send(chunk):
                await asyncio.sleep(BOT_CHUNK_INTERVAL)
                if not await self._bot.send(chunk):
                    break
            sent += 1
            if sent < len(chunks):
                await asyncio.sleep(BOT_CHUNK_INTERVAL)
        return sent

    async def notify(self, text):
        """safe_notify(kind="notify") 的目标方法：与 send 同义。"""
        return await self.send(text)

    async def startup(self, channel_count, proxy, library):
        if not self.report_enabled("startup"):
            return False

        return await self.send(
            f"""
🟢 <b>TG 图库采集器 · 已启动</b>
<i>服务已就绪，正在监听新消息</i>

{SEPARATOR}
🕒 <b>启动时间</b>　<code>{_now()}</code>
📡 <b>监控频道</b>　<b>{int(channel_count)}</b> 个
🌐 <b>网络代理</b>　{_html(proxy)}
🗂 <b>图库目录</b>　<code>{_html(library)}</code>
"""
        )

    async def test_message(self):
        return await self.send(
            f"""
🧪 <b>TG 图库采集器 · 通知测试</b>

{SEPARATOR}
🕒 <b>测试时间</b>　<code>{_now()}</code>
✅ 通知通道工作正常。
"""
        )

    async def error(self, title, detail):
        if not self.report_enabled("error"):
            return False

        title_key = str(title)
        now = monotonic()
        cooldown = max(
            0,
            int(self._config().get("error_cooldown_seconds", 300)),
        )
        previous = self._error_state.get(title_key)
        if previous and now - previous["sent_at"] < cooldown:
            previous["suppressed"] += 1
            return False

        detail_text = str(detail).strip() or "无详细信息"
        suppressed = int(previous["suppressed"]) if previous else 0
        if suppressed:
            detail_text = f"期间已合并 {suppressed} 条同类异常。\n\n{detail_text}"
        if len(detail_text) > 2500:
            detail_text = detail_text[:2500] + "\n…内容已截断"

        sent = await self.send(
            f"""
🔴 <b>TG 图库采集器 · 运行异常</b>
<i>请检查以下错误信息</i>

{SEPARATOR}
🏷 <b>异常类型</b>　{_html(title)}
🕒 <b>发生时间</b>　<code>{_now()}</code>

<b>错误详情</b>
<pre>{_html(detail_text)}</pre>
"""
        )
        if sent:
            self._error_state[title_key] = {
                "sent_at": now,
                "suppressed": 0,
            }
        return sent

    async def reconnect(self, status):
        if not self.report_enabled("reconnect"):
            return False

        if status == "lost":
            return await self.send(
                f"""
🟠 <b>Telegram · 连接中断</b>

{SEPARATOR}
🕒 <b>检测时间</b>　<code>{_now()}</code>
🔄 系统正在自动重连，无需手动操作。
"""
            )

        if status == "ok":
            return await self.send(
                f"""
🟢 <b>Telegram · 连接已恢复</b>

{SEPARATOR}
🕒 <b>恢复时间</b>　<code>{_now()}</code>
✅ 采集任务已继续运行。
"""
            )

        return False

    async def daily(
        self,
        *,
        report_date,
        saved,
        saved_size,
        duplicate,
        failed,
        category_stats,
        channel_stats,
        total_images,
        total_size,
        channel_count,
        proxy,
    ):
        if not self.report_enabled("daily"):
            return False

        return await self.send(
            f"""
📊 <b>TG 图库 · 每日简报</b>
🗓 <code>{_html(report_date)}</code>

{SEPARATOR}
<b>📥 今日采集</b>
🟢 新增　<b>{int(saved)}</b> 张　·　{_html(saved_size)}
♻️ 重复　<b>{int(duplicate)}</b> 张
🔴 失败　<b>{int(failed)}</b> 条

<b>🗂 分类统计</b>
{_stats(category_stats)}

<b>📡 来源频道</b>
{_stats(channel_stats)}

<b>🏞 图库总计</b>
图片　<b>{int(total_images)}</b> 张
容量　<b>{_html(total_size)}</b>

<b>⚙️ 运行状态</b>
监控　<b>{int(channel_count)}</b> 个频道
代理　{_html(proxy)}
"""
        )


BOT_TOKEN_PATH = os.getenv("TG_BOT_TOKEN_FILE", "/data/tgbot-token.txt")


def load_bot_token():
    """读取 bot token 文件内容（形如 123456:ABC...），失败返回 None。"""
    try:
        with open(BOT_TOKEN_PATH, encoding="utf-8") as fh:
            token = fh.read().strip()
        return token or None
    except Exception:
        return None


class BotNotifier:
    """通过 Bot API 代理（botproxy）用 bot 发送通知。

    userbot（TelegramClient）不可用时（连接失败 / 会话失效等）的独立通道，
    与 TelegramNotify 的 client.send_message 通道互补。
    """

    def __init__(self, cfg):
        self.cfg = cfg

    def _target(self):
        return (self.cfg.get("notify", {}) or {}).get("target", "")

    async def send(self, text):
        token = load_bot_token()
        if not token:
            log.warning("未找到 bot token 文件：%s", BOT_TOKEN_PATH)
            return False
        target = self._target()
        if not target:
            log.warning("notify.target 未配置，bot 通知无法发送")
            return False
        base = "http://127.0.0.1:%d" % int(
            (self.cfg.get("botproxy", {}) or {}).get("port", 8091)
        )
        try:
            import aiohttp
        except ImportError:
            log.warning("aiohttp 不可用，bot 通知发送失败")
            return False
        # 失败自动重试 1 次（延时 2s），应对 botproxy / socks 代理瞬时抖动
        last_error = None
        for attempt in range(2):
            try:
                # total=15s：该函数被采集主循环 await，无超时会在代理挂起时阻塞采集数分钟
                timeout = aiohttp.ClientTimeout(total=15, connect=5)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(
                        f"{base}/bot{token}/sendMessage",
                        data={
                            "chat_id": target,
                            "text": text,
                            "parse_mode": "HTML",
                        },
                    ) as resp:
                        data = await resp.json(content_type=None)
                if data.get("ok"):
                    log.info("bot 通知发送成功：%s", target)
                    return True
                last_error = data.get("description") or "未知错误"
            except Exception as exc:
                last_error = str(exc)
            if attempt == 0:
                log.warning("bot 通知第 1 次发送失败（%s），2 秒后重试", last_error)
                await asyncio.sleep(2)
        log.warning("bot 通知重试后仍失败：%s", last_error)
        return False

