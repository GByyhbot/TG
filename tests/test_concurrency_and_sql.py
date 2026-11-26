# -*- coding: utf-8 -*-
"""批次 5 L 组C：并发与 SQL 口径（L-03 / L-11 / L-12 / L-15 / L-16 / L-17 / L-23 / L-24 / L-25 / L-28）。

这一组的共同点是「跑起来看不出问题，量大了才炸」：
L-03 热更新并发数时换信号量 → 新旧两批并发叠加；改一次配置就全量补采一次历史。
L-11 全库分页在 main 与 ai_validation 各写一份。
L-12 常驻任务手工罗列在取消清单里，漏一个就泄漏到进程被杀。
L-15 切块通知并发发往同一 chat 撞 Bot API 限速 → 回退通道双倍重发。
L-16 频道守护每频道一次「读 JSON→改→原子写」，全跑在主循环上。
L-17 尺寸未知的图片跳过全部 `min_*` 条件，被错打「高清精选」。
L-23 webapi 每请求新建只读连接 + 4 条 PRAGMA。
L-24 temp_store / wal_autocheckpoint 只写在首次建库那条连接上。
L-25 候选生成把全库整行读进内存，且每次渲染重算 16 点校准曲线。
L-28 队列 SQL 用 INDEXED BY 与索引名硬绑定。
"""
import ast
import asyncio
import os
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from app import ai_jobs
from app import ai_validation
from app import channel_guard
from app import notify
from app import tag_rules
from app import webapi
from app.db import Database, configure_conn
from app.limiter import SlotLimiter

ROOT = Path(__file__).resolve().parents[1]
MAIN_SRC = (ROOT / 'app' / 'main.py').read_text(encoding='utf-8-sig')
DB_SRC = (ROOT / 'app' / 'db.py').read_text(encoding='utf-8-sig')
AI_JOBS_SRC = (ROOT / 'app' / 'ai_jobs.py').read_text(encoding='utf-8-sig')
AI_VALIDATION_SRC = (ROOT / 'app' / 'ai_validation.py').read_text(encoding='utf-8-sig')


def _tree(source):
    return ast.parse(source)


def _node(tree, name, kinds):
    for node in tree.body:
        if isinstance(node, kinds) and node.name == name:
            return node
    raise AssertionError(f'{name} not found at module level')


def _method(tree, cls, name):
    target = _node(tree, cls, (ast.ClassDef,))
    for node in target.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f'{cls}.{name} not found')


def _exec(nodes, extra_env=None):
    env = {'asyncio': asyncio, 'os': os, 'threading': threading}
    env.update(extra_env or {})
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'extracted.py', 'exec'), env)
    return env


# ---------------------------------------------------------------
# L-17：未知尺寸不得满足 min_* 条件
# ---------------------------------------------------------------

class UnknownSizeRuleTests(unittest.TestCase):
    RULES = tag_rules.load_rules({'tag_rules': [{
        'name': '高清精选', 'min_width': 3000, 'min_height': 2000,
        'min_size_mb': 3, 'tags': '精选,高清',
    }]})

    def test_unknown_size_no_longer_matches_min_rules(self):
        # 反向对照：旧写法 `r["min_width"] and width and width < r["min_width"]`
        # 在 width=0 时整条条件失效，未知尺寸直接命中「高清精选」。
        self.assertEqual(tag_rules.match_tags(self.RULES, width=0, height=0, size_bytes=0), [])
        self.assertEqual(tag_rules.match_tags(self.RULES, width=4000, height=0, size_bytes=0), [])
        self.assertEqual(tag_rules.match_tags(self.RULES, width=4000, height=3000, size_bytes=0), [])

    def test_real_dimensions_still_match(self):
        self.assertEqual(
            tag_rules.match_tags(self.RULES, width=4000, height=3000, size_bytes=5 * 1024 * 1024),
            ['精选', '高清'])

    def test_max_conditions_tolerate_unknown(self):
        # 未知值证明不了越界，max_* 必须继续放行，否则缩略图类规则全部失效。
        rules = tag_rules.load_rules({'tag_rules': [
            {'name': '小图', 'max_width': 500, 'max_size_mb': 1, 'tags': '小图'}]})
        self.assertEqual(tag_rules.match_tags(rules, width=0, height=0, size_bytes=0), ['小图'])
        self.assertEqual(tag_rules.match_tags(rules, width=800, height=600, size_bytes=0), [])

    def test_rules_without_size_conditions_unaffected(self):
        rules = tag_rules.load_rules({'tag_rules': [
            {'name': '按频道', 'channel': '@c1', 'tags': '来源'}]})
        self.assertEqual(tag_rules.match_tags(rules, channel_key='@c1'), ['来源'])
        self.assertEqual(tag_rules.match_tags(rules, channel_key='@c2'), [])

    def test_no_bare_and_width_guard_left(self):
        # 棘轮：`r["min_*"] and width and ...` 这种「未知即通过」的写法不得回归。
        fn = _node(_tree((ROOT / 'app' / 'tag_rules.py').read_text(encoding='utf-8-sig')),
                   'match_tags', (ast.FunctionDef,))
        offenders = []
        for node in ast.walk(fn):
            if not isinstance(node, ast.BoolOp):
                continue
            texts = [ast.unparse(v) for v in node.values]
            if any('min_' in t for t in texts) and any(
                    t in ('width', 'height', 'size_bytes') for t in texts):
                offenders.append(node.lineno)
        self.assertEqual(offenders, [],
                         f'L-17：第 {offenders} 行仍把未知尺寸当作满足 min_*')


