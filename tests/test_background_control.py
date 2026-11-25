# -*- coding: utf-8 -*-
"""批次 5 后台任务控制流回归（M-03 / M-04）。

M-03：重任务在 to_thread 里被取消时，锁必须等线程真跑完再释放，否则
      互斥失效、CPU 叠加（ai_jobs 已用 shield 修好，这里补 start_background）。
M-04：自动扫描防抖标志的复位不能依赖「协程一定被执行」，否则同名任务
      去重时新协程被 close()、finally 永不跑，标志永久卡 True。
"""
import ast
import asyncio
import logging
import unittest
from pathlib import Path

MAIN_SRC = (Path(__file__).resolve().parents[1] / 'app' / 'main.py').read_text(encoding='utf-8-sig')
MAIN_TREE = ast.parse(MAIN_SRC)


def _extract(fn_name):
    for n in MAIN_TREE.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn_name:
            return n
    raise AssertionError(f'main.py 缺少 {fn_name}')


def _start_background_in_env(loop_harness):
    """把真实 start_background 装进隔离 globals，返回可调用对象与共享状态字典。"""
    env = dict(
        asyncio=asyncio, log=logging.getLogger('test'),
        NAMED_TASKS={}, CANCEL_HOOKS={}, BACKGROUND_JOBS={}, DYNAMIC_TASKS=set(),
        HEAVY_TASK_LOCK=asyncio.Lock(), _persist_background_jobs=lambda: None,
        local_stamp=lambda: 'x', safe_notify=loop_harness['safe_notify'],
        wait_for_background_resources=loop_harness['wait_ready'],
    )
    exec(compile(ast.Module(body=[_extract('start_background')], type_ignores=[]), 'main.py', 'exec'), env)
    return env


class HeavyShieldTests(unittest.TestCase):
    def test_shield_wraps_the_heavy_branch(self):
        runner = next(n for n in ast.walk(_extract('start_background'))
                      if isinstance(n, ast.AsyncFunctionDef) and n.name == 'runner')
        src = ast.unparse(runner)
        self.assertIn('asyncio.shield', src, 'M-03：重任务未用 shield，取消会提前放锁')
        self.assertIn('await work', src, 'shield 后未 await work：线程没排空就放锁')

    def test_cancel_during_to_thread_holds_lock_until_drained(self):
        """取消命中跑着 to_thread 的重任务时：锁要等线程真跑完才转手。"""
        events = []
        shared = {
            'safe_notify': lambda *a: asyncio.sleep(0),
            'wait_ready': lambda label=None, cancelled=lambda: False: asyncio.sleep(0),
        }
        env = _start_background_in_env(shared)
        lock = env['HEAVY_TASK_LOCK']

        def blocking():
            import time
            time.sleep(0.25)
            events.append('thread-done')

        async def heavy_body():
            events.append('body-start')
            await asyncio.to_thread(blocking)
            events.append('body-end')

        async def observer():
            # 旁观者一直试着拿锁；只有第一个重任务真正放锁后才能拿到
            while True:
                try:
                    await asyncio.wait_for(lock.acquire(), timeout=0.02)
                except asyncio.TimeoutError:
                    continue
                events.append('second-got-lock')
                lock.release()
                return

        async def drive():
            task = env['start_background'](heavy_body(), label='T', heavy=True)
            await asyncio.sleep(0.02)                 # 进到 to_thread
            self.assertTrue(lock.locked(), '重任务应持有 HEAVY_TASK_LOCK')
            observer_task = asyncio.ensure_future(observer())
            await asyncio.sleep(0)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                events.append('cancelled-bubbled')
            await asyncio.wait_for(observer_task, timeout=2)

        asyncio.run(drive())

        self.assertIn('body-start', events)
        self.assertIn('thread-done', events)
        # shield 生效证据：线程跑完（thread-done）在取消冒泡之前，且旁观者拿到锁更晚
        self.assertLess(events.index('thread-done'), events.index('cancelled-bubbled'),
                        '取消在 to_thread 完成前就冒泡 → shield 未生效')
        self.assertLess(events.index('thread-done'), events.index('second-got-lock'),
                        '锁在线程排空前就转手给了第二个重任务')

    def test_non_heavy_path_unchanged(self):
        shared = {'safe_notify': lambda *a: asyncio.sleep(0),
                  'wait_ready': lambda *a: asyncio.sleep(0)}
        env = _start_background_in_env(shared)
        ran = []

        async def body():
            ran.append(1)

        async def drive():
            await env['start_background'](body(), label='L', heavy=False)
        asyncio.run(drive())
        self.assertEqual(ran, [1])

    def test_heavy_result_still_propagates(self):
        shared = {'safe_notify': lambda *a: asyncio.sleep(0),
                  'wait_ready': lambda *a: asyncio.sleep(0)}
        env = _start_background_in_env(shared)

        async def body():
            return {'state': 'ok', 'detail': 'done'}

        async def drive():
            return await env['start_background'](body(), label='R', heavy=True)
        self.assertEqual(asyncio.run(drive())['detail'], 'done')


class AutoScanFlagTests(unittest.TestCase):
    """M-04：标志复位不绑定「协程被执行」。"""

    def test_flag_set_moved_inside_coroutine(self):
        # ast.unparse 会把双引号规范成单引号，断言前统一去掉引号差异
        norm = lambda s: s.replace("'", '"')
        maybe = norm(ast.unparse(_extract('maybe_auto_scan_junk')))
        self.assertNotIn('_AUTO_SCAN_FLAG["active"] = True', maybe,
                         'maybe_auto_scan_junk 仍在 start_background 之前置 True（M-04 回归）')
        auto = norm(ast.unparse(_extract('_auto_scan_junk')))
        self.assertIn('_AUTO_SCAN_FLAG["active"] = True', auto,
                      '_auto_scan_junk 首行未置位：close 掉协程后无人复位')
        # 且必须在 try 之前（协程体首行），否则 close 仍可能留下 True
        self.assertLess(auto.index('_AUTO_SCAN_FLAG["active"] = True'),
                        auto.index('try:'),
                        '置位应在 try 之前：进入 try 后置位等于依赖 finally 一定跑')

    def test_deduped_close_does_not_leave_flag_stuck(self):
        """真实语义模拟：同名任务在跑时重复触发，新协程被 close()、finally 不跑。
        置位在协程内 → close 的协程根本没置位 → 标志不会卡 True。"""
        flag = {'active': False}
        started = {'n': 0}

        async def auto_scan():
            flag['active'] = True
            try:
                started['n'] += 1
                await asyncio.sleep(0)
            finally:
                flag['active'] = False

        async def drive():
            await auto_scan()
            self.assertFalse(flag['active'])
            # 去重分支：上一任务尚未 done → start_background 直接 close 新协程
            coro = auto_scan()
            coro.close()
            self.assertEqual(started['n'], 1, '被 close 的协程不应进入 body')
            self.assertFalse(flag['active'], 'close 掉协程后标志卡 True（M-04 未修）')
        asyncio.run(drive())


if __name__ == '__main__':
    unittest.main()
