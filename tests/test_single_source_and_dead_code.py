# -*- coding: utf-8 -*-
"""批次 5 L 组B：单一来源与死代码清理（L-05/L-06/L-07/L-08/L-09/L-10/L-27）。

- L-05 动作名单：`common.ADMIN_ACTIONS` 与 main 的分发分支必须一致。
- L-06 SESSION_COOKIE：三处定义收口到 common。
- L-07 `_session_secret`：与 common.admin_session_secret 重复的死函数。
- L-08 今日指标：`today_summary` 之后遗留的 5 个单指标方法。
- L-09 `_MAX_AI_FAILURES`/`_preprocess_image`/`start_evaluation` 死代码；
  真实中止阈值改为 ai_jobs 的具名常量并被行为验证。
- L-10 download 数值范围表：表单层与配置层共用 common 的一份。
- L-27 session 备份时间戳取一次。
"""
import ast
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import ai_jobs, common
from app.admin import AdminServer, parse_channel_form
from app.db import Database

ROOT = Path(__file__).resolve().parents[1]


def _source(name):
    return (ROOT / 'app' / name).read_text(encoding='utf-8-sig')


def _tree(name):
    return ast.parse(_source(name))


def _func(tree, name, kinds=(ast.FunctionDef, ast.AsyncFunctionDef)):
    return next(n for n in ast.walk(tree) if isinstance(n, kinds) and n.name == name)


class ActionRegistryTests(unittest.TestCase):
    """L-05：白名单与分发处由测试钉住，不再靠人工同步。"""

    def _handled_actions(self):
        fn = _func(_tree('main.py'), 'handle_admin_action', (ast.AsyncFunctionDef,))
        names = set()
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
                names.update(k.value for k in node.value.keys
                             if isinstance(k, ast.Constant) and isinstance(k.value, str))
            if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
                pair = (node.left, node.comparators[0])
                const = next((s for s in pair if isinstance(s, ast.Constant)
                              and isinstance(s.value, str)), None)
                name = next((s for s in pair if isinstance(s, ast.Name) and s.id == 'action'), None)
                if const is not None and name is not None:
                    names.add(const.value)
        return names

    def test_registry_matches_dispatch(self):
        handled = self._handled_actions()
        self.assertTrue(handled, 'main.py 的 handle_admin_action 没解析出动作名')
        self.assertEqual(
            handled, set(common.ADMIN_ACTIONS),
            f'L-05：分发处与白名单不一致 → 只在分发处 {sorted(handled - set(common.ADMIN_ACTIONS))}，'
            f'只在白名单 {sorted(set(common.ADMIN_ACTIONS) - handled)}')

    def test_admin_has_no_local_copy(self):
        fn = _func(_tree('admin.py'), '_action')
        self.assertFalse([n for n in ast.walk(fn) if isinstance(n, ast.Set)],
                         'L-05：_action 里又写了一份动作集合')
        self.assertFalse([n for n in ast.walk(_tree('admin.py'))
                          if isinstance(n, ast.Assign) and any(
                              isinstance(t, ast.Name) and t.id == 'DOWNLOAD_NUMBER_FIELDS'
                              for t in n.targets)], 'L-10：admin 里仍有第二份范围表')

    def test_action_rejects_unknown_and_accepts_known(self):
        calls = []

        class Stub:
            action_callback = staticmethod(lambda action, label: calls.append((action, label)))

            def _run_async(self, fn, *args):
                return fn(*args)

        AdminServer._action(Stub(), 'scan_similar', '相似图检测')
        self.assertEqual(calls, [('scan_similar', '相似图检测')])
        with self.assertRaises(ValueError):
            AdminServer._action(Stub(), 'not_an_action')
        self.assertEqual(len(calls), 1, '未登记动作不得进入回调')


class SessionCookieSingleSourceTests(unittest.TestCase):
    """L-06/L-07：Cookie 名单源，死掉的密钥派生函数不再存在。"""

    def test_name_defined_once(self):
        from app import admin_web, webapi
        self.assertEqual(
            (common.SESSION_COOKIE, admin_web.SESSION_COOKIE, webapi.SESSION_COOKIE),
            ('tg_admin_session',) * 3)
        for name in ('admin_web.py', 'webapi.py'):
            offenders = [n.lineno for n in ast.walk(_tree(name))
                         if isinstance(n, ast.Assign)
                         and any(isinstance(t, ast.Name) and t.id == 'SESSION_COOKIE'
                                 for t in n.targets)]
            self.assertEqual(offenders, [], f'L-06：{name} 第 {offenders} 行又定义了一次')
        literals = [n.lineno for n in ast.walk(_tree('common.py'))
                    if isinstance(n, ast.Constant) and n.value == 'tg_admin_session']
        self.assertEqual(len(literals), 1, f'L-06：common 里出现多份 Cookie 名 {literals}')

    def test_dead_session_secret_removed(self):
        tree = _tree('admin_web.py')
        self.assertIsNone(
            next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                  and n.name == '_session_secret'), None),
            'L-07：与 common.admin_session_secret 重复的死函数仍在')
        self.assertFalse([n for n in ast.walk(tree)
                          if isinstance(n, ast.Import)
                          and any(a.name == 'hashlib' for a in n.names)],
                         'L-07：删掉唯一使用者后 hashlib 导入也应一并移除')


