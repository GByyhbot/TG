# -*- coding: utf-8 -*-
"""M-28：`/images` 只按扩展名白名单提供，白名单只有 app/common.py 一份。

图库目录（NAS 共享盘 `/data/library`）此前用默认 `StaticFiles` 直接挂出去，它会按扩展名
推断 Content-Type 原样返回任意文件——放进一个 `.html` 或 `.svg`，就能在图库同源域上执行脚本。
`.svg` 尤其不能"看起来无害"地放过去：SVG 可以内嵌 `<script>`，同源即等于 XSS。

修法有两半，缺一不可：
1. 服务侧：`webapi._library_static_files()` 对非白名单扩展名直接 404；
2. 口径侧：同一组扩展名以前在 indexer.py、webapi.py、thumbs.py 各写一遍，扩一个格式
   只会改到一处，出现"索引里有、请求 404"或反之——现在三处都走 `common.is_image_name`。

只用 stdlib + uvicorn + PIL（候选镜像都装），HTTP 侧沿用 `test_gallery_http.py` 的
"起真服务器 + urllib" 口径，不引入 httpx。
"""
import ast
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

from app import common, webapi  # noqa: E402


def http_status(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.headers.get('content-type', '')
    except urllib.error.HTTPError as error:
        # 404 也要把响应读完关掉，否则 unittest 会刷 ResourceWarning 掩盖真信号。
        error.read()
        error.close()
        return error.code, ''


class IsImageNameTests(unittest.TestCase):
    def test_media_suffixes_accept_case_variants(self):
        for name in ('cat/photo.jpg', 'a.JPEG', 'b.webp', 'c.Gif', 'd.png', 'e.bmp'):
            self.assertTrue(common.is_image_name(name), name)

    def test_scriptable_and_plain_files_are_not_media(self):
        # .svg 能带脚本，.html 直接是 HTML；两者都不该被当成媒体端出去。
        for name in ('x.svg', 'evil.html', 'notes.txt', 'shell.php', 'archive.tar.gz',
                    'no-extension', '.gitignore'):
            self.assertFalse(common.is_image_name(name), name)

    def test_the_verdict_comes_from_the_shared_set(self):
        """反证＋真行为：判定跟着 IMAGE_EXTENSIONS 走，不是函数里再抄一份字面量。"""
        with patch.object(common, 'IMAGE_EXTENSIONS', frozenset({'.xyz'})):
            self.assertTrue(common.is_image_name('a.xyz'))
            self.assertFalse(common.is_image_name('a.jpg'))


class ImagesHTTPAllowlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.library = root / 'library' / 'cat'
        cls.library.mkdir(parents=True)
        Image.new('RGB', (16, 16), 'red').save(cls.library / 'photo.jpg')
        (cls.library / 'evil.html').write_text('<script>alert(1)</script>', encoding='utf-8')
        # 1x1 的 SVG，内容里带脚本：证明"文件真的存在且可读"时依然被 404 拦住。
        (cls.library / 'evil.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            encoding='utf-8')
        (cls.library / 'payload.txt').write_text('txt', encoding='utf-8')

        from fastapi import FastAPI

        import uvicorn
        app = FastAPI()
        with patch.object(webapi, 'LIBRARY_DIR', cls.library.parent):
            static = webapi._library_static_files()
        app.mount('/images', static, name='images')
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        cls.base = 'http://127.0.0.1:%d' % sock.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(app, log_level='error', lifespan='off'))
        cls.thread = threading.Thread(target=cls.server.run, kwargs={'sockets': [sock]},
                                      daemon=True)
        cls.thread.start()
        deadline = time.monotonic() + 10
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError('uvicorn 没起来')
            time.sleep(0.01)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        cls.directory.cleanup()

    def test_real_image_still_serves(self):
        status, content_type = http_status(self.base + '/images/cat/photo.jpg')
        self.assertEqual(200, status)
        self.assertTrue(content_type.startswith('image/'), content_type)

    def test_html_and_svg_never_reach_the_client(self):
        for name in ('evil.html', 'evil.svg', 'payload.txt'):
            with self.subTest(name=name):
                self.assertTrue((self.library / name).is_file(), name)
                status, _ = http_status(self.base + '/images/cat/' + name)
                self.assertEqual(404, status,
                                 '%s 被静态挂载原样端出去，图库域就成了同源 XSS 面' % name)

    def test_missing_file_keeps_the_same_404_shape(self):
        status, _ = http_status(self.base + '/images/cat/nope.jpg')
        self.assertEqual(404, status)


class ExtensionListRatchetTests(unittest.TestCase):
    """只钉"又抄了一份白名单"这个形状：集合字面量里出现 ≥2 个受控扩展名。

    单个 `.webp` 后缀（缩略图文件名）或 `or ".jpg"` 兜底不是重复清单，不该被算成违规。
    """

    def duplicated_lists(self, source):
        hits = []
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.Tuple, ast.Set, ast.List)):
                continue
            values = {item.value for item in node.elts
                      if isinstance(item, ast.Constant) and isinstance(item.value, str)}
            overlap = values & set(common.IMAGE_EXTENSIONS)
            if len(overlap) >= 2:
                hits.append(sorted(overlap))
        return hits

    def test_only_common_defines_an_extension_list(self):
        offenders = [p.relative_to(ROOT).as_posix() for p in sorted((ROOT / 'app').glob('*.py'))
                     if p.name != 'common.py' for _ in self.duplicated_lists(p.read_text(encoding='utf-8'))]
        self.assertEqual([], offenders,
                         '扩展名清单又写了第二遍：白名单与索引/缩略图会各自漂移（M-28 的根因）')

    def test_scanner_catches_a_duplicated_list(self):
        # 反证：上一条不是空断言——旧写法会被认出来，单文件后缀不会。
        self.assertEqual([['.jpg', '.png']],
                         self.duplicated_lists('EXTS = (".jpg", ".png")\n'))
        self.assertEqual([['.bmp', '.gif', '.jpeg', '.jpg', '.png', '.webp']],
                         self.duplicated_lists((ROOT / 'app' / 'common.py')
                                               .read_text(encoding='utf-8')))
        self.assertEqual([], self.duplicated_lists('path = name + ".webp"\n'))


if __name__ == '__main__':
    unittest.main()
