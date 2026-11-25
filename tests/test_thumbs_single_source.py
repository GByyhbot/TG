# -*- coding: utf-8 -*-
"""M-26：缩略图根目录只有一个定义（common.DATA_DIR 派生）。

三处各写各的 `Path(os.getenv("TG_DATA_DIR", "/data")) / "thumbs"` 时，批量预热与
清理可能指向不同目录——TG_DATA_DIR 换成相对路径或换默认值后表现为「缩略图永远
重新生成」，而生成结果落在另一个目录里。
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'


class ThumbsRootSingleSourceTests(unittest.TestCase):
    def test_common_derives_it_from_data_dir(self):
        src = (APP / 'common.py').read_text(encoding='utf-8-sig')
        self.assertIn('THUMBS_DIR = DATA_DIR / "thumbs"', src,
                      'M-26：common 未提供唯一口径 THUMBS_DIR')

    def test_data_dir_read_once(self):
        """按 AST 数（注释里会引用旧写法，字符串计数会被污染）。"""
        tree = ast.parse((APP / 'common.py').read_text(encoding='utf-8-sig'))
        hits = [n for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and n.value == 'TG_DATA_DIR']
        self.assertEqual(len(hits), 1,
                         'M-26：TG_DATA_DIR 在 common 里被读了多次，路径口径不再唯一')

    def test_main_does_not_rebuild_the_path(self):
        src = (APP / 'main.py').read_text(encoding='utf-8-sig')
        self.assertNotIn('"TG_DATA_DIR"', src, 'M-26：main.py 仍在直接读 TG_DATA_DIR')
        tree = ast.parse(src)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == 'common' and node.level == 1:
                names |= {a.name for a in node.names}
        self.assertIn('THUMBS_DIR', names, 'M-26：main.py 未从 common 引入 THUMBS_DIR')
        # 批量预热与清理两处引用都必须是它
        fn_src = ast.unparse(next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
            and n.name == 'generate_thumbnails'))
        self.assertIn('THUMBS_DIR', fn_src)
        self.assertNotIn('thumbs"', fn_src.replace('THUMBS_DIR', ''),
                         'M-26：generate_thumbnails 仍在自己拼 thumbs 路径')

    def test_webapi_imports_instead_of_redefining(self):
        src = (APP / 'webapi.py').read_text(encoding='utf-8-sig')
        self.assertNotIn('THUMBS_DIR =', src, 'M-26：webapi 仍自行定义 THUMBS_DIR')
        self.assertRegex(src.replace(' ', ''), r'from\.commonimport.*THUMBS_DIR')

    def test_only_one_thumbs_literal_outside_common(self):
        """thumbs 目录名的字面量只允许出现在 common（定义）与参数化模块（自带 data_dir）。"""
        for name in ('main.py', 'webapi.py'):
            src = (APP / name).read_text(encoding='utf-8-sig')
            self.assertNotIn('/ "thumbs"', src, f'M-26：{name} 仍在拼 "thumbs" 目录')
            self.assertNotIn("/ 'thumbs'", src, f'M-26：{name} 仍在拼 thumbs 目录')

    def test_data_dir_env_actually_moves_the_root(self):
        """换 TG_DATA_DIR 后 THUMBS_DIR 必须跟着走（证明是派生而非并列）。"""
        code = ("import os, sys; os.environ['TG_DATA_DIR']=sys.argv[1];"
                "from app.common import DATA_DIR, THUMBS_DIR;"
                "print(str(THUMBS_DIR)==str(DATA_DIR/'thumbs'))")
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.run([sys.executable, '-c', code, tmp.replace('\\', '/')],
                                 cwd=str(ROOT), capture_output=True, text=True, timeout=120)
        self.assertIn('True', out.stdout, out.stderr[-500:])


if __name__ == '__main__':
    unittest.main()