# ---------------------------------------------------------------
# L-15：切块顺序发送，失败只补发剩余
# ---------------------------------------------------------------

class _BotStub:
    def __init__(self, accept):
        self.accept = list(accept)
        self.calls = []
        self.live = 0
        self.max_live = 0

    async def send(self, text):
        self.calls.append(text)
        self.live += 1
        self.max_live = max(self.max_live, self.live)
        await asyncio.sleep(0)
        self.live -= 1
        return self.accept.pop(0) if self.accept else True


class NotifyChunkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.notifier = notify.TelegramNotify(mock.Mock(), {'notify': {
            'enabled': True, 'target': '@me'}})
        self.notifier.client.send_message = mock.AsyncMock()
        self.patch = mock.patch.object(notify, 'BOT_CHUNK_INTERVAL', 0)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def chunks(self):
        return notify.TelegramNotify._split_chunks('a\n' * 1, limit=4000)

    async def test_chunks_are_sent_one_at_a_time(self):
        bot = _BotStub([True] * 4)
        self.notifier._bot = bot
        ok = await self.notifier.send('\n'.join(['x' * 3000, 'y' * 3000, 'z' * 3000]))
        self.assertTrue(ok)
        self.assertGreater(len(bot.calls), 1, '本条应被切成多块，否则测不出并发')
        self.assertEqual(bot.max_live, 1, 'L-15：同一 chat 的切块不得并发发送')
        self.notifier.client.send_message.assert_not_called()

    async def test_partial_failure_resends_only_remaining(self):
        bot = _BotStub([True, True, False, False])
        self.notifier._bot = bot
        text = '\n'.join([('x' * 3000), ('y' * 3000), ('z' * 3000)])
        ok = await self.notifier.send(text)
        self.assertTrue(ok)
        fallback = [c.args[1] for c in self.notifier.client.send_message.call_args_list]
        self.assertEqual(len(fallback), 1, f'L-15：已送达的前缀不能重发，实际回退 {fallback}')
        self.assertEqual(self.notifier.client.send_message.call_count, 1)

    async def test_total_bot_failure_falls_back_for_all(self):
        bot = _BotStub([False] * 6)
        self.notifier._bot = bot
        text = '\n'.join([('x' * 3000), ('y' * 3000)])
        self.assertTrue(await self.notifier.send(text))
        self.assertEqual(self.notifier.client.send_message.call_count, 2)

    async def test_chunks_are_paced(self):
        # 光看顺序不够：块与块之间还得真的留出 Bot API 的 1 条/秒间隔，
        # 否则限速报错会让整条通知改走 userbot 回退（就是 L-15 的现场）。
        self.patch.stop()
        self.notifier._bot = _BotStub([])
        text = '\n'.join(['x' * 3000, 'y' * 3000, 'z' * 3000])
        with mock.patch.object(notify, 'BOT_CHUNK_INTERVAL', 0.05):
            started = time.monotonic()
            self.assertTrue(await self.notifier.send(text))
            elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.08,
                                f'L-15：3 块之间没有按限速间隔发送（{elapsed:.3f}s）')

    async def test_no_gather_left_in_send(self):
        fn = _method(_tree((ROOT / 'app' / 'notify.py').read_text(encoding='utf-8-sig')),
                     'TelegramNotify', 'send')
        calls = [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertFalse([c for c in calls if 'gather' in c],
                         f'L-15：send 仍在并发派发切块：{[c for c in calls if "gather" in c]}')


# ---------------------------------------------------------------
# L-16：一轮解析合并成一次读 + 一次写
# ---------------------------------------------------------------

class GuardLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data_dir = Path(self.temp.name)

    def test_round_writes_once(self):
        writes = []
        real_save = channel_guard.save_failures

        def spy(data_dir, counters):
            writes.append(dict(counters))
            real_save(data_dir, counters)

        with mock.patch.object(channel_guard, 'save_failures', spy):
            ledger = channel_guard.FailureLedger(self.data_dir)
            for i in range(5):
                ledger.record_failure(f'@c{i}', 'boom')
            ledger.record_success('@c0')
            ledger.record_success('@c1')
            self.assertTrue(ledger.flush())
        self.assertEqual(len(writes), 1, f'L-16：整轮应只落盘一次，实际 {len(writes)} 次')
        persisted = channel_guard.load_failures(self.data_dir)
        self.assertEqual(sorted(persisted), ['@c2', '@c3', '@c4'])
        self.assertEqual(persisted['@c2']['count'], 1)

    def test_flush_without_changes_is_free(self):
        with mock.patch.object(channel_guard, 'save_failures') as save:
            ledger = channel_guard.FailureLedger(self.data_dir)
            self.assertFalse(ledger.flush())
            ledger.record_success('@never-seen')
            self.assertFalse(ledger.flush(), '不存在的键不该把盘打脏')
            save.assert_not_called()

    def test_counts_survive_the_flush(self):
        ledger = channel_guard.FailureLedger(self.data_dir)
        self.assertEqual(ledger.record_failure('@a', 'e1'), 1)
        self.assertEqual(ledger.record_failure('@a', 'e2'), 2)
        ledger.flush()
        again = channel_guard.FailureLedger(self.data_dir)
        self.assertEqual(again.record_failure('@a', 'e3'), 3)

    def test_resolve_channels_uses_the_ledger(self):
        fn = _node(_tree(MAIN_SRC), 'resolve_channels', (ast.AsyncFunctionDef,))
        calls = [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Call)]
        per_channel = [c for c in calls if 'channel_guard.record_' in c]
        self.assertEqual(per_channel, [],
                         f'L-16：解析循环仍在逐频道读写：{per_channel}')
        self.assertTrue(any('FailureLedger' in c for c in calls), 'L-16：没走批量账本')
        self.assertTrue(any('to_thread' in c for c in calls),
                        'L-16：落盘没放工作线程，NAS 抖动会拖住主循环')


