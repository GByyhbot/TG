"""批次 7 · SIGTERM 优雅停机护栏。

两半：`app/shutdown.py` 用真事件循环、真锁、真信号跑行为断言；`app/main.py` 的接线
（装处理器 / 拒收新单 / 收尾顺序 / checkpoint）只能从源码结构上钉——`import app.main`
会 `ensure_dirs()` + `load_config()`，测试机上直接 FileNotFoundError。每条结构断言都
配了「改回旧写法就变红」的变异核对，见 `WiringRegressionTests`。

背景数字（2026-11-26 线上实测）：`docker compose stop` 0.643s、退出码 143，finally 的
清理一行都没跑到；`pids.peak=52`；`stop_grace_period: 30s`。
"""
import ast
import asyncio
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

from app import shutdown as shutdown_mod
from app.shutdown import ShutdownGate

REPO = Path(__file__).parents[1]
MAIN_SOURCE = (REPO / 'app' / 'main.py').read_text(encoding='utf-8-sig')
COMPOSE_SOURCE = (REPO / 'docker-compose.yml').read_text(encoding='utf-8-sig')


def run(coroutine, timeout=15):
    async def scoped():
        return await asyncio.wait_for(coroutine, timeout)

    return asyncio.run(scoped())


def function_node(source, name):
    tree = ast.parse(source)
    found = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                found.append(child)
            visit(child)

    visit(tree)
    if not found:
        raise AssertionError('app/main.py 里找不到函数 %s' % name)
    return found[0]


def source_of(name):
    return ast.get_source_segment(MAIN_SOURCE, function_node(MAIN_SOURCE, name)) or ''


