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




class SimilarJsInitOrderTests(unittest.TestCase):
    """similar.js 初始化顺序回归：updateProgress() 首次调用必须晚于
    processed/candidatesList 声明（40eaf93 曾因行尾提前调用触发 TDZ，
    整个 IIFE 崩溃、候选列表永不加载）。"""

    def test_update_progress_called_after_declarations(self):
        js = (Path(__file__).resolve().parents[1] / 'app' / 'static' / 'similar.js').read_text(encoding='utf-8')
        # 顶层初始化调用点（紧跟操作栏绑定）；submit() 函数体内的运行时调用不算
        init_call = js.find("updateProgress();\nel('bar-recycle')")
        decl_processed = js.find('let processed=0;')
        decl_list = js.find('const candidatesList=')
        self.assertNotEqual(init_call, -1)
        self.assertGreater(init_call, decl_processed)
        self.assertGreater(init_call, decl_list)
        # 40eaf93 引入的「load 定义收尾后的顶层过早调用」不得回归
        # （签名：}}updateProgress(); ；load() try 块内末尾的合法刷新只带单层 }）
        self.assertNotIn('}}updateProgress();', js)




class SimilarCardClassTests(unittest.TestCase):
    """候选卡必须挂 sim-item 类（40eaf93 起建卡漏类，导致
    #candidates article.sim-item 选择器落空：进度恒「候选已清空」、
    ←/→ 导航不计卡、similar.html 卡片样式从未生效）。"""

    def test_card_creation_sets_sim_item_class(self):
        js = (Path(__file__).resolve().parents[1] / 'app' / 'static' / 'similar.js').read_text(encoding='utf-8')
        sites = js.count("createElement('article')")
        self.assertEqual(sites, 1, f'建卡出处应唯一，实际 {sites} 处（新增路径需逐一补类）')
        self.assertIn("createElement('article');card.className='sim-item';", js)

    def test_sim_item_css_has_matching_dom_contract(self):
        static = Path(__file__).resolve().parents[1] / 'app' / 'static'
        html = (static / 'similar.html').read_text(encoding='utf-8') + (static / 'review.css').read_text(encoding='utf-8')
        self.assertIn('article.sim-item', html)


if __name__ == '__main__':
    unittest.main()
