# -*- coding: utf-8 -*-
"""M-32：时间表示的单一来源。

镜像里并存过 4 种写法（本地 naive / UTC naive / UTC ISO 带 Z / 带 +00:00 偏移），
容器 TZ=Asia/Shanghai 时「本地 naive」与 UTC 差 8 小时，读取方只能靠隐式约定补偿。
本测试锁两件事：
  1. 行为——common 的 4 个助手对这 4 种写法给出同一个绝对时刻；
  2. 棘轮——app/ 除 common.py 外不得再直接调用 datetime.now()/utcnow()，
     今日边界必须跟着 TZ 走而不是硬编码 +8。
"""
import ast
import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import common

APP_DIR = Path(__file__).resolve().parents[1] / 'app'

# 被测模块（批次 5 范围内的时间写入方）
SCANNED_MODULES = (
    'main.py', 'db.py', 'indexer.py', 'channel_guard.py',
    'ai_metrics.py', 'ai_validation.py', 'notify.py', 'redis_conn.py', 'admin.py',
)

LEGACY_SAMPLES = {
    'naive-UTC 空格格式（created_at / CURRENT_TIMESTAMP）': '2026-11-25 18:42:45',
    'Telethon ISO 带偏移（历史 message_date）': '2026-11-25T18:42:45+00:00',
    'UTC ISO 带 Z（channel_guard last_at）': '2026-11-25T18:42:45Z',
    '旧 ai_metrics timestamp（T 分隔无偏移，按「无偏移即 UTC」读取）': '2026-11-25T18:42:45',
}
INSTANT = datetime(2026, 11, 25, 18, 42, 45, tzinfo=timezone.utc)


