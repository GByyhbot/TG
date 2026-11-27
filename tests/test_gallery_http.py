"""HTTP round trip for signed media and administrator-only mutations."""
import hashlib
import hmac
import json
import os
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
from app.db import Database


class GalleryHTTPTests(unittest.TestCase):
    def test_read_share_write_delete_roundtrip(self):
        import uvicorn
        from fastapi.staticfiles import StaticFiles
        from app import webapi
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library = root / 'library'
            (library / 'cat').mkdir(parents=True)
            Image.new('RGB', (32, 32), 'red').save(library / 'cat' / 'photo.jpg')
            config = root / 'config.yaml'
            config.write_text('public_api: {enabled: true, api_key: reader}')
            db = Database(root / 'collector.db')
            db.save_image_and_mark_processed(category='cat', channel_key='c', channel_title='c',
                message_id=1, message_date=None, file_path='cat/photo.jpg', sha256='test', phash=None,
                dhash=None, width=32, height=32, size_bytes=100)
            db.close()
            routes = list(webapi.web_app.router.routes)
            self.enterContext(patch.object(
                webapi.web_app.router, 'routes',
                [r for r in routes if getattr(r, 'path', None) != '/images']))
            self.enterContext(patch.object(webapi, '_PUBLIC_KEY_CACHE', {}))
            server = None
            thread = None
            try:
                webapi.web_app.mount('/images', StaticFiles(directory=library))
                with patch.dict(os.environ, TG_DATA_DIR=str(root), TG_CONFIG=str(config),
                                TG_ADMIN_PASSWORD='integration-password'), \
                     patch.object(webapi, 'LIBRARY_DIR', library), \
                     patch.object(webapi, 'THUMBS_DIR', root / 'thumbs'):
                    sock = socket.socket()
                    sock.bind(('127.0.0.1', 0))
                    base = f'http://127.0.0.1:{sock.getsockname()[1]}'
                    server = uvicorn.Server(uvicorn.Config(webapi.web_app, log_level='error', lifespan='off'))
                    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
                    thread.start()
                    deadline = time.monotonic() + 5
                    while not server.started:
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(.01)
                    def get(url, headers=None):
                        request = urllib.request.Request(url, headers=headers or {})
                        with urllib.request.urlopen(request, timeout=3) as response:
                            return response.read(), response.headers
                    data, _ = get(base + '/api/gallery?key=reader')
                    meta_raw, _ = get(base + '/api/gallery/meta?key=reader')
                    meta = json.loads(meta_raw)
                    self.assertEqual(meta['channels'][0]['key'], 'c')
                    self.assertEqual(meta['channels'][0]['name'], 'c')
                    self.assertEqual(meta['channels'][0]['count'], 1)
                    self.assertTrue(meta['date_min'] and meta['date_max'])
                    item = json.loads(data)['items'][0]
                    media_raw, _ = get(base + '/api/gallery/media?id=1',
                                       {'X-API-Key': 'reader'})
                    media = json.loads(media_raw)['data']
                    self.assertIn('/thumbs/cat/photo.jpg.webp?', media['thumbnail_url'])
                    self.assertIn('/images/cat/photo.jpg?', media['url'])
                    refreshed_body, refreshed_headers = get(media['thumbnail_url'])
                    self.assertTrue(refreshed_body)
                    self.assertEqual(refreshed_headers['Cache-Control'], 'private, max-age=3600')
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        get(base + '/api/gallery/media?id=1')
                    self.assertEqual(error.exception.code, 403)
                    error.exception.close()
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        get(base + '/api/gallery/media?id=999999',
                            {'X-API-Key': 'reader'})
                    self.assertEqual(error.exception.code, 404)
                    error.exception.close()
                    self.assertIn('sig=', item['url'])
                    body, headers = get(item['url'])
                    self.assertTrue(body)
                    self.assertEqual(headers['Cache-Control'], 'private, no-store')
                    body, headers = get(item['thumbnail_url'])
                    self.assertTrue(body)
                    # 缩略图 200 可本地缓存 1h（签名 URL 时效内翻页/回退复用）；原图维持 no-store
                    self.assertEqual(headers['Cache-Control'], 'private, max-age=3600')
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        get(base + '/images/cat/photo.jpg')
                    self.assertEqual(error.exception.code, 403)
                    self.assertEqual(error.exception.headers['Cache-Control'], 'private, no-store')
                    error.exception.close()
                    payload = json.dumps({'ids': [1]}).encode()
                    request = urllib.request.Request(base + '/api/gallery/delete?key=reader', data=payload,
                                                      headers={'Content-Type': 'application/json'})
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(request, timeout=3)
                    self.assertEqual(error.exception.code, 403)
                    error.exception.close()
                    token = f'operator.{int(time.time()) + 60}'
                    signature = hmac.new(webapi._admin_session_secret(), token.encode(), hashlib.sha256).hexdigest()
                    request.add_header('Cookie', f'{webapi.SESSION_COOKIE}={token}.{signature}')
                    request.add_header('X-Requested-With', 'XMLHttpRequest')
                    with urllib.request.urlopen(request, timeout=3) as response:
                        self.assertEqual(json.load(response)['data']['ok'], [1])
                    self.assertFalse((library / 'cat' / 'photo.jpg').exists())
                    self.assertTrue((root / 'recycle-bin/1/original').is_file())
                    # A valid signature cannot serve a removed original or cached thumb.
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        get(item['thumbnail_url'])
                    self.assertEqual(error.exception.code, 404)
                    # 非 200 的缩略图响应不得缓存，避免懒生成失败修复后 404 被 3600s 粘住
                    self.assertEqual(error.exception.headers['Cache-Control'], 'private, no-store')
                    error.exception.close()
                    server.should_exit = True
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
            finally:
                from app import similar_review as _review  # C12 连接缓存随临时目录释放
                _review.close_cached_connections()
                webapi.close_all_read_conns()  # L-23 只读句柄按线程登记，工作线程的也要收回来
                if server:
                    server.should_exit = True
                if thread:
                    thread.join(5)
