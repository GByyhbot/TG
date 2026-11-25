# -*- coding: utf-8 -*-
"""候选镜像门禁的可运行性护栏（批次 4 收尾 · 发布前复核）。

`release.sh:65` 在候选镜像里跑 `python -m unittest discover -s tests -q`，任何一处
`ModuleNotFoundError` 都会让整轮发布中断。批次 4 曾两次踩这个边界：

1. 新写的 `tests/test_web_gzip.py` 顶层 `import httpx`——镜像 pin 的是
   `fastapi==0.115.12`（httpx 只在未安装的 `standard` extra 里），本地装了 httpx 所以全绿，
   镜像里必红。已改用 uvicorn + urllib，与 `test_gallery_http.py` 同口径。
2. `GZipMiddleware` 的「默认跳过图片」前提是 Starlette 1.6 的行为，pin 到的 0.46.1
   `DEFAULT_EXCLUDED_CONTENT_TYPES == ("text/event-stream",)` 且构造参数不接受排除表。
   本模块把 L14 暂缓这件事钉在代码里，防止「顺手加回来」。

本模块只读源码和 pin 文件，不启动服务。
"""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_DIR = os.path.join(ROOT, "tests")
WEBAPI_PY = os.path.join(ROOT, "app", "webapi.py")
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")


def import_roots(source):
    """AST 取顶层 import 的根包名（含函数内的 import，因为镜像同样按运行时缺包失败）。"""
    roots = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


# 候选镜像里确实存在的第三方根包：pin 直写，或传递依赖（版本以 requirements.txt 为准）。
IMAGE_IMPORTS = {
    # 直接 pin
    "PIL": "pillow", "aiohttp": "aiohttp", "aiohttp_socks": "aiohttp_socks",
    "fastapi": "fastapi", "onnxruntime": "onnxruntime", "openvino": "openvino",
    "qrcode": "qrcode", "rapidocr": "rapidocr", "redis": "redis",
    "socks": "PySocks", "telethon": "telethon", "tokenizers": "tokenizers",
    "uvicorn": "uvicorn[standard]", "uvloop": "uvloop", "yaml": "PyYAML",
    # 传递依赖：app/ 与 tests/ 直接引用，但没有独立 pin
    "numpy": "onnxruntime / rapidocr 带入",
    "cv2": "rapidocr 带入（opencv-python）",
    "pydantic": "fastapi 带入",
    "starlette": "fastapi 带入（上限 <0.47）",
    "anyio": "starlette 带入",
}


class TestSuiteDependencyTests(unittest.TestCase):
    def test_tests_import_only_image_dependencies(self):
        offenders = {}
        for name in sorted(os.listdir(TESTS_DIR)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(TESTS_DIR, name), encoding="utf-8") as fh:
                roots = import_roots(fh.read())
            bad = [r for r in roots if r not in sys.stdlib_module_names
                   and r not in IMAGE_IMPORTS and r not in ("app", "tests")]
            if bad:
                offenders[name] = sorted(bad)
        self.assertEqual({}, offenders,
                         "tests/ 引用了候选镜像里不存在的第三方包（requirements.txt 未 pin 也非传递依赖）")

    def test_scanner_catches_an_unpinned_import(self):
        # 反证：扫描器真的能认出 httpx，否则上面的等式可能是空跑
        self.assertIn("httpx", import_roots("import httpx\nfrom httpx import AsyncClient\n"))
        self.assertIn("orjson", import_roots("def f():\n    import orjson\n"))


def gzip_wiring(source):
    """AST 里的 GZip 接线（import + 名字引用），注释与 docstring 不计——暂缓理由要写在注释里。"""
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("middleware.gzip"):
            hits.append(f"import {node.module}")
        elif isinstance(node, (ast.Name, ast.Attribute)) and getattr(node, "id", getattr(node, "attr", None)) == "GZipMiddleware":
            hits.append("GZipMiddleware")
    return hits


class GZipDeferralTests(unittest.TestCase):
    """L14 在 pin 升级或自写 content-type 门之前不得挂载。"""

    def test_webapi_does_not_wire_gzip_middleware(self):
        with open(WEBAPI_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual([], gzip_wiring(src),
                         "Starlette 0.46 只排除 text/event-stream，挂 GZip 会让 1 核容器压缩 JPEG/WebP")

    def test_deferral_reason_travels_with_the_code(self):
        with open(WEBAPI_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertRegex(src, r"text/event-stream",
                         "L14 暂缓的理由必须写在 webapi.py 里，否则下次会被当成漏配补回来")

    def test_scanner_is_not_vacuous(self):
        wired = "from fastapi.middleware.gzip import GZipMiddleware\napp.add_middleware(GZipMiddleware)\n"
        self.assertEqual(2, len(gzip_wiring(wired)), "扫描器抓不到真实接线，等于没护栏")


class RequirementPinTests(unittest.TestCase):
    def test_fastapi_pin_still_limits_starlette_below_047(self):
        """本模块的判断前提是镜像装 fastapi 0.115.12；改 pin 时必须重新核对 L14。"""
        with open(REQUIREMENTS, encoding="utf-8-sig") as fh:
            pins = dict(re.findall(r"^([A-Za-z0-9_.\[\]-]+)==([0-9.]+)", fh.read(), re.M))
        self.assertEqual("0.115.12", pins.get("fastapi"),
                         "fastapi pin 变了：请重新核对 starlette 的 GZip 排除表与 L14 决策")
        self.assertNotIn("httpx", pins, "httpx 已进 pin，护栏可回到 ASGITransport 口径")


if __name__ == "__main__":
    unittest.main()