# ---------------------------------------------------------------
# L-03：可调并发闸 + 补采只在频道变化时触发
# ---------------------------------------------------------------

class SlotLimiterTests(unittest.IsolatedAsyncioTestCase):
    # T-04：闸类已迁到 app/limiter.py，这里走真实 import，不再 AST 抽出来 exec。
    limiter_cls = SlotLimiter

    def test_main_imports_the_gate_instead_of_redefining_it(self):
        # 反向对照：main.py 一旦再写一份同名类，热更新就会改到另一个对象（L-03 的病根）。
        self.assertNotIn('class SlotLimiter', MAIN_SRC)
        self.assertIn('from .limiter import DownloadLimiter, SlotLimiter', MAIN_SRC)

    async def _run(self, limiter, workers, hold=0.02):
        live = {'now': 0, 'max': 0}

        async def worker():
            async with limiter:
                live['now'] += 1
                live['max'] = max(live['max'], live['now'])
                await asyncio.sleep(hold)
                live['now'] -= 1

        await asyncio.gather(*(worker() for _ in range(workers)))
        return live['max']

    async def test_respects_initial_limit(self):
        self.assertEqual(await self._run(self.limiter_cls(2), 6), 2)

    async def test_raising_limit_applies_without_new_object(self):
        limiter = self.limiter_cls(1)
        raiser = asyncio.create_task(self._raise_after(limiter, 3, 0.01))
        peak = await self._run(limiter, 6, hold=0.03)
        await raiser
        self.assertGreaterEqual(peak, 2, 'L-03：调大限额后新并发必须能起来')
        self.assertLessEqual(peak, 3, 'L-03：不得超过新限额')

    async def _raise_after(self, limiter, limit, delay):
        await asyncio.sleep(delay)
        await limiter.reconfigure(limit)

    async def test_lowering_limit_does_not_overrun_afterwards(self):
        limiter = self.limiter_cls(4)
        lowered = asyncio.create_task(self._raise_after(limiter, 1, 0.005))
        await self._drain(limiter, 4, hold=0.06)
        await lowered
        self.assertEqual(await self._run(limiter, 4, hold=0.02), 1,
                         'L-03：调小之后仍按旧限额放行 = 换闸语义')

    async def _drain(self, limiter, workers, hold):
        await self._run(limiter, workers, hold=hold)

    async def test_invalid_limit_floors_at_one(self):
        limiter = self.limiter_cls(0)
        self.assertEqual(limiter.limit, 1)
        self.assertEqual(await self._run(limiter, 3), 1)

    def test_apply_runtime_config_no_longer_swaps_the_semaphore(self):
        fn = _node(_tree(MAIN_SRC), 'apply_runtime_config', (ast.AsyncFunctionDef,))
        src = ast.unparse(fn)
        self.assertNotIn('asyncio.Semaphore(', src,
                         'L-03：热更新又换成新信号量，新旧并发会短暂叠加')
        self.assertIn('reconfigure(', src, 'L-03：并发数热更新必须改同一个闸')

    def test_backfill_only_on_channel_change(self):
        fn = _node(_tree(MAIN_SRC), 'apply_runtime_config', (ast.AsyncFunctionDef,))
        target = None
        for node in ast.walk(fn):
            if isinstance(node, ast.If) and 'channels is not None' in ast.unparse(node.test):
                target = node
                break
        self.assertIsNotNone(target, '找不到 channels 分支')
        # 必须是分支体里再套一层「只看 channels_changed」的判断：外层条件本身
        # 就含 channels_changed，用 walk 找内层会把它自己当成守卫（变异逃得过）。
        guarded = [n for n in target.body
                   if isinstance(n, ast.If) and ast.unparse(n.test) == 'channels_changed'
                   and any('download_history' in ast.unparse(c)
                           for c in ast.walk(n) if isinstance(c, ast.Call))]
        self.assertTrue(guarded, 'L-03：历史补采仍无条件触发，改一次配置就全库扫一次')


