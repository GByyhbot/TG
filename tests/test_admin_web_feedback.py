import asyncio
import unittest
from pathlib import Path


class _Server:
    username = "admin"
    password = "test-password"
    csrf_token = "valid-token"

    def session_csrf(self, _credential):
        return self.csrf_token

    def _auth_blocked(self, _address):
        return False

    def _authorized(self, _header):
        return True

    def _clear_auth_failures(self, _address):
        pass

    def _record_auth_failure(self, _address):
        pass

    def _load_channels(self):
        return []

    def _backup_names(self):
        return []

    def _status(self):
        return {}


def _request(path, method="GET", query="", body=b""):
    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "method": method,
            "headers": [(b"host", b"test"), (b"authorization", b"Basic ignored")],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        },
        receive,
    )


def _endpoint(router, path, method):
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route missing: {method} {path}")


class AdminFeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.admin_web import build_admin_router

        self.router = build_admin_router(_Server())

    async def test_saved_categories_show_success_on_original_page(self):
        """批次 2：页面壳不再承载提示文案（Vue 前端用 notify.ok 渲染），
        GET 只回已登录应用壳；「保存成功」文案在前端 CategoriesPage.vue 的 doSave 里。"""
        endpoint = _endpoint(self.router, "/admin/categories", "GET")
        result = endpoint(_request("/admin/categories", query="saved=1"))
        response = await result if asyncio.iscoroutine(result) else result
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-auth="session"', response.body.decode("utf-8"))
        page = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "pages" / "admin"
                / "CategoriesPage.vue").read_text(encoding="utf-8")
        self.assertIn("notify.ok(res.message || '配置已保存并应用。')", page)

    async def test_ai_validation_form_error_returns_to_validation_section(self):
        endpoint = _endpoint(self.router, "/admin/ai-classify/validation/generate", "POST")
        response = await endpoint(_request(
            "/admin/ai-classify/validation/generate",
            method="POST",
            body=b"csrf=expired",
        ))
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].startswith("/admin/ai-classify?error="))
        self.assertTrue(response.headers["location"].endswith("#ai-validation"))

    async def test_junk_form_error_returns_to_junk_page(self):
        endpoint = _endpoint(self.router, "/admin/junk/scan", "POST")
        response = await endpoint(_request(
            "/admin/junk/scan",
            method="POST",
            body=b"csrf=expired",
        ))
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["location"].startswith("/admin/junk?error="))


if __name__ == "__main__":
    unittest.main()
