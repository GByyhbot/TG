# -*- coding: utf-8 -*-
"""M-18：懒缩略图专用通道。

护栏两件事：
1. 通道真的有上限——超出容量直接判忙（调用方据此回 503），不再无限排队，
   也不再借事件循环的默认执行器（那批线程要和下载、AI、维护任务抢）。
2. 槽位一定还得回来——包括超时、提交失败、重复 release 这些路径，
   漏放一次就永久少一格，跑几天后画廊整条通道变成「永远忙」。
"""
import ast
import asyncio
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import thumbs

ROOT = Path(__file__).resolve().parents[1]

try:
    from PIL import Image
except ImportError:
    Image = None


class _SlowDecode:
    """ensure_thumbnail 桩：占住线程直到测试放行，并记录执行所在线程名。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._started = threading.Semaphore(0)
        self._go = threading.Event()
        self.thread_names = []

    def __call__(self, src, dst, max_edge=0, quality=0):
        with self._lock:
            self.thread_names.append(threading.current_thread().name)
        self._started.release()
        self._go.wait(10)
        return str(dst)

    def wait_started(self, count):
        for _ in range(count):
            if not self._started.acquire(timeout=10):
                raise AssertionError('桩任务未在期限内开始执行')

    def release_all(self):
        self._go.set()


class LaneTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = (
            thumbs._lazy_pool, thumbs._lazy_workers, thumbs._lazy_queue,
            thumbs._lazy_slots, thumbs._lazy_in_flight,
        )
        self.gate = _SlowDecode()
        self._real = thumbs.ensure_thumbnail
        thumbs.ensure_thumbnail = self.gate

    def tearDown(self):
        self.gate.release_all()
        thumbs.ensure_thumbnail = self._real
        pool, _workers, _queue, _slots, _flight = self.snapshot
        with thumbs._lazy_pool_guard:
            leftover = thumbs._lazy_pool
            thumbs._lazy_pool, thumbs._lazy_workers = pool, _workers
            thumbs._lazy_queue, thumbs._lazy_slots = _queue, _slots
            thumbs._lazy_in_flight = _flight
        if leftover is not None and leftover is not pool:
            leftover.shutdown(wait=True)

    def _accept(self, n):
        """连发 n 张请求，返回成功的 (future, lane) 列表。"""
        lanes = []
        for i in range(n):
            got = thumbs.request_lazy_thumbnail(f'src{i}.jpg', f'dst{i}.webp')
            self.assertIsNotNone(got, f'第 {i + 1} 张本应被通道接受')
            lanes.append(got)
        return lanes

    def _drain(self, lanes):
        """放行桩解码并等全部任务落定，然后交还槽位。"""
        self.gate.release_all()
        for future, lane in lanes:
            future.result(timeout=10)
            lane.release()

    def test_lane_is_bounded_and_rejects_when_full(self):
        thumbs.configure_lazy_lane(max_workers=1, queue=0)
        lanes = self._accept(1)
        self.assertIsNone(
            thumbs.request_lazy_thumbnail('extra.jpg', 'extra.webp'),
            '容量 1 已满仍接受第二张：排队不再受控',
        )
        self._drain(lanes)
        # 交还槽位后必须立刻能再接单（漏放＝永久少一格）
        after = thumbs.request_lazy_thumbnail('again.jpg', 'again.webp')
        self.assertIsNotNone(after)
        self._drain([after])

    def test_requests_do_not_reset_the_configured_size(self):
        """曾因 request_lazy_thumbnail 内部无参重建通道，把 main.py 推入的规模
        悄悄改回默认值：配置里写 1 也白写，实际又变回 2+8。"""
        thumbs.configure_lazy_lane(max_workers=1, queue=0)
        self._drain(self._accept(1))
        self.assertEqual(thumbs.lazy_lane_stats(), {'workers': 1, 'queue': 0, 'in_flight': 0})

    def test_capacity_is_workers_plus_queue(self):
        workers, queue = 2, 3
        thumbs.configure_lazy_lane(max_workers=workers, queue=queue)
        lanes = self._accept(workers + queue)
        self.assertIsNone(thumbs.request_lazy_thumbnail('over.jpg', 'over.webp'))
        self.gate.wait_started(workers)
        # 只有 workers 个线程真在跑，其余接受到的请求排在池自己的队列里
        self.assertEqual(len(self.gate.thread_names), workers)
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], workers + queue)
        self._drain(lanes)
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 0)

    def test_work_runs_on_the_dedicated_pool_not_a_default_executor(self):
        thumbs.configure_lazy_lane(max_workers=2, queue=2)
        lanes = self._accept(2)
        self.gate.wait_started(2)
        self.assertTrue(all(name.startswith('lazy-thumb') for name in self.gate.thread_names),
                        f'线程名异常：{self.gate.thread_names}')
        self._drain(lanes)

    def test_stats_report_the_configured_shape(self):
        thumbs.configure_lazy_lane(max_workers=3, queue=5)
        stats = thumbs.lazy_lane_stats()
        self.assertEqual((stats['workers'], stats['queue'], stats['in_flight']), (3, 5, 0))
        lanes = self._accept(4)
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 4)
        self._drain(lanes)
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 0)

    def test_double_release_does_not_over_return_slots(self):
        thumbs.configure_lazy_lane(max_workers=1, queue=1)
        lanes = self._accept(2)
        self.gate.release_all()
        for future, lane in lanes:
            future.result(timeout=10)
            lane.release()
            lane.release()  # 幂等：第二次不得再还一格
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 0)
        accepted = 0
        for i in range(2):
            if thumbs.request_lazy_thumbnail(f'b{i}.jpg', f'b{i}.webp') is not None:
                accepted += 1
            else:
                break
        self.assertIsNone(thumbs.request_lazy_thumbnail('b2.jpg', 'b2.webp'),
                         '重复 release 把容量放大了（信号量被多还）')
        self.assertEqual(accepted, 2)

    def test_resizing_rebuilds_the_pool_and_old_pool_stops_taking_work(self):
        first = thumbs.configure_lazy_lane(max_workers=1, queue=0)
        lanes = self._accept(1)
        second = thumbs.configure_lazy_lane(max_workers=4, queue=0)
        self.assertIsNot(second, first)
        self.assertEqual(thumbs.lazy_lane_stats()['workers'], 4)
        self._drain(lanes)
        with self.assertRaises(RuntimeError):
            first.submit(print)  # 旧池只排空，不再接新任务

    def test_identical_reconfigure_keeps_the_same_pool(self):
        first = thumbs.configure_lazy_lane(max_workers=2, queue=8)
        self.assertIs(thumbs.configure_lazy_lane(max_workers=2, queue=8), first)

    def test_submit_failure_returns_the_slot(self):
        class _Dead:
            """只坏在 submit 上的池：槽位必须在同一趟还回去。"""

            def submit(self, *args, **kwargs):
                raise RuntimeError('pool is shutting down')

            def shutdown(self, wait=True, **kwargs):
                pass

        thumbs.configure_lazy_lane(max_workers=1, queue=1)
        with thumbs._lazy_pool_guard:
            thumbs._lazy_pool = _Dead()
        self.assertIsNone(thumbs.request_lazy_thumbnail('x.jpg', 'x.webp'))
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 0, '提交失败未交还在途计数')
        with thumbs._lazy_pool_guard:
            capacity = thumbs._lazy_slots._value
        self.assertEqual(capacity, 2, '提交失败未交还槽位')

    def test_zero_workers_falls_back_to_the_default(self):
        thumbs.configure_lazy_lane(max_workers=0, queue=0)
        self.assertGreaterEqual(thumbs.lazy_lane_stats()['workers'], 1)

    def test_env_default_is_the_lane_size_default(self):
        """workers 未显式配置时，通道规模沿用 THUMB_WORKERS 环境变量。"""
        code = (
            "import os, sys; sys.path.insert(0, os.getcwd());"
            "from app import thumbs; print(thumbs.LAZY_THUMB_WORKERS);"
            "thumbs.configure_lazy_lane(); print(thumbs.lazy_lane_stats()['workers'])"
        )
        env = dict(os.environ, THUMB_WORKERS='5')
        done = subprocess.run([sys.executable, '-c', code], cwd=str(ROOT), env=env,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.split(), ['5', '5'])


class RealGenerationTests(unittest.TestCase):
    """不掺桩的真实一趟：懒通道确实产出 webp 文件。"""

    def setUp(self):
        self.snapshot = (
            thumbs._lazy_pool, thumbs._lazy_workers, thumbs._lazy_queue,
            thumbs._lazy_slots, thumbs._lazy_in_flight,
        )
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self):
        with thumbs._lazy_pool_guard:
            pool = thumbs._lazy_pool
            (thumbs._lazy_pool, thumbs._lazy_workers, thumbs._lazy_queue,
             thumbs._lazy_slots, thumbs._lazy_in_flight) = self.snapshot
        if pool is not None:
            pool.shutdown(wait=True)
        self.temp.cleanup()

    @unittest.skipIf(Image is None, 'Pillow is installed in the container only')
    def test_lane_produces_the_thumbnail(self):
        root = Path(self.temp.name)
        src = root / 'a.jpg'
        Image.new('RGB', (900, 600), (30, 90, 200)).save(src)
        dst = root / 'a.jpg.webp'
        thumbs.configure_lazy_lane(max_workers=2, queue=2)
        got = thumbs.request_lazy_thumbnail(str(src), str(dst))
        self.assertIsNotNone(got)
        future, lane = got

        async def _await_in_lane():
            # wrap_future 必须在运行中的循环里调用，和 webapi 路由的真实用法一致
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout=10)

        try:
            self.assertEqual(asyncio.run(_await_in_lane()), str(dst))
        finally:
            lane.release()
        self.assertTrue(dst.is_file() and dst.stat().st_size > 0)
        self.assertEqual(thumbs.lazy_lane_stats()['in_flight'], 0)


def _calls_with_attr(node, attr):
    """AST 里所有 `.<attr>(...)` 调用（不含定义处的属性名）。"""
    return [c for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            and c.func.attr == attr]


def _invokes(node, name):
    """AST 里所有对 `name(...)` 的调用，无论写作裸名还是 obj.name(...)。"""
    return [c for c in ast.walk(node) if isinstance(c, ast.Call)
            and (getattr(c.func, 'id', None) == name or getattr(c.func, 'attr', None) == name)]


class RouteWiringTests(unittest.TestCase):
    """接线护栏：/thumbs 真的走有界通道，超时与释放在位。"""

    @classmethod
    def setUpClass(cls):
        cls.webapi = ast.parse((ROOT / 'app' / 'webapi.py').read_text(encoding='utf-8-sig'))
        cls.route = next(n for n in cls.webapi.body
                         if isinstance(n, ast.AsyncFunctionDef) and n.name == 'gallery_thumbnail')

    def _banned_to_thread_decodes(self, tree):
        hits = []
        for call in _calls_with_attr(tree, 'to_thread'):
            if call.args and getattr(call.args[0], 'id', None) == 'ensure_thumbnail':
                hits.append(call.lineno)
        return hits

    def test_route_uses_the_lane(self):
        self.assertTrue(_invokes(self.route, 'request_lazy_thumbnail'),
                        '/thumbs 未走懒生成通道')
        self.assertTrue(_calls_with_attr(self.route, 'wait_for'),
                        '无超时上限：解码卡住会把连接一直挂着')
        timeouts = [c for c in _calls_with_attr(self.route, 'wait_for')
                    if any(getattr(k, 'arg', '') == 'timeout' and
                           getattr(k.value, 'id', '') == 'LAZY_THUMB_TIMEOUT' for k in c.keywords)]
        self.assertEqual(len(timeouts), 1)
        finallys = [stmt for f in ast.walk(self.route) if isinstance(f, ast.Try)
                    for stmt in f.finalbody
                    if _calls_with_attr(stmt, 'release')]
        self.assertTrue(finallys, 'release 不在 finally：异常路径漏放槽位')

    def test_no_lazy_decode_left_on_the_default_executor(self):
        self.assertEqual(self._banned_to_thread_decodes(self.webapi), [],
                         'webapi 仍有 to_thread(ensure_thumbnail) 旁路')
        # 非空控制：同样扫描在桩源码上必须命中，否则上面的断言是假的
        control = ast.parse(
            "async def r():\n    await asyncio.to_thread(ensure_thumbnail, a, b)\n")
        self.assertEqual(self._banned_to_thread_decodes(control), [2])


class MainWiringTests(unittest.TestCase):
    """规模旋钮一处来源：批量预热与懒通道读同一个 thumb_workers()，
    且通道在 webapi 起线程前就建好。main.py 里 configure_lazy_lane/thumb_workers/
    start_webapi 都是裸名调用，故用 _invokes 匹配。"""

    @classmethod
    def setUpClass(cls):
        tree = ast.parse((ROOT / 'app' / 'main.py').read_text(encoding='utf-8-sig'))
        cls.funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def test_lane_sized_on_startup_and_hot_reload(self):
        for name in ('apply_runtime_config', 'main'):
            fn = self.funcs[name]
            sized = _invokes(fn, 'configure_lazy_lane')
            self.assertEqual(len(sized), 1, f'{name} 未按配置建通道')
            self.assertTrue(_invokes(sized[0], 'thumb_workers'),
                            f'{name} 的通道规模没走 thumb_workers()')

    def test_lane_exists_before_the_webapi_thread_starts(self):
        fn = self.funcs['main']
        lane = _invokes(fn, 'configure_lazy_lane')[0].lineno
        starts = [c.lineno for c in _invokes(fn, 'start_webapi')]
        self.assertTrue(starts, 'main() 未调用 start_webapi')
        self.assertLess(lane, min(starts))

    def test_batch_warmup_shares_the_knob(self):
        self.assertTrue(_invokes(self.funcs['generate_thumbnails'], 'thumb_workers'))


if __name__ == '__main__':
    unittest.main()
