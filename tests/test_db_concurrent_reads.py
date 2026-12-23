# -*- coding: utf-8 -*-
"""回收站/相似审核并发读的线程安全守卫（2026-12-23 线上 500 回归）。

背景：NAS 容器日志出现
    sqlite3.InterfaceError: bad parameter or other API misuse
    at app/admin_web.py: admin_similar_image -> Database.get_image_full
主连接 check_same_thread=False 被采集线程与 FastAPI 线程池（同步 def 端点、
asyncio.to_thread）共用。`get_image_full` / `get_images_full` / `get_image`
原先不持 `_lock` 直接 `self.conn.execute`，缩略图并发请求与后台写事务撞车时
就会抛 InterfaceError（接口 500、页面上表现为「图片加载失败」）。

本文件钉住两层：
1. 行为层：多线程并发调用 get_image_full / get_images_full / get_image，外加
   另一线程持续写（mark_processed），不得出现任何异常；
2. 结构层：Database 上所有直接 `self.conn.execute(...)` 的公开方法必须包在
   `with self._lock` 里（AST 扫描，防止新加的方法再漏锁）。
"""
import ast
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.db import Database

DB_PY = Path(__file__).resolve().parents[1] / "app" / "db.py"


class ConcurrentReadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "collector.db")
        for i in range(1, 41):
            self.db.save_image_and_mark_processed(
                category="cat", channel_key="ch", channel_title="频道",
                message_id=i, message_date=None, file_path=f"cat/{i}.jpg",
                sha256=f"sha-{i}", phash=None, dhash=None,
                width=10, height=10, size_bytes=100,
            )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_concurrent_reads_and_writes_never_raise(self):
        ids = [r[0] for r in self.db.conn.execute("SELECT id FROM images").fetchall()]
        self.assertEqual(len(ids), 40)
        stop = threading.Event()
        errors = []

        def reader():
            try:
                while not stop.is_set():
                    for image_id in ids:
                        row = self.db.get_image_full(image_id)
                        assert row and row["id"] == image_id
                    rows = self.db.get_images_full(ids)
                    assert len(rows) == len(ids)
                    self.db.get_image(ids[0])
            except BaseException as exc:  # pragma: no cover - 失败时记录
                errors.append(exc)

        def writer():
            try:
                n = 1000
                while not stop.is_set():
                    n += 1
                    self.db.mark_processed("ch", n, "saved", "")
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=reader, daemon=True) for _ in range(4)]
        threads.append(threading.Thread(target=writer, daemon=True))
        for t in threads:
            t.start()
        self.db.get_image_full(ids[0])  # 主线程也同时读
        time.sleep(0.5)
        stop.set()
        for t in threads:
            t.join(5)
        self.assertEqual(errors, [])


class UnlockedRawReadGuardTests(unittest.TestCase):
    """AST 守卫：Database 里裸调 self.conn.execute 的方法必须持 _lock。"""

    def test_every_method_touching_conn_holds_lock(self):
        src = DB_PY.read_text(encoding="utf-8")
        tree = ast.parse(src)
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Database")
        offenders = []
        for node in cls.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if node.name in ("__init__", "from_conn", "close"):
                continue
            locked = any(
                isinstance(n, ast.With) and "_lock" in ast.dump(n)
                for n in ast.walk(node)
            )
            touches = any(
                isinstance(n, ast.Attribute)
                and n.attr in ("execute", "executemany", "executescript")
                and isinstance(n.value, ast.Attribute)
                and n.value.attr == "conn"
                for n in ast.walk(node)
            )
            if touches and not locked:
                offenders.append(node.name)
        self.assertEqual(
            offenders, [],
            "以下 Database 方法直接操作 self.conn 但没有持 _lock（会触发 "
            "sqlite3.InterfaceError）：" + ", ".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