class DeadTodayMetricsTests(unittest.TestCase):
    """L-08：今日指标只留 today_summary 一个入口。"""

    DEAD = ('today_saved_count', 'today_saved_bytes', 'today_duplicate_count',
            'today_failed_count', 'today_skipped_count')

    def test_methods_removed(self):
        for name in self.DEAD:
            self.assertFalse(hasattr(Database, name), f'L-08：{name} 仍无人调用却留在库里')
        self.assertFalse([n for n in ast.walk(_tree('db.py'))
                          if isinstance(n, ast.FunctionDef) and n.name in self.DEAD])

    def test_today_summary_still_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / 'collector.db')
            try:
                db.save_image_and_mark_processed(
                    category='test', channel_key='c', channel_title='c', message_id=1,
                    message_date=None, file_path='1.jpg', sha256='h1', phash=None, dhash=None,
                    width=10, height=10, size_bytes=123)
                summary = db.today_summary()
            finally:
                db.close()
        self.assertEqual(summary['saved_count'], 1)
        self.assertEqual(summary['saved_bytes'], 123)


class DeadCodeRemovalTests(unittest.IsolatedAsyncioTestCase):
    """L-09：三处死代码删掉，真实阈值改为具名常量。"""

    def test_symbols_gone(self):
        self.assertNotIn('_MAX_AI_FAILURES', _source('main.py'),
                         'L-09：main 里的 30 次上限与实际行为（5 次）矛盾，应删除')
        for module, func in (('ai_classify.py', '_preprocess_image'),
                             ('ai_validation.py', 'start_evaluation')):
            self.assertIsNone(
                next((n for n in ast.walk(_tree(module))
                      if isinstance(n, ast.FunctionDef) and n.name == func), None),
                f'L-09：{module} 的 {func} 已无人调用')

    def test_threshold_constant_drives_behavior(self):
        self.assertEqual(ai_jobs.MAX_CONSECUTIVE_MODEL_FAILURES, 5)
        src = _source('ai_jobs.py')
        fn = _func(_tree('ai_jobs.py'), 'classify_pending', (ast.AsyncFunctionDef,))
        compares = [n for n in ast.walk(fn)
                    if isinstance(n, ast.Compare) and any(
                        isinstance(c, ast.Name) and c.id == 'MAX_CONSECUTIVE_MODEL_FAILURES'
                        for c in n.comparators)]
        self.assertEqual(len(compares), 1, '中止判断没有引用常量')
        self.assertIn('模型连续失败 {MAX_CONSECUTIVE_MODEL_FAILURES}', src,
                      '提示文案仍写死数字，改阈值后就会自相矛盾')

    async def test_aborts_after_five_consecutive_failures(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        db = Database(root / 'collector.db')
        self.addCleanup(db.close)
        for n in range(1, 9):
            db.save_image_and_mark_processed(
                category='test', channel_key='c', channel_title='c', message_id=n,
                message_date=None, file_path=f'{n}.jpg', sha256=f'h{n}', phash=None, dhash=None,
                width=10, height=10, size_bytes=10)
            (root / f'{n}.jpg').write_bytes(b'x')
        cfg = {'enabled': True, 'keywords': [], 'labels': [{'name': 'test'}]}
        with mock.patch.object(ai_jobs.ai, 'local_classify', side_effect=RuntimeError('boom')):
            result = await ai_jobs.classify_pending(db, root, cfg, asyncio.Lock(), lambda: False)
        self.assertEqual(result['state'], 'error')
        self.assertEqual(result['scanned'], 5)
        self.assertIn('连续失败 5 次', result['detail'])

    async def test_lower_threshold_aborts_earlier(self):
        # 反向对照：常量若只是摆设（判断里仍是硬编码 5），本条不会通过。
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        db = Database(root / 'collector.db')
        self.addCleanup(db.close)
        for n in range(1, 9):
            db.save_image_and_mark_processed(
                category='test', channel_key='c', channel_title='c', message_id=n,
                message_date=None, file_path=f'{n}.jpg', sha256=f'h{n}', phash=None, dhash=None,
                width=10, height=10, size_bytes=10)
            (root / f'{n}.jpg').write_bytes(b'x')
        cfg = {'enabled': True, 'keywords': [], 'labels': [{'name': 'test'}]}
        with mock.patch.object(ai_jobs, 'MAX_CONSECUTIVE_MODEL_FAILURES', 2), \
                mock.patch.object(ai_jobs.ai, 'local_classify', side_effect=RuntimeError('boom')):
            result = await ai_jobs.classify_pending(db, root, cfg, asyncio.Lock(), lambda: False)
        self.assertEqual(result['state'], 'error')
        self.assertEqual(result['scanned'], 2)
        self.assertIn('连续失败 2 次', result['detail'])


class DownloadRangeSingleSourceTests(unittest.TestCase):
    """L-10：表单层与配置层共用一份范围表。"""

    def test_ranges_identical(self):
        self.assertEqual(set(common.DOWNLOAD_FIELD_RANGES),
                         {'min_width', 'min_height', 'min_size_kb', 'max_size_mb', 'max_pixels',
                          'phash_distance', 'dhash_distance', 'history_limit'})
        self.assertEqual(common.DOWNLOAD_FIELD_RANGES['min_width'][1:], (0, 100000))

    def test_form_rejects_out_of_range(self):
        with self.assertRaises(ValueError) as ctx:
            parse_channel_form({
                'count': ['1'], 'name_0': ['分组'], 'category_0': ['cat'],
                'sources_0': ['@chan'], 'rule_min_width_0': ['200000'],
            })
        self.assertIn('100000', str(ctx.exception))

    def test_load_config_rejects_same_value(self):
        import yaml
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.yaml'
            path.write_text(yaml.safe_dump({'channels': [{
                'category': 'cat', 'sources': ['@chan'],
                'download': {'min_width': 200000}}]}), encoding='utf-8')
            with mock.patch.object(common, 'CONFIG_PATH', path):
                with self.assertRaises(RuntimeError) as ctx:
                    common.load_config()
        self.assertIn('min_width', str(ctx.exception))

    def test_load_config_bounds_come_from_the_table(self):
        # 反证：若 load_config 自己另写一份范围，合法上界就不再等于表里的值，
        # 「只改一处」会在运行期把正常配置判成非法。
        import yaml
        maximum = common.DOWNLOAD_FIELD_RANGES['min_width'][2]
        for value, should_raise in ((maximum, False), (maximum + 1, True)):
            with self.subTest(value=value):
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / 'config.yaml'
                    path.write_text(yaml.safe_dump({'channels': [{
                        'category': 'cat', 'sources': ['@chan'],
                        'download': {'min_width': value}}]}), encoding='utf-8')
                    with mock.patch.object(common, 'CONFIG_PATH', path):
                        if should_raise:
                            with self.assertRaises(RuntimeError):
                                common.load_config()
                        else:
                            try:
                                common.load_config()
                            except RuntimeError as exc:
                                self.assertNotIn('min_width', str(exc),
                                                 '表内上界不应被判成越界')


class SessionBackupStampTests(unittest.TestCase):
    """L-27：改名与日志共用同一时间戳，且不再函数内重复导入 time。"""

    def test_log_matches_renamed_target(self):
        fn = _func(_tree('main.py'), '_backup_duplicated_session')
        replaced = []
        os_stub = mock.Mock()
        os_stub.replace.side_effect = lambda a, b: replaced.append((a, b))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'tgcollector.session').write_bytes(b'x')
            (root / 'tgcollector.session-journal').write_bytes(b'y')
            # 函数内部 `import glob`，因此用真实临时目录喂给它，只桩掉改名。
            env = {'os': os_stub, 'time': time, 'log': mock.Mock(),
                   'SESSION_PATH': str(root / 'tgcollector')}
            exec(compile(ast.Module(body=[fn], type_ignores=[]), 'main.py', 'exec'), env)
            env['_backup_duplicated_session']()
        self.assertEqual(len(replaced), 2, '两个失效 session 文件都应改名')
        self.assertEqual(len(env['log'].warning.call_args_list), 2)
        for call, pair in zip(env['log'].warning.call_args_list, replaced):
            self.assertEqual(call[0][1], pair[0])
            self.assertEqual(call[0][-1], pair[1], 'L-27：日志里的文件名与实际改名不一致')
            self.assertTrue(pair[1].startswith(pair[0] + '.duplicated_'))

    def test_single_stamp_and_no_local_import(self):
        fn = _func(_tree('main.py'), '_backup_duplicated_session')
        stamps = [n for n in ast.walk(fn)
                  if isinstance(n, ast.Call) and getattr(n.func, 'attr', '') == 'time'
                  and isinstance(n.func.value, ast.Name) and n.func.value.id == 'time']
        self.assertEqual(len(stamps), 1,
                         f'L-27：时间戳取了 {len(stamps)} 次，改名与日志可能各算一次')
        self.assertFalse([n for n in ast.walk(fn) if isinstance(n, ast.Import)
                          and any(a.name == 'time' for a in n.names)],
                         'L-27：模块顶部已导入 time，函数内不应再导入')


if __name__ == '__main__':
    unittest.main()