class HelperRoundTripTests(unittest.TestCase):
    def test_parse_utc_accepts_every_historical_shape(self):
        # 前三条本来就代表同一时刻；第四条按「无偏移即 UTC」的既定约定解释。
        for label, text in LEGACY_SAMPLES.items():
            with self.subTest(representation=label):
                self.assertEqual(common.parse_utc(text), INSTANT)
                self.assertEqual(common.to_utc_db(text), '2026-11-25 18:42:45')
                self.assertEqual(common.to_utc_iso(text), '2026-11-25T18:42:45Z')

    def test_db_format_matches_sqlite_current_timestamp(self):
        # 落库文本必须能与 CURRENT_TIMESTAMP 直接做字符串范围比较，
        # 否则 _today_bounds / 日期筛选会整体错位。
        row = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        self.assertRegex(common.to_utc_db(INSTANT), r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
        self.assertEqual(len(common.to_utc_db(INSTANT)), len(row))
        self.assertNotEqual(common.to_utc_db(INSTANT), common.to_utc_iso(INSTANT))

    def test_epoch_and_aware_inputs_are_normalised(self):
        epoch = INSTANT.timestamp()
        self.assertEqual(common.to_utc_db(epoch), '2026-11-25 18:42:45')
        east = INSTANT.astimezone(timezone(timedelta(hours=8)))
        self.assertEqual(common.to_utc_db(east), '2026-11-25 18:42:45')
        self.assertEqual(common.to_utc_iso(east), '2026-11-25T18:42:45Z')

    def test_empty_and_bad_input_fail_loudly(self):
        for bad in ('', '   ', 'yesterday'):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    common.parse_utc(bad)

    def test_utc_now_is_aware(self):
        self.assertIsNotNone(common.utc_now().tzinfo)
        self.assertEqual(common.utc_now().utcoffset(), timedelta(0))


class LocalTzTests(unittest.TestCase):
    def setUp(self):
        self._saved_tz = os.environ.get('TZ')
        common._local_tz_cache.clear()

    def tearDown(self):
        if self._saved_tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = self._saved_tz
        common._local_tz_cache.clear()

    def _offset(self, name):
        if name is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = name
        common._local_tz_cache.clear()
        return common.local_tz().utcoffset(None) or datetime.now(common.local_tz()).utcoffset()

    def test_tz_env_drives_the_offset(self):
        # 生产 Compose 设 Asia/Shanghai；TZ 未设置时按 UTC，不再假定 +8。
        self.assertEqual(self._offset('Asia/Shanghai'), timedelta(hours=8))
        self.assertEqual(self._offset('UTC'), timedelta(0))
        self.assertEqual(self._offset(None), timedelta(0))

    def test_posix_style_fallback_keeps_the_sign_convention(self):
        # POSIX 的符号与 ISO 8601 相反：'XXX-5' 表示 UTC+5。
        self.assertEqual(self._offset('XXX-5'), timedelta(hours=5))
        self.assertEqual(self._offset('XXX+5'), timedelta(hours=-5))

    def test_result_is_cached_per_name(self):
        os.environ['TZ'] = 'Asia/Shanghai'
        common._local_tz_cache.clear()
        first = common.local_tz()
        self.assertIs(common.local_tz(), first)
        self.assertEqual(list(common._local_tz_cache), ['Asia/Shanghai'])

    def test_local_stamp_follows_tz(self):
        os.environ['TZ'] = 'Asia/Shanghai'
        common._local_tz_cache.clear()
        self.assertEqual(common.local_stamp(INSTANT), '2026-11-26 02:42:45')
        os.environ['TZ'] = 'UTC'
        common._local_tz_cache.clear()
        self.assertEqual(common.local_stamp(INSTANT), '2026-11-25 18:42:45')


class TodayBoundsTests(unittest.TestCase):
    def setUp(self):
        from app.db import Database
        self.db = Database.__new__(Database)  # 只测纯函数边界，不建库
        self._saved_tz = os.environ.get('TZ')
        common._local_tz_cache.clear()

    def tearDown(self):
        if self._saved_tz is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = self._saved_tz
        common._local_tz_cache.clear()

    def test_bounds_are_one_local_day_apart_and_db_formatted(self):
        for name in ('Asia/Shanghai', 'UTC', 'America/New_York'):
            os.environ['TZ'] = name
            common._local_tz_cache.clear()
            start, end = self.db._today_bounds()
            with self.subTest(TZ=name):
                # 边界本身是 UTC 串，本地零点会落到前一天的 16:00:00 之类
                self.assertRegex(start, r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
                delta = common.parse_utc(end) - common.parse_utc(start)
                # 自然日长度：无 DST 时 24h，有 DST 时 23/25h——绝不再是硬编码的 +8。
                self.assertIn(delta, (timedelta(hours=23), timedelta(hours=24), timedelta(hours=25)))
                self.assertEqual(common.parse_utc(start).astimezone(common.local_tz()).hour, 0)

    def test_shanghai_boundary_matches_the_previous_hardcoded_behaviour(self):
        # 生产环境的 TZ 与旧硬编码 +8 等价，本次改动不移动今日统计的边界。
        os.environ['TZ'] = 'Asia/Shanghai'
        common._local_tz_cache.clear()
        start, _ = self.db._today_bounds()
        tz8 = timezone(timedelta(hours=8))
        legacy = datetime.now(tz8).replace(hour=0, minute=0, second=0, microsecond=0)
        self.assertEqual(start, legacy.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))


class NoRawClockTests(unittest.TestCase):
    """棘轮：app/ 里除 common.py 外不得再直接读「裸时钟」。"""

    def _calls(self, source):
        tree = ast.parse(source)
        hits = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            base = node.func.value
            if not (isinstance(base, ast.Name) and base.id == 'datetime'):
                continue
            if node.func.attr in ('now', 'utcnow'):
                hits.append(node.func.attr)
        return hits

    def test_no_module_bypasses_the_helpers(self):
        offenders = {}
        for name in SCANNED_MODULES:
            path = APP_DIR / name
            hits = self._calls(path.read_text(encoding='utf-8-sig'))
            if hits:
                offenders[name] = hits
        self.assertEqual(offenders, {}, f'app/ 仍存在裸时钟调用：{offenders}')

    def test_scanner_is_not_vacuous(self):
        synthetic = (
            'from datetime import datetime\n'
            'def f():\n'
            '    return datetime.now().isoformat(), datetime.utcnow()\n'
        )
        self.assertEqual(sorted(self._calls(synthetic)), ['now', 'utcnow'])


class DbMessageDateFormatTests(unittest.TestCase):
    def test_ingest_writes_db_format_not_iso_with_offset(self):
        source = (APP_DIR / 'main.py').read_text(encoding='utf-8-sig')
        # 入库前 message_date 必须过 to_utc_db，不再直接 isoformat()（带 +00:00 的旧写法）。
        self.assertIn('message_date = to_utc_db(message_date)', source)
        self.assertNotIn('message_date.isoformat()', source)


class DocDriftTests(unittest.TestCase):
    def test_no_hardcoded_plus_eight_left_in_db(self):
        source = (APP_DIR / 'db.py').read_text(encoding='utf-8-sig')
        self.assertIsNone(
            re.search(r'timedelta\(hours=8\)', source),
            '_today_bounds 必须从 TZ 推导，不再硬编码 UTC+8',
        )


if __name__ == '__main__':
    unittest.main()