# ---------------------------------------------------------------
# L-11 / L-25：分页口径单一来源 + 候选生成只取需要的列
# ---------------------------------------------------------------

class ImagePagingTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / 'collector.db')
        for i in range(1, 8):
            self.db.conn.execute(
                'INSERT INTO images(id,category,channel_key,message_id,file_path,sha256,status)'
                ' VALUES (?,?,?,?,?,?,?)',
                (i, 'cat', '@c', i, f'cat/{i}.jpg', f'sha{i}',
                 'trashed' if i == 4 else 'active'))
        self.db.conn.commit()

    def tearDown(self):
        self.db.close()

    def test_keyset_paging_covers_every_row_once(self):
        ids = [r['id'] for r in self.db.iter_image_records(batch=3)]
        self.assertEqual(ids, list(range(1, 8)), 'L-11：游标分页不得漏行或重行')

    def test_validation_rows_are_narrow_and_active_only(self):
        rows = list(self.db.iter_validation_rows(batch=2))
        self.assertEqual(sorted({k for r in rows for k in r}),
                         ['file_path', 'id', 'tags'], 'L-25：候选生成只需三列')
        self.assertNotIn(4, [r['id'] for r in rows], 'L-25：active 过滤要在 SQL 侧')

    def test_main_no_longer_hand_rolls_the_loop(self):
        fn = _node(_tree(MAIN_SRC), 'iter_image_records', (ast.FunctionDef,))
        self.assertEqual([n for n in ast.walk(fn) if isinstance(n, ast.While)], [],
                         'L-11：main 里又手写了一份分页循环')
        self.assertIn('iter_image_records', ast.unparse(fn))

    def test_ai_validation_uses_the_shared_iterator(self):
        tree = _tree(AI_VALIDATION_SRC)
        for name in ('generate_candidates', 'generate_stratified_candidates'):
            fn = _node(tree, name, (ast.FunctionDef,))
            calls = [ast.unparse(c) for c in ast.walk(fn) if isinstance(c, ast.Call)]
            self.assertFalse([c for c in calls if 'image_records_after' in c],
                             f'L-11：{name} 仍在手写游标')
            self.assertTrue(any('iter_validation_rows' in c for c in calls),
                            f'L-25：{name} 未使用窄列游标')

    def test_curve_cache_reused_until_scores_change(self):
        metric = {'label': '黑丝', 'threshold': 0.42}
        items = [{'label': '黑丝', 'image_id': i, 'reviewed': True,
                  'expected': i % 2 == 0, 'score': 0.3 + i / 100} for i in range(1, 21)]
        cfg = {'model': {'threshold': 0.42, 'strict_thresholds': {}}}
        with mock.patch.object(ai_validation, '_curve_points',
                               side_effect=ai_validation._curve_points) as spy:
            first = ai_validation.summary({'items': items, 'metrics': [metric]}, cfg)
            self.assertEqual(spy.call_count, 1)
            persisted = first['metrics'][0]
            self.assertTrue(persisted['curve_sig'], 'L-25：曲线要带复用签名一起落盘')
            second = ai_validation.summary({'items': items, 'metrics': [persisted]}, cfg)
            self.assertEqual(spy.call_count, 1, 'L-25：样本未变时渲染不得重算曲线')
            self.assertEqual(second['metrics'][0]['curve'], persisted['curve'])
            items[0]['score'] = 0.999
            ai_validation.summary({'items': items, 'metrics': [persisted]}, cfg)
            self.assertEqual(spy.call_count, 2, 'L-25：分数分布变了必须重算')

    def test_curve_signature_is_order_insensitive(self):
        rows = [(0.7, True), (0.2, False)]
        self.assertEqual(ai_validation._curve_signature(rows),
                         ai_validation._curve_signature(list(reversed(rows))))
        self.assertNotEqual(ai_validation._curve_signature(rows),
                            ai_validation._curve_signature([(0.7, False), (0.2, False)]))