def dotted_name(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return '.'.join(reversed(parts))


def admin_server_attributes(source):
    """main.py 里对 admin_server 发起的属性访问。"""
    return {node.attr for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == 'admin_server'}


def compose_value(key):
    for line in COMPOSE_SOURCE.splitlines():
        text = line.strip()
        if text.startswith(key + ':'):
            return text.split(':', 1)[1].strip().strip('"\'')
    return ''


def duration_seconds(value):
    digits = ''
    for char in value:
        if not char.isdigit():
            break
        digits += char
    unit = value[len(digits):].strip().lower()
    return int(digits or 0) * {'ms': 0.001, 's': 1, '': 1, 'm': 60}.get(unit, 1)


class GateBehaviorTests(unittest.TestCase):
    """状态机本身：真循环、真锁、真信号。"""

    def setUp(self):
        self.gate = ShutdownGate(drain_seconds=1)

    def test_installed_handler_catches_a_real_sigterm(self):
        outcome = {}

        async def scenario():
            loop = asyncio.get_running_loop()
            installed = self.gate.install(loop)
            # Windows 的 os.kill(SIGTERM) 是直接 TerminateProcess，不会走 Python 处理器；
            # raise_signal 在进程内触发，两个平台都真的经过装好的处置。
            signal.raise_signal(signal.SIGTERM)
            await asyncio.sleep(0.05)
            outcome.update(installed=installed, requested=self.gate.requested(),
                           reason=self.gate.reason)

        run(scenario())
        self.assertIn('SIGTERM', outcome['installed'], 'SIGTERM 没被接住，容器停机仍是默认处置')
        self.assertTrue(outcome['requested'], '真 SIGTERM 之后闸门没有置位')
        self.assertEqual('SIGTERM', outcome['reason'])

    def test_begin_is_idempotent_and_isolates_a_failing_cancel(self):
        seen = []

        def cancel_job(name):
            seen.append(name)
            if name == 'broken':
                raise RuntimeError('任务取消失败')

        async def scenario():
            loop = asyncio.get_running_loop()
            disconnected = []
            first = self.gate.begin('SIGTERM', job_names=['a', 'broken', 'b'],
                                    cancel_job=cancel_job,
                                    disconnect=lambda: _record(disconnected), loop=loop)
            await asyncio.sleep(0.05)
            second = self.gate.begin('again', job_names=['late'], cancel_job=cancel_job)
            return first, second, disconnected

        first, second, disconnected = run(scenario())
        self.assertTrue(first)
        self.assertFalse(second, '第二次信号必须无害')
        self.assertEqual(['a', 'broken', 'b'], seen, '一个任务取消抛错不能连累其余任务')
        self.assertEqual(['disconnected'], disconnected, '断开请求要真的排进事件循环')

    def test_reject_only_writes_state_once_shutting_down(self):
        jobs = {'扫描': {'label': '扫描', 'state': 'running', 'detail': '正在执行', 'time': 'T'}}
        persisted = []
        persist = lambda: persisted.append(len(persisted))  # noqa: E731
        self.assertFalse(self.gate.reject(jobs, '扫描', persist=persist,
                                         stamp=lambda: 'T2'),
                         '没停机也拒收，等于把正常接单路径堵死')
        self.assertEqual('running', jobs['扫描']['state'])
        self.assertEqual([], persisted, '未置位时不该落盘')
        self.gate.event.set()
        self.assertTrue(self.gate.reject(jobs, '扫描', detail='容器停机时仍在排队',
                                         persist=persist, stamp=lambda: 'T2'))
        self.assertEqual('cancelled', jobs['扫描']['state'])
        self.assertEqual('容器停机时仍在排队', jobs['扫描']['detail'])
        self.assertEqual('T2', jobs['扫描']['time'])
        self.assertEqual([0], persisted)

    def test_drain_reports_idle_drained_and_timeout(self):
        async def scenario():
            lock = asyncio.Lock()
            idle = await self.gate.drain(lock)

            async def quick():
                async with lock:
                    await asyncio.sleep(0.2)

            holder = asyncio.create_task(quick())
            await asyncio.sleep(0.05)
            drained = await self.gate.drain(lock)
            finished = holder.done()

            async def stuck():
                async with lock:
                    await asyncio.sleep(5)

            blocker = asyncio.create_task(stuck())
            await asyncio.sleep(0.05)
            timed_out = await self.gate.drain(lock)
            blocker.cancel()
            await asyncio.gather(blocker, return_exceptions=True)
            return idle, drained, finished, timed_out

        idle, drained, finished, timed_out = run(scenario())
        self.assertEqual('idle', idle)
        self.assertEqual('drained', drained)
        self.assertTrue(finished, 'drain 必须真的等持有者跑完，而不是等一个通知标志')
        self.assertEqual('timeout', timed_out, '持有者超时后必须放行，不能被拖到 SIGKILL')

    def test_until_stopped_wakes_on_gate_and_keeps_primary_errors(self):
        async def forever():
            await asyncio.sleep(60)

        async def wake_later():
            await asyncio.sleep(0.1)
            self.gate.event.set()

        async def scenario():
            loop = asyncio.get_running_loop()
            started = loop.time()
            helper = asyncio.create_task(wake_later())
            await self.gate.until_stopped(forever())
            await helper
            return loop.time() - started

        self.assertLess(run(scenario()), 2, '主连接不配合时停机必须靠闸门自己醒')

        async def boom():
            raise ValueError('主连接异常')

        with self.assertRaises(ValueError):
            run(ShutdownGate().until_stopped(boom()))

    def test_drain_budget_stays_inside_the_container_grace_period(self):
        grace = duration_seconds(compose_value('stop_grace_period'))
        self.assertGreater(grace, 0, 'docker-compose.yml 里没有 stop_grace_period')
        self.assertLess(shutdown_mod.DRAIN_SECONDS * 2, grace,
                        '收尾预算不到宽限期的一半，等于给 Docker 留了个 SIGKILL 的口子')


class MainWiringTests(unittest.TestCase):
    """main.py 的接线：断的是「有没有真的用上闸门」。"""

    def test_handlers_are_installed_before_the_keep_running_wait(self):
        body = source_of('main')
        self.assertIn('install_shutdown_handlers(main_loop)', body)
        self.assertLess(body.index('install_shutdown_handlers(main_loop)'),
                        body.index('SHUTDOWN_GATE.until_stopped'),
                        '处理器要在进入「保持运行」之前装好，启动阶段也得能干净退出')

    def test_keep_running_waits_on_the_gate_not_only_the_connection(self):
        self.assertIn('SHUTDOWN_GATE.until_stopped(CLIENT.run_until_disconnected())',
                      source_of('main'))

    def test_new_background_work_is_refused_once_shutting_down(self):
        body = source_of('start_background')
        self.assertIn('SHUTDOWN_GATE.requested()', body)
        self.assertIn('cancelled=SHUTDOWN_GATE.requested', body,
                      '排队等锁的重任务也要看停机标志')
        guards = [node for node in ast.walk(function_node(MAIN_SOURCE, 'start_background'))
                  if isinstance(node, ast.If) and any(
                      dotted_name(call.func) == 'SHUTDOWN_GATE.reject'
                      for call in ast.walk(node.test) if isinstance(call, ast.Call))]
        self.assertTrue(guards, 'start_background 里没有以 SHUTDOWN_GATE.reject 为条件的分支')
        for node in guards:
            self.assertNotIsInstance(node.test, ast.BoolOp,
                                     '拒收条件被 and/or 稀释了：恒假就等于停机期间照样接单')
        self.assertTrue(
            any(isinstance(stmt, ast.Return) and getattr(stmt, 'value', None) is not None
                and stmt.value.value is None
                for node in guards for stmt in ast.walk(node)),
            '拒收分支必须直接返回，而不是继续往下建任务')

    def test_shutdown_order_is_stop_then_drain_then_cancel_then_close(self):
        body = source_of('main')
        tail = body[body.rindex('finally:'):]
        marks = ['SHUTDOWN_GATE.begin', 'SHUTDOWN_GATE.drain(HEAVY_TASK_LOCK)',
                 'RESIDENT_TASKS.values()', 'await CLIENT.disconnect()',
                 'DB.checkpoint', 'DB.close()']
        positions = []
        for mark in marks:
            self.assertIn(mark, tail, '收尾步骤缺失：%s' % mark)
            positions.append(tail.index(mark))
        self.assertEqual(sorted(positions), positions,
                         '收尾顺序被打乱：应先停接单、等在途任务，再取消常驻、checkpoint、关库')

    def test_cleanup_never_touches_an_attribute_admin_server_lacks(self):
        """2026-12-04 停机实测：admin_server.stop 抛 AttributeError，后面的收尾整段没跑到。"""
        from app.admin import AdminServer
        with tempfile.TemporaryDirectory() as temp_dir:
            server = AdminServer({}, 'config.yaml', temp_dir, None, None)
        available = set(dir(server)) | set(dir(AdminServer))
        missing = admin_server_attributes(MAIN_SOURCE) - available
        self.assertEqual(set(), missing, '访问了 AdminServer 上不存在的属性：%s' % sorted(missing))

    def test_checkpoint_failure_cannot_skip_closing_the_database(self):
        def references(node, dotted):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Attribute) and dotted_name(inner) == dotted:
                    return True
                if isinstance(inner, ast.Call) and dotted_name(inner.func) == dotted:
                    return True
            return False

        main_fn = function_node(MAIN_SOURCE, 'main')
        guarded = [node for node in ast.walk(main_fn) if isinstance(node, ast.Try)
                   and any(references(statement, 'DB.checkpoint') for statement in node.body)]
        self.assertTrue(guarded, 'DB.checkpoint 没有被任何 try 包住')
        self.assertFalse(
            any(references(statement, 'DB.close') for node in guarded
                for statement in node.body),
            'DB.close() 和 DB.checkpoint() 在同一个 try 体里：checkpoint 抛错就跳过关库')
        tail = source_of('main')
        tail = tail[tail.rindex('finally:'):]
        self.assertLess(tail.index('DB.checkpoint'), tail.index('DB.close()'),
                        '关库必须在 checkpoint 之后，否则 WAL 归并未落盘')


