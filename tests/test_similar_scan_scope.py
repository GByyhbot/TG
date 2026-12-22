# -*- coding: utf-8 -*-
"""相似扫描 save_candidates 路径回归（2026-11-21 热修批）。

曾因 similar_review 导入被收进 _plan_candidates 局部作用域，
scan_similar_all 外层引用触发 NameError 使扫描必失败、错误串渲染进
控制台「相似图检测」卡片。本测试以桩依赖实际执行 scan_similar_all
全路径（含 save_candidates 落库），锁定该名字错误不再发生。
"""
import ast
import asyncio
import logging
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from app import similar_review as review
from app.common import local_stamp


def _extract_scan_fn():
    tree = ast.parse((Path(__file__).resolve().parents[1] / 'app' / 'main.py').read_text(encoding='utf-8-sig'))
    nodes = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'scan_similar_all']
    assert len(nodes) == 1, 'main.py 缺少 scan_similar_all'
    return nodes[0]


class SimilarScanScopeTests(unittest.TestCase):
    def test_scan_similar_all_reaches_save_candidates(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        library = root / 'library'
        library.mkdir()
        for name in ('a.jpg', 'b.jpg'):
            (library / name).write_bytes(b'img')

        # M-10 召回阶段的窄列流：只 (id, phash, dhash)，整行由 get_images_full 取
        hash_rows = [
            dict(id=1, phash='0000000000000001', dhash='0000000000000001'),
            dict(id=2, phash='0000000000000002', dhash='0000000000000002'),
        ]
        rows = {
            1: dict(id=1, status='active', favorite=0, width=800, height=600,
                    size_bytes=100, file_path='a.jpg', phash='0000000000000001', dhash='0000000000000001'),
            2: dict(id=2, status='active', favorite=0, width=800, height=600,
                    size_bytes=50, file_path='b.jpg', phash='0000000000000002', dhash='0000000000000002'),
        }

        def fake_pairs(records, phash_threshold, dhash_threshold):
            # 真实 similar_hash_pairs 会消费这个生成器；桩必须同样消费，
            # 否则召回段的 NameError/AttributeError 全被吞掉（本文件存在的意义）。
            seen = list(records)
            self.assertEqual([sorted(row) for row in seen], [['dhash', 'id', 'phash']] * 2)
            return [(1, 2)], len(seen)

        env = dict(
            __name__='app.main', __package__='app',
            asyncio=asyncio, log=logging.getLogger('test'), datetime=datetime,
            local_stamp=local_stamp,
            CFG={'download': {'phash_distance': 12, 'dhash_distance': 12}},
            similar_hash_pairs=fake_pairs,
            DB=SimpleNamespace(
                get_images_full=lambda ids: rows,
                iter_hash_records=lambda batch=2048: iter(hash_rows),
            ),
            LIBRARY_DIR=library,
            DATA_DIR=root,
        )
        exec(compile(ast.Module(body=[_extract_scan_fn()], type_ignores=[]), 'main.py', 'exec'), env)
        asyncio.run(env['scan_similar_all']())
        result = env['SIMILAR_SCAN_RESULT']
        self.assertEqual(result['count'], 1)
        self.assertIn('扫描 2 张', result['detail'])
        self.assertIn('生成 1 项', result['detail'])
        # save_candidates 真实落库（NameError 会在该步之前抛出）
        pending = review.list_items(root, 'candidates')
        self.assertEqual(len(pending), 1)
        # 保留判定：文件更大者保留（#1 size 100 > #2 size 50）
        self.assertEqual((pending[0]['drop_id'], pending[0]['keep_id']), (2, 1))
        review.close_cached_connections()
        tmp.cleanup()





class SimilarPageContractTests(unittest.TestCase):
    """相似审核页（Vue 版）的渲染契约（旧 similar.js 的 TDZ 回归与建卡类名问题）。

    批次 2：similar.js / similar.html 已 Vue 化 → SimilarPage.vue。旧的两条
    「初始化顺序 / createElement 拼类名」问题在 SFC 里不存在（模板 + 声明顺序），
    这里改为钉住等价结果：候选卡必须是 article.sim-item、样式选择器仍命中。"""

    def setUp(self):
        src = Path(__file__).resolve().parents[1] / 'frontend' / 'src'
        self.page = (src / 'pages' / 'admin' / 'SimilarPage.vue').read_text(encoding='utf-8')
        self.css = (src / 'styles' / 'review.css').read_text(encoding='utf-8')

    def test_candidate_card_uses_sim_item_and_is_active(self):
        self.assertIn('sim-item', self.page)
        self.assertIn('is-active', self.page)
        self.assertNotIn("createElement('article')", self.page)

    def test_sim_item_css_has_matching_dom_contract(self):
        self.assertIn('article.sim-item', self.css)
        self.assertIn('article.sim-item.is-active', self.css)

    def test_progress_is_computed_after_state(self):
        # 旧 TDZ 问题的等价物：状态声明在前、computed 在后（SFC setup 顺序）
        self.assertLess(self.page.index('const candidates = ref'), self.page.index('computed('))


if __name__ == '__main__':
    unittest.main()