# ---------------------------------------------------------------
# L-12：常驻任务登记表
# ---------------------------------------------------------------

class ResidentTaskTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tree = _tree(MAIN_SRC)
        registry = next(n for n in tree.body if isinstance(n, ast.Assign)
                        and getattr(n.targets[0], 'id', '') == 'RESIDENT_TASKS')
        cls.env = _exec([registry, _node(tree, 'spawn_resident', (ast.FunctionDef,))])
        cls.spawn = staticmethod(cls.env['spawn_resident'])
        cls.registry = cls.env['RESIDENT_TASKS']

    async def test_registered_and_forgotten(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def job():
            started.set()
            await release.wait()

        task = self.spawn(job(), 'demo')
        await asyncio.wait_for(started.wait(), 1)
        self.assertIs(self.registry.get('demo'), task, 'L-12：任务没有登记')
        release.set()
        await task
        await asyncio.sleep(0)
        self.assertNotIn('demo', self.registry, 'L-12：已结束的任务该让位')

    async def test_same_name_replaced(self):
        async def short():
            await asyncio.sleep(0)

        first = self.spawn(short(), 'dup')
        second = self.spawn(short(), 'dup')
        self.assertIs(self.registry.get('dup'), second)
        await asyncio.gather(first, second)

    def test_main_does_not_list_tasks_by_hand(self):
        fn = _node(_tree(MAIN_SRC), 'main', (ast.AsyncFunctionDef,))
        src = ast.unparse(fn)
        self.assertNotIn('asyncio.create_task(', src,
                         'L-12：main() 里又出现裸 create_task，取消清单会漏')
        self.assertIn('RESIDENT_TASKS', src, 'L-12：退出流程不再读登记表')
        self.assertEqual(src.count('spawn_resident('), 10,
                         'L-12：常驻任务数量与登记次数对不上')


# ---------------------------------------------------------------
# L-23：只读连接线程本地复用
# ---------------------------------------------------------------

class ReadConnCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.data_dir = Path(self.temp.name)
        Database(self.data_dir / 'collector.db').close()
        self.env_patch = mock.patch.dict(os.environ, {'TG_DATA_DIR': str(self.data_dir)})
        self.env_patch.start()
        # 线程本地缓存会把库文件句柄留在进程里（conn.close() 在 L-23 之后是 no-op），
        # Windows 下临时目录就删不掉，因此先释放句柄再删目录。cleanup 是 LIFO：
        # 注册顺序要反过来写。
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.env_patch.stop)
        self.addCleanup(self._drop_cache)

    def _drop_cache(self):
        webapi.close_thread_read_conn()

    def test_connection_reused_and_close_is_lazy(self):
        self._drop_cache()
        with mock.patch.object(webapi.sqlite3, 'connect',
                               wraps=sqlite3.connect) as connect:
            first = webapi._db_conn()
            first.execute('SELECT 1 FROM images').fetchall()
            first.close()
            second = webapi._db_conn()
            self.assertIs(first, second, 'L-23：close() 之后连接应可继续复用')
            self.assertEqual(connect.call_count, 1,
                             f'L-23：每请求建连未被消除（{connect.call_count} 次）')
            second.execute('SELECT COUNT(*) FROM images').fetchone()

    def test_replaced_file_invalidates_the_cache(self):
        self._drop_cache()
        first = webapi._db_conn()
        # 容器里备份还原会把 collector.db 换成另一个 inode。Windows 不允许替换
        # 正被占用的文件，因此直接伪造身份变化，走同一条判定分支。
        with mock.patch.object(webapi, '_file_identity', return_value=('other', 2)):
            second = webapi._db_conn()
        self.assertIsNot(first, second, 'L-23：库文件被换掉后仍在复用旧句柄')
        self.assertEqual(second.execute('SELECT COUNT(*) FROM images').fetchone()[0], 0)

    def test_cache_is_per_thread(self):
        self._drop_cache()
        seen = {}

        def other():
            conn = webapi._db_conn()
            seen['conn'] = conn
            # 线程退出前释放自己那份句柄，否则 Windows 上文件被占住删不掉临时目录。
            webapi.close_thread_read_conn()

        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
        self.assertIsNot(seen['conn'], webapi._db_conn(),
                         'L-23：sqlite3 连接不能跨线程共享')

    def test_readonly_pragma_still_applied(self):
        self._drop_cache()
        conn = webapi._db_conn()
        self.assertEqual(conn.execute('PRAGMA query_only').fetchone()[0], 1)

    def test_release_gives_the_file_back(self):
        self._drop_cache()
        webapi._db_conn()
        self.assertTrue(webapi.close_thread_read_conn())
        self.assertFalse(webapi.close_thread_read_conn(),
                         'L-23：重复释放不应假装还持有句柄')
        # 句柄真的还给操作系统：Windows 上被占用的文件改名不了（临时库清理的前提）
        os.replace(webapi._db_path(), self.data_dir / 'gone.db')

    def test_worker_thread_handle_is_releasable(self):
        # 工作线程跑完就不会再进 _db_conn，threading.local 式的缓存谁也拿不回它的句柄；
        # 登记表必须能让别的线程逐条关闭。
        def worker():
            webapi._db_conn()

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        self.assertGreaterEqual(webapi.close_all_read_conns(), 1,
                                'L-23：登记表里没有工作线程的句柄')
        os.replace(webapi._db_path(), self.data_dir / 'gone-worker.db')

    def test_recycled_inode_does_not_cross_databases(self):
        # 删除后 inode 会被复用：只比 (dev, ino) 可能把另一个库判成同一个文件。
        with mock.patch.object(webapi, '_file_identity', return_value=(7, 7)):
            first = webapi._db_conn()
            other = self.data_dir / 'other'
            other.mkdir()
            Database(other / 'collector.db').close()
            with mock.patch.dict(os.environ, {'TG_DATA_DIR': str(other)}):
                second = webapi._db_conn()
        self.assertIsNot(first, second, 'L-23：换库目录后仍在读上一个文件')
        webapi.close_thread_read_conn()

    def test_identity_actually_distinguishes_files(self):
        # 缓存正确性完全依赖身份可比：假 inode 会让不同库被判成同一个文件。
        self._drop_cache()
        first = webapi._file_identity(webapi._db_path())
        other = self.data_dir / 'other.db'
        Database(other).close()
        second = webapi._file_identity(str(other))
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second,
                            'L-23：两个不同库的文件身份相同，缓存会读错库')
        self.assertNotEqual(webapi._file_identity(str(self.data_dir / 'missing.db')), first)


