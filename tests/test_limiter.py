import unittest

from app.limiter import DownloadLimiter


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class DownloadLimiterTests(unittest.IsolatedAsyncioTestCase):
    async def test_minute_limit_waits_and_prunes_history(self):
        clock = FakeClock()
        limiter = DownloadLimiter(
            {
                'delay': {'enabled': False},
                'limit': {'minute': 2},
            },
            clock=clock,
            sleep=clock.sleep,
        )

        await limiter.wait()
        await limiter.wait()
        await limiter.wait()

        self.assertEqual(clock.now, 60.0)
        # 60 秒前的两次事件已被剪枝，只保留当前窗口内的 1 次
        self.assertEqual(sum(map(len, limiter.events.values())), 1)

    async def test_configured_delay_is_applied(self):
        clock = FakeClock()
        limiter = DownloadLimiter(
            {'delay': {'enabled': True, 'min': 2, 'max': 2}},
            clock=clock,
            sleep=clock.sleep,
        )
        await limiter.wait()
        self.assertEqual(clock.now, 2.0)

    async def test_reconfigure_preserves_usage_and_applies_new_limit(self):
        clock = FakeClock()
        limiter = DownloadLimiter(
            {'delay': {'enabled': False}, 'limit': {'minute': 2}},
            clock=clock,
            sleep=clock.sleep,
        )
        await limiter.wait()

        limiter.reconfigure(
            {'delay': {'enabled': False}, 'limit': {'minute': 1, 'hour': 10}}
        )

        self.assertEqual(limiter.window_usage()['minute']['count'], 1)
        self.assertEqual(limiter.window_usage()['minute']['limit'], 1)
        self.assertEqual(limiter.window_usage()['hour']['count'], 0)
        await limiter.wait()
        self.assertEqual(clock.now, 60.0)
