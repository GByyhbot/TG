# -*- coding: utf-8 -*-
"""批次 5 维护窗口与调度回归（M-13 / M-14 / M-15）。

M-13：审核数据维护（similar_review.maintain）失败不得拖垮整个维护窗口。
M-14：daily_task 事件循环被卡过窗口后当天要能补跑，且去重日期跨重启。
M-15：channel_recheck_task 启动读到 0 不得永久退出；口径统一到 recheck_seconds。
"""
import ast
import asyncio
import json
import logging
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

MAIN_SRC = (Path(__file__).resolve().parents[1] / 'app' / 'main.py').read_text(encoding='utf-8-sig')
MAIN_TREE = ast.parse(MAIN_SRC)


def _top(fn_name):
    for n in MAIN_TREE.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn_name:
            return n
    raise AssertionError(f'main.py 缺少 {fn_name}')


class MaintainIsolationTests(unittest.TestCase):
    """M-13：maintain 单独 try/except，失败后 checkpoint/quick_check/备份照跑。"""

    def test_maintain_wrapped_in_try(self):
        fn = _top('run_database_maintenance')
        guarded = set()
        for try_node in ast.walk(fn):
            if not isinstance(try_node, ast.Try) or not try_node.handlers:
                continue
            for call in ast.walk(try_node):
                if isinstance(call, ast.Attribute) and call.attr == 'maintain':
                    guarded.add('maintain')
        self.assertIn('maintain', guarded,
                      'M-13：maintain 未被 try/except 包裹，unlink 失败会跳过备份')

    def test_maintain_failure_still_reaches_backup(self):
        from app import similar_review
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        calls = []

        class _DB:
            DEFAULT_PROCESSED_KEEP_DAYS = 90
            DEFAULT_PROCESSED_ERROR_KEEP_DAYS = 180

            def checkpoint(self, *a):
                calls.append('checkpoint')

            def optimize(self):
                calls.append('optimize')

            def integrity_check(self):
                calls.append('quick_check')
                return True

            def prune_processed(self, *a):
                calls.append('prune')
                return {}

            def backup_to(self, path):
                calls.append('backup')

        env = dict(
            __name__='app.main', __package__='app', asyncio=asyncio, log=logging.getLogger('t'),
            CFG={'maintenance': {'enabled': True, 'repair_missing': False, 'backup_enabled': True}},
            DB=_DB(), LIBRARY_DIR=root, DATA_DIR=root,
            MAINTENANCE_LOCK=asyncio.Lock(), safe_notify=lambda *a: asyncio.sleep(0),
            now_local=lambda: datetime(2026, 11, 26, tzinfo=timezone.utc),
            _count_orphan_files=lambda: (0, 0, 0, []), os=os, json=json,
        )
        exec(compile(ast.Module(body=[_top('run_database_maintenance')], type_ignores=[]),
                     'main.py', 'exec'), env)
        try:
            with mock.patch.object(similar_review, 'maintain',
                                   side_effect=PermissionError('NAS read-only')):
                result = asyncio.run(env['run_database_maintenance'](force=True))
        finally:
            tmp.cleanup()
        self.assertIn('backup', calls, 'maintain 失败后备份被跳过（M-13 未修）')
        self.assertIn('quick_check', calls)
        self.assertFalse(result['skipped'])