# ---------------------------------------------------------------
# L-24：每连接 PRAGMA 一致
# ---------------------------------------------------------------

class PerConnectionPragmaTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        db = Database(Path(self.temp.name) / 'collector.db')
        self.path = db.path if hasattr(db, 'path') else Path(self.temp.name) / 'collector.db'
        db.close()

    def _open(self, readonly):
        conn = sqlite3.connect(str(self.path), timeout=10)
        configure_conn(conn, readonly=readonly)
        return conn

    def test_non_default_pragmas_reach_every_connection(self):
        for readonly in (False, True):
            with self.subTest(readonly=readonly):
                conn = self._open(readonly)
                try:
                    self.assertEqual(conn.execute('PRAGMA temp_store').fetchone()[0], 1,
                                     'L-24：temp_store 应为 FILE')
                    self.assertEqual(conn.execute('PRAGMA wal_autocheckpoint').fetchone()[0],
                                     1000, 'L-24：checkpoint 节奏应与建库一致')
                    self.assertEqual(conn.execute('PRAGMA cache_size').fetchone()[0], -8192)
                    self.assertEqual(conn.execute('PRAGMA busy_timeout').fetchone()[0], 30000)
                finally:
                    conn.close()

    def test_schema_pragmas_reach_every_connection(self):
        # 建库时写过的 PRAGMA，新连接也必须拿到，否则只有首次建库那条主连接生效。
        schema = next(n.value.value for n in _tree(DB_SRC).body
                      if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'SCHEMA_TABLES')
        built = {line.split('=')[0].replace('PRAGMA', '').strip().lower()
                 for line in schema.splitlines() if line.strip().upper().startswith('PRAGMA')}
        fn = _node(_tree(DB_SRC), 'configure_conn', (ast.FunctionDef,))
        applied = set()
        for call in ast.walk(fn):
            if isinstance(call, ast.Call) and getattr(call.func, 'attr', '') == 'execute':
                literal = next((a for a in call.args if isinstance(a, ast.Constant)), None)
                if literal is not None:
                    applied.add(str(literal.value).split('=')[0].replace('PRAGMA', '').strip().lower())
        for name in built:
            self.assertIn(name, applied, f'L-24：{name} 只在建库时下发过一次')


