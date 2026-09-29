"""webapi 写接口 Pydantic 入参模型 + 统一校验错误契约（400 + detail 字符串）。"""
import asyncio
import json
import unittest

from pydantic import ValidationError

from app import webapi
from app.webapi import FavoriteIn, TagsIn, DeleteIn


class FavoriteModelTests(unittest.TestCase):
    def test_valid_and_lax_coercion(self):
        self.assertEqual((FavoriteIn(id=1).id, FavoriteIn(id=1).favorite), (1, 1))
        m = FavoriteIn(id="12", favorite=0)  # 数字字符串 lax 转换，兼容旧前端
        self.assertEqual(m.id, 12)
        self.assertEqual(m.favorite, 0)

    def test_reject_bad(self):
        with self.assertRaises(ValidationError):
            FavoriteIn(id="abc")
        with self.assertRaises(ValidationError):
            FavoriteIn(id=1, favorite=5)   # 越界
        with self.assertRaises(ValidationError):
            FavoriteIn(id=1, favorite=-1)
        with self.assertRaises(ValidationError):
            FavoriteIn()                   # 缺 id


class TagsModelTests(unittest.TestCase):
    def test_defaults(self):
        m = TagsIn(id=1)
        self.assertEqual(m.tags, "")
        self.assertEqual(m.mode, "add")

    def test_explicit(self):
        m = TagsIn(id=1, tags="黑丝,白丝", mode="remove")
        self.assertEqual(m.tags, "黑丝,白丝")
        self.assertEqual(m.mode, "remove")

    def test_overlong_tags_rejected(self):
        with self.assertRaises(ValidationError):
            TagsIn(id=1, tags="x" * 2001)


class DeleteModelTests(unittest.TestCase):
    def test_dedup_keep_order_and_coerce(self):
        m = DeleteIn(ids=[1, 1, 2, "3"])
        self.assertEqual(m.ids, [1, 2, 3])

    def test_empty_ok(self):
        self.assertEqual(DeleteIn().ids, [])
        self.assertEqual(DeleteIn(ids=[]).ids, [])

    def test_cap_200(self):
        DeleteIn(ids=list(range(200)))
        with self.assertRaises(ValidationError):
            DeleteIn(ids=list(range(201)))


class ValidationHandlerTests(unittest.TestCase):
    @staticmethod
    def _run(coro):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    def test_error_becomes_400_string_detail(self):
        class FakeExc:
            def errors(self):
                return [{"loc": ["body", "id"], "msg": "Field required", "type": "missing"}]

        resp = self._run(webapi._on_validation_error(None, FakeExc()))
        self.assertEqual(resp.status_code, 400)
        body = json.loads(resp.body)
        self.assertIsInstance(body["detail"], str)   # 前端 d.detail 文本契约
        self.assertIn("id", body["detail"])

    def test_empty_errors_fallback(self):
        class FakeExc:
            def errors(self):
                return []

        resp = self._run(webapi._on_validation_error(None, FakeExc()))
        self.assertEqual(resp.status_code, 400)
        self.assertIsInstance(json.loads(resp.body)["detail"], str)


if __name__ == "__main__":
    unittest.main()
