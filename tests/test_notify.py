import unittest
from unittest.mock import AsyncMock, patch

from app.notify import TelegramNotify


class TelegramNotifyTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.client = AsyncMock()
        self.notifier = TelegramNotify(
            self.client,
            {
                "notify": {
                    "enabled": True,
                    "target": "@notice",
                    "report": {
                        "startup": True,
                        "daily": True,
                        "error": True,
                        "reconnect": True,
                    },
                }
            },
        )

    async def test_send_uses_html_without_link_preview(self):
        sent = await self.notifier.send("  <b>消息</b>  ")

        self.assertTrue(sent)
        self.client.send_message.assert_awaited_once_with(
            "@notice",
            "<b>消息</b>",
            parse_mode="html",
            link_preview=False,
        )

    async def test_notify_alias_delegates_to_send(self):
        # safe_notify(kind="notify") 全线依赖该方法（2026-11-20 前缺失导致 5 处通知静默失败）
        self.assertTrue(hasattr(TelegramNotify, "notify"))
        with patch.object(self.notifier, "send", new=AsyncMock(return_value=True)) as mock_send:
            result = await self.notifier.notify("hi")
        self.assertTrue(result)
        mock_send.assert_awaited_once_with("hi")

    async def test_startup_template_escapes_dynamic_values(self):
        await self.notifier.startup(
            channel_count=3,
            proxy="direct <none>",
            library="/data/A&B",
        )

        message = self.client.send_message.await_args.args[1]
        self.assertIn("<b>TG 图库采集器 · 已启动</b>", message)
        self.assertIn("direct &lt;none&gt;", message)
        self.assertIn("<code>/data/A&amp;B</code>", message)

    async def test_test_message_uses_notification_channel(self):
        sent = await self.notifier.test_message()

        self.assertTrue(sent)
        message = self.client.send_message.await_args.args[1]
        self.assertIn("通知测试", message)

    async def test_error_template_escapes_preformatted_detail(self):
        await self.notifier.error(
            "下载 <失败>",
            "token=A&B\n<network>",
        )

        message = self.client.send_message.await_args.args[1]
        self.assertIn("下载 &lt;失败&gt;", message)
        self.assertIn(
            "<pre>token=A&amp;B\n&lt;network&gt;</pre>",
            message,
        )

    async def test_same_error_is_throttled_and_later_summarized(self):
        with patch(
            'app.notify.monotonic',
            side_effect=[100.0, 101.0, 401.0],
        ):
            first = await self.notifier.error('下载失败', 'one')
            second = await self.notifier.error('下载失败', 'two')
            third = await self.notifier.error('下载失败', 'three')

        self.assertTrue(first)
        self.assertFalse(second)
        self.assertTrue(third)
        self.assertEqual(self.client.send_message.await_count, 2)
        message = self.client.send_message.await_args.args[1]
        self.assertIn('期间已合并 1 条同类异常', message)

    async def test_daily_template_formats_and_escapes_stats(self):
        await self.notifier.daily(
            report_date="2026-08-15",
            saved=12,
            saved_size="3.5 MB",
            duplicate=2,
            failed=1,
            category_stats=[("古风 & 汉服", 8)],
            channel_stats=[("<测试频道>", 4)],
            total_images=108,
            total_size="25 MB",
            channel_count=3,
            proxy="SOCKS5",
        )

        message = self.client.send_message.await_args.args[1]
        self.assertIn("<b>TG 图库 · 每日简报</b>", message)
        self.assertIn("古风 &amp; 汉服", message)
        self.assertIn("&lt;测试频道&gt;", message)
        self.assertIn("新增　<b>12</b> 张", message)

    async def test_disabled_report_is_not_sent(self):
        self.notifier.cfg["notify"]["report"]["daily"] = False

        result = await self.notifier.daily(
            report_date="2026-08-15",
            saved=0,
            saved_size="0 B",
            duplicate=0,
            failed=0,
            category_stats=[],
            channel_stats=[],
            total_images=0,
            total_size="0 B",
            channel_count=0,
            proxy="无",
        )

        self.assertFalse(result)
        self.client.send_message.assert_not_awaited()