# ---------------------------------------------------------------
# L-28：队列查询不再绑定索引名
# ---------------------------------------------------------------

class QueuePlanTests(unittest.TestCase):
    def test_no_index_hint_anywhere(self):
        hints = [c.lineno for c in ast.walk(_tree(AI_JOBS_SRC))
                 if isinstance(c, ast.Constant) and isinstance(c.value, str)
                 and 'INDEXED BY' in c.value.upper()]
        self.assertEqual(hints, [], f'L-28：第 {hints} 行仍硬绑索引名')
        for name in ('db.py', 'webapi.py', 'main.py', 'similar_scan.py'):
            path = ROOT / 'app' / name
            if path.exists():
                self.assertNotIn('INDEXED BY', path.read_text(encoding='utf-8-sig').upper(),
                                 f'L-28：{name} 又引入索引提示')

    def test_planner_still_picks_the_queue_index(self):
        with TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / 'collector.db')
            try:
                for i in range(1, 201):
                    db.conn.execute(
                        'INSERT INTO images(id,category,channel_key,message_id,file_path,sha256,status)'
                        ' VALUES (?,?,?,?,?,?,?)',
                        (i, 'cat', '@c', i, f'cat/{i}.jpg', f'sha{i}', 'active'))
                db.conn.commit()
                ai_jobs.pending_rows(db, 'v1')  # 触发 prepare_ai_queue
                db.conn.execute("UPDATE image_ai_results SET version='v1', state='pending'")
                db.conn.commit()
                plan = ' '.join(str(r[3]) for r in db.conn.execute(
                    'EXPLAIN QUERY PLAN ' + ai_jobs.PENDING_SQL,
                    ('v1', 0, 'v1', 0, 0, 64)).fetchall())
                self.assertIn('idx_ai_queue', plan, f'L-28：去掉提示后计划退化为：{plan}')
                self.assertNotIn('SCAN image_ai_results', plan)
            finally:
                db.close()


if __name__ == '__main__':
    unittest.main()
