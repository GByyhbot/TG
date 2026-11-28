# -*- coding: utf-8 -*-
"""批次 3 · M17 回收站分页与增量渲染的护栏。

回收站 7 天内可达数百至上千张，以前 `/admin/trash/list` 一次全量返回、页面一次性
`replaceChildren()` 建出全部 DOM，而且每次 decide 之后还要再全量重建一遍。
现在：接口按 `limit/offset` 翻页，但**顶部统计始终是全表**（否则翻两页「当前 N 张」就变了）；
前端滚动续页 + 保留已加载窗口。
"""
import json
import tempfile
import unittest
from pathlib import Path

from app.db import Database
from app import similar_review as review

TOTAL = 5


class _Server:
    username = "admin"
    password = "test-password"
    csrf_token = "valid-token"

    def session_csrf(self, _credential):
        return self.csrf_token


    def __init__(self, data_dir, db):
        self.data_dir = Path(data_dir)
        self._db = db

    def _auth_blocked(self, _address):
        return False

    def _authorized(self, _header):
        return True

    def _clear_auth_failures(self, _address):
        pass

    def _record_auth_failure(self, _address):
        pass

    def db_callback(self):
        return self._db


def _request(path, method="GET"):
    from starlette.requests import Request

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    return Request(
        {
            "type": "http", "http_version": "1.1", "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"",
            "method": method, "headers": [(b"host", b"test")],
            "client": ("127.0.0.1", 1234), "server": ("test", 80),
        },
        receive,
    )


def _endpoint(router, path, method="GET"):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route missing: {method} {path}")


class TrashPagingStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "collector.db")
        for n in range(1, TOTAL + 1):
            self.db.save_image_and_mark_processed(
                category="test", channel_key="c", channel_title="频道c", message_id=n,
                message_date=None, file_path=f"{n}.jpg", sha256=str(n),
                phash="0000000000000000", dhash=None, width=1, height=1, size_bytes=8)
            (self.root / f"{n}.jpg").write_bytes(b"original")
            review.recycle(self.db, self.root, self.root, n)

    def tearDown(self):
        self.db.close()
        review.close_cached_connections()
        self.tmp.cleanup()

    def test_offset_pages_through_the_list(self):
        first = review.list_items(self.root, "trash", limit=2, offset=0)
        second = review.list_items(self.root, "trash", limit=2, offset=2)
        tail = review.list_items(self.root, "trash", limit=2, offset=4)
        self.assertEqual([len(first), len(second), len(tail)], [2, 2, 1])
        ids = [i["image_id"] for i in first + second + tail]
        self.assertEqual(len(set(ids)), TOTAL, "offset 翻页不能重复或漏条")

    def test_none_limit_still_returns_everything(self):
        # 旧的 limit=None 契约（purge 护栏依赖）加了 offset 参数后不能被改写
        self.assertEqual(len(review.list_items(self.root, "trash", limit=None)), TOTAL)
        self.assertEqual(len(review.list_items(self.root, "trash", limit=None, offset=3)), TOTAL)

    def test_totals_cover_the_whole_table_not_one_page(self):
        total, total_bytes = review.trash_totals(self.root)
        self.assertEqual(total, TOTAL)
        self.assertEqual(total_bytes, 8 * TOTAL)
        self.assertEqual(len(review.list_items(self.root, "trash", limit=2)), 2)

    def test_totals_ignore_expired_rows(self):
        with review.connect(self.root) as con:
            con.execute("UPDATE trash SET state='expired' WHERE image_id=1")
        self.assertEqual(review.trash_totals(self.root)[0], TOTAL - 1)


class TrashRoutePagingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "collector.db")
        for n in range(1, TOTAL + 1):
            self.db.save_image_and_mark_processed(
                category="test", channel_key="c", channel_title="频道c", message_id=n,
                message_date=None, file_path=f"{n}.jpg", sha256=str(n),
                phash="0000000000000000", dhash=None, width=1, height=1, size_bytes=8)
            (self.root / f"{n}.jpg").write_bytes(b"original")
            review.recycle(self.db, self.root, self.root, n)

    def tearDown(self):
        self.db.close()
        review.close_cached_connections()
        self.tmp.cleanup()
        from app import junk_detect
        junk_detect.set_runtime(None, None, None)

    async def _list(self, **params):
        from app import junk_detect
        from app.admin_web import build_admin_router
        junk_detect.set_runtime(None, self.root, self.root)
        router = build_admin_router(_Server(self.root, self.db))
        endpoint = _endpoint(router, "/admin/trash/list", "GET")
        response = await endpoint(_request("/admin/trash/list"), **params)
        return json.loads(response.body.decode("utf-8"))

    async def test_first_page_reports_totals_and_has_more(self):
        data = await self._list(limit=2, offset=0)
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["total"], TOTAL)
        self.assertEqual(data["total_bytes"], 8 * TOTAL)
        self.assertEqual(data["limit"], 2)
        self.assertEqual(data["offset"], 0)
        self.assertTrue(data["has_more"])
        self.assertEqual(data["retain_days"], review.RETAIN_DAYS)
        # 每页仍要带齐渲染卡片需要的行记录
        self.assertEqual(data["items"][0]["image_id_info"]["file_path"], data["items"][0]["file_path"])

    async def test_last_page_stops_claiming_more(self):
        data = await self._list(limit=2, offset=4)
        self.assertEqual(len(data["items"]), 1)
        self.assertFalse(data["has_more"])

    async def test_defaults_page_size_and_zero_offset(self):
        data = await self._list()
        self.assertEqual(data["limit"], review.TRASH_PAGE_SIZE)
        self.assertEqual(data["offset"], 0)
        self.assertEqual(len(data["items"]), TOTAL)
        self.assertFalse(data["has_more"])

    async def test_limits_are_clamped(self):
        huge = await self._list(limit=999999, offset=0)
        self.assertEqual(huge["limit"], 200, "响应体积必须有上限")
        negative = await self._list(limit=-3, offset=-7)
        self.assertEqual(negative["limit"], 1)
        self.assertEqual(negative["offset"], 0)


class TrashPageContractTests(unittest.TestCase):
    """页面侧的增量渲染契约：续页入口 + 屏外卡片不再参与绘制。"""

    def setUp(self):
        static = Path(review.__file__).resolve().parent / "static"
        # Phase 2：页内 <style> 外移 review.css，CSS 契约随合并源检查
        self.html = (static / "trash.html").read_text(encoding="utf-8") + (static / "review.css").read_text(encoding="utf-8")
        static = Path(review.__file__).resolve().parent / "static"
        self.js = (static / "trash.js").read_text(encoding="utf-8")

    def test_sentinel_and_button_exist(self):
        self.assertIn('id="trash-sentinel"', self.html)
        self.assertIn('class="ui-load-more" id="trash-more-box"', self.html)
        self.assertIn('class="ui-load-more-btn" id="trash-more"', self.html)
        self.assertIn('id="trash-more-meta"', self.html)

    def test_observer_with_button_fallback(self):
        self.assertIn("'IntersectionObserver' in window", self.js)
        self.assertIn("observer.observe(el('trash-sentinel'))", self.js)
        self.assertIn("el('trash-more').onclick = loadMore", self.js)
        self.assertIn('<script src="/trash.js', self.html)
        self.assertNotIn('<script>', self.html)

    def test_pages_append_instead_of_rebuilding(self):
        self.assertIn("function appendItems(items)", self.js)
        self.assertIn("const data = await tgFetch(pageQuery(loaded, pageSize)", self.js)
        self.assertIn("if (busy || !hasMore) return;", self.js)
        self.assertIn("pageQuery(0, Math.max(pageSize, loaded))", self.js)

    def test_offscreen_cards_skip_rendering(self):
        self.assertRegex(
            self.html,
            r"article\.trash-item\s*\{[^}]*content-visibility:\s*auto;\s*contain-intrinsic-size:\s*auto 300px;",
        )


if __name__ == "__main__":
    unittest.main()