class RealProcessSignalTests(unittest.TestCase):
    """子进程真收 SIGTERM：信号 → 闸门 → 在途任务跑完 → 退出码 0 这条链要在独立进程里成立。

    `init: true` 之后 docker-init 转发给我们的就是这种情形，上一轮实测的
    0.643s / 143 正是这条链断裂的结果。
    """

    SCRIPT = '''
import asyncio, os, signal, sys
sys.path.insert(0, sys.argv[1])
from app.shutdown import ShutdownGate

async def main():
    gate = ShutdownGate(drain_seconds=5)
    loop = asyncio.get_running_loop()
    installed = gate.install(loop)
    order = []
    lock = asyncio.Lock()

    async def heavy():
        async with lock:
            await asyncio.sleep(3)
            order.append("heavy-finished")

    async def hold():
        order.append("primary-entered")
        await asyncio.sleep(60)

    async def stopper():
        await asyncio.sleep(0.3)
        if os.name == "nt":
            signal.raise_signal(signal.SIGTERM)
        else:
            os.kill(os.getpid(), signal.SIGTERM)

    async def until():
        await gate.until_stopped(hold())
        order.append("primary-released")

    worker = asyncio.create_task(heavy())
    await asyncio.sleep(0.1)
    await asyncio.gather(stopper(), until())
    await asyncio.wait_for(worker, 10)
    order.append("drain:" + await gate.drain(lock))
    print("|".join(order) + "|installed=" + ",".join(installed))

asyncio.run(main())
'''

    def test_sigterm_in_a_child_process_reaches_the_gate_and_exits_cleanly(self):
        handle = tempfile.NamedTemporaryFile('w', suffix='.py', delete=False, encoding='utf-8')
        try:
            handle.write(self.SCRIPT)
            handle.close()
            process = subprocess.Popen([sys.executable, handle.name, str(REPO)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding='utf-8', errors='replace')
            try:
                stdout, stderr = process.communicate(timeout=40)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate(timeout=10)
                self.fail('子进程没有被 SIGTERM 收尾：stdout=%r stderr=%r' % (stdout, stderr))
        finally:
            os.unlink(handle.name)
        self.assertEqual(0, process.returncode,
                         '子进程退出码非 0（默认处置或被强杀）：stdout=%r stderr=%r'
                         % (stdout, stderr))
        self.assertIn('heavy-finished', stdout, '在途重任务被截断了')
        self.assertIn('primary-released', stdout, '停机没有唤醒「保持运行」那条 await')
        self.assertIn('drain:idle', stdout)
        self.assertIn('installed=SIGTERM', stdout)


class WiringRegressionTests(unittest.TestCase):
    """变异核对：把接线改回旧写法，护栏必须变红。"""

    MUTANTS = {
        'no_handler_installed': ('install_shutdown_handlers(main_loop)', 'pass  # 变异：不装处理器', True),
        'only_connection_waited': ('await SHUTDOWN_GATE.until_stopped(CLIENT.run_until_disconnected())',
                                   'await CLIENT.run_until_disconnected()', False),
        'accepts_work_during_shutdown': ('if SHUTDOWN_GATE.reject(BACKGROUND_JOBS, label, persist=_persist_background_jobs,',
                                         'if False and SHUTDOWN_GATE.reject(BACKGROUND_JOBS, label, persist=_persist_background_jobs,', False),
        'no_drain': ('await SHUTDOWN_GATE.drain(HEAVY_TASK_LOCK)', 'pass  # 变异：不等在途任务', False),
        # 靶子不带缩进：原行的 8 个空格留给插入的第一行，第二行自带缩进，改完仍是合法 Python。
        'admin_stop_call': ('SHUTDOWN_GATE.begin("进程退出清理")',
                            'await asyncio.to_thread(admin_server.stop)\n        SHUTDOWN_GATE.begin("进程退出清理")', False),
        # 靶子带上缩进：不带缩进的同一行在 3114（维护窗口）也出现过一次，
        # 用 count=1 替换会改错位置，护栏就变成对着未变异的代码放行。
        'close_inside_checkpoint_try': ('            await asyncio.to_thread(DB.checkpoint, "TRUNCATE")',
                                        '            DB.close()  # 变异：关库挪进 checkpoint 的 try 体内\n'
                                        '            await asyncio.to_thread(DB.checkpoint, "TRUNCATE")', False),
    }

    def _run_guardrails(self, case):
        global MAIN_SOURCE
        old, new, replace_all = self.MUTANTS[case]
        self.assertIn(old, MAIN_SOURCE, '变异靶子没找到，说明护栏断的已经不是现在这段代码')
        if not replace_all:
            self.assertEqual(
                1, MAIN_SOURCE.count(old),
                '变异靶子出现 %d 次，count=1 只会改到第一处，可能改的不是被测调用点：%s'
                % (MAIN_SOURCE.count(old), case))
        mutated = (MAIN_SOURCE.replace(old, new) if replace_all
                   else MAIN_SOURCE.replace(old, new, 1))
        self.assertNotEqual(MAIN_SOURCE, mutated)
        original = MAIN_SOURCE
        MAIN_SOURCE = mutated
        try:
            suite = unittest.TestLoader().loadTestsFromTestCase(MainWiringTests)
            return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        finally:
            MAIN_SOURCE = original

    def test_every_mutation_turns_the_guardrail_red(self):
        caught = []
        for case in sorted(self.MUTANTS):
            with self.subTest(mutant=case):
                result = self._run_guardrails(case)
                self.assertFalse(result.wasSuccessful(), '变异体没被判红：%s' % case)
                caught.append(case)
        print('\n[变异核对] %d/%d CAUGHT：%s'
              % (len(caught), len(self.MUTANTS), '、'.join(caught)))

    def test_grace_period_mutation_turns_the_budget_guardrail_red(self):
        original = shutdown_mod.DRAIN_SECONDS
        shutdown_mod.DRAIN_SECONDS = 60  # 比线上 stop_grace_period 30s 还大一倍
        try:
            target = unittest.TestSuite([GateBehaviorTests(
                'test_drain_budget_stays_inside_the_container_grace_period')])
            result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(target)
        finally:
            shutdown_mod.DRAIN_SECONDS = original
        self.assertFalse(result.wasSuccessful(), '收尾预算超过宽限期没被判红')
        print('\n[变异核对] 预算 60s > stop_grace_period 判红 OK')


async def _record(sink):
    sink.append('disconnected')


if __name__ == '__main__':
    unittest.main()
