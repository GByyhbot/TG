import time
import unittest

from app import redis_conn as rc


class RedisCooldownTests(unittest.TestCase):
    def setUp(self):
        rc._client = None
        rc._last_failed = 0.0
        rc._memory_counts.clear()
        rc._degraded_count = 0

    def test_cooldown_returns_none_without_reconnect(self):
        rc._last_failed = time.monotonic()  # 刚失败，冷却窗口内
        # 不应尝试 import/连接 Redis，应立即返回 None
        self.assertIsNone(rc.get_redis())

    def test_handle_failure_resets_client_and_arms_cooldown(self):
        rc._client = object()
        rc._handle_failure()
        self.assertIsNone(rc._client)
        self.assertIsNone(rc.get_redis())

    def test_memory_fallback_during_cooldown(self):
        rc._handle_failure()  # 进入冷却，避免测试真实连接
        self.assertEqual(rc.incr_daily_download(1), 1)
        self.assertEqual(rc.incr_daily_download(2), 3)
        self.assertEqual(rc.today_download_count(), 3)
        status = rc.status()
        self.assertFalse(status['ok'])
        self.assertGreaterEqual(status['degraded_count'], 1)


if __name__ == '__main__':
    unittest.main()