class DailyCatchUpTests(unittest.TestCase):
    """M-14：过点且当天没跑成就补跑；去重日期落盘、跨重启生效。"""

    def _run_once(self, tmp, when, schedule, job, mark=None):
        root = Path(tmp)
        env = dict(
            __name__='app.main', __package__='app', asyncio=asyncio,
            log=logging.getLogger('t'), json=json, time=time, os=os,
            now_local=lambda: when, HEAVY_TASK_LOCK=asyncio.Lock(),
            wait_for_background_resources=lambda *a, **k: asyncio.sleep(0),
            DAILY_RUN_FILE=root / 'daily.json', DAILY_RETRY_SECONDS=600,
        )
        exec(compile(ast.Module(body=[_top('_load_daily_runs'), _top('_mark_daily_run'),
                                     _top('daily_task')], type_ignores=[]), 'main.py', 'exec'), env)
        if mark is not None:
            env['_mark_daily_run']('T', mark)

        async def drive():
            task = asyncio.ensure_future(env['daily_task'](
                'T', job, get_schedule=lambda: schedule, heavy=False))
            # 给一轮判定时间，然后取消（真实循环每 30 s 才醒一次）
            await asyncio.sleep(0.05)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        asyncio.run(drive())

    def test_missed_window_runs_later_same_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = []

            async def job():
                ran.append(1)

            # 计划 03:30，但第一次醒来已 05:00（事件循环曾卡住）→ 当天补跑
            self._run_once(tmp, datetime(2026, 11, 26, 5, 0, tzinfo=timezone.utc),
                           (True, 3, 30), job)
            self.assertEqual(ran, [1], '卡过窗口后当天应补跑')

    def test_not_yet_due_does_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = []

            async def job():
                ran.append(1)

            self._run_once(tmp, datetime(2026, 11, 26, 3, 0, tzinfo=timezone.utc),
                           (True, 3, 30), job)
            self.assertEqual(ran, [], '未到计划时刻不应运行')

    def test_already_ran_today_not_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = []
            when = datetime(2026, 11, 26, 20, 0, tzinfo=timezone.utc)

            async def job():
                ran.append(1)

            # 预置当天已跑过并落盘 → 补跑语义不得重复执行（跨重启去重）
            self._run_once(tmp, when, (True, 3, 30), job,
                           mark=when.strftime('%Y-%m-%d'))
            self.assertEqual(ran, [], '当天已跑过仍被补跑（M-14 未落盘去重）')

    def test_hour_minute_out_of_range_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = []

            async def job():
                ran.append(1)

            # 越界 hour 不得让 replace 抛 ValueError 杀死任务；钳制后按 23:59 判定
            self._run_once(tmp, datetime(2026, 11, 26, 23, 59, tzinfo=timezone.utc),
                           (True, 99, 99), job)
            self.assertEqual(ran, [1])


class ChannelRecheckGateTests(unittest.TestCase):
    """M-15：无启动期整体 return；启用与间隔共用一个钳制函数。"""

    def test_no_startup_return_kills_task_forever(self):
        # 旧写法：interval<=0 时 `return`，改回非 0 也不复活。现在启动阶段不得有裸 return。
        fn = _top('channel_recheck_task')
        for node in fn.body:
            if isinstance(node, ast.Return):
                self.fail('M-15：channel_recheck_task 启动期仍有 return（读到 0 会永久退出）')
            if isinstance(node, ast.If):
                returns = [r for r in node.body if isinstance(r, ast.Return)]
                # 顶层 if 里直接 return（非 await interval_task）视为启动闸门回归
                awaits = [n for n in ast.walk(node) if isinstance(n, ast.Await)]
                self.assertFalse(returns and not awaits,
                                 'M-15：启动期 if interval<=0: return 复活')

    def _max_600_calls(self, fn_name):
        """数真正的 max(600,…) 调用节点（避开 docstring 里对旧写法的文字引用）。"""
        fn = _top(fn_name)
        hits = []
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 'max' and node.args
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value == 600):
                hits.append(node)
        return hits

    def test_enabled_and_interval_share_one_clamp(self):
        fn = _top('channel_recheck_task')
        self.assertTrue(any(isinstance(n, ast.FunctionDef) and n.name == 'recheck_seconds'
                            for n in ast.walk(fn)), 'M-15：未收敛到统一 recheck_seconds()')
        # 600 下限只允许出现在钳制函数内部一处（max(600, raw)）；
        # is_enabled/get_interval 若各写各的 max(600,…) 就是 M-15 的口径分裂病灶。
        self.assertEqual(len(self._max_600_calls('channel_recheck_task')), 1,
                         'M-15：is_enabled 与 get_interval 各钳各的，口径不一致')
        # get_interval 直接传函数引用，不得再套一层 lambda/max
        src = ast.unparse(fn)
        self.assertIn('get_interval=recheck_seconds', src.replace(' ', ''),
                      'M-15：get_interval 未复用 recheck_seconds')

    def test_zero_means_disabled_via_is_enabled(self):
        # 0 应由 recheck_seconds 归零、被 is_enabled 判为禁用，而非启动期退出
        src = ast.unparse(_top('channel_recheck_task'))
        self.assertIn('recheck_seconds() > 0', src,
                      'M-15：is_enabled 未通过 recheck_seconds()>0 判禁用')


if __name__ == '__main__':
    unittest.main()
