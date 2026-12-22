# -*- coding: utf-8 -*-
"""候选镜像门禁的可运行性护栏（批次 4 收尾 · 发布前复核）。

`release.sh` 的 validate 阶段在候选镜像里跑 `python -m unittest discover -s tests -q`，
任何一处 `ModuleNotFoundError` 或 `FileNotFoundError` 都会让整轮发布中断。批次 4-5 踩过的边界：

1. 新写的 `tests/test_web_gzip.py` 顶层 `import httpx`——当时镜像只 pin 了
   `fastapi==0.115.12`（httpx 属于未安装的 `standard` extra），本地装了 httpx 所以全绿，
   镜像里必红。已改用 uvicorn + urllib，与 `test_gallery_http.py` 同口径。
2. `GZipMiddleware` 的「默认跳过图片」前提是 Starlette 1.6 的行为，pin 到的 0.46.1
   `DEFAULT_EXCLUDED_CONTENT_TYPES == ("text/event-stream",)` 且构造参数不接受排除表。
   本模块把 L14 暂缓这件事钉在代码里，防止「顺手加回来」。
3. 批次 5 首次发布：`tests/` 的口径护栏直接读仓库根的 `config.example.yaml` /
   `docker-compose.yml` / `docs/*.md`，而镜像里只有 `/app/app`，validate 也只挂了
   `tests`/`release.py`/`release.sh`——本地 824 项全绿，镜像里 7 个
   `FileNotFoundError`。`StageArtifactTests` 钉住「上传清单 → 挂载 → 镜像里可见」这条链。
   同一处坑有两种写法：`ROOT / 'x'` 和 `os.path.join(ROOT, 'x')`，扫描器必须都认。

本模块只读源码和 pin 文件，不启动服务。
"""
import ast
import importlib.util
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_DIR = os.path.join(ROOT, "tests")
WEBAPI_PY = os.path.join(ROOT, "app", "webapi.py")
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")


def _text(path):
    """读原始字节再解码：换行与编码由文件本身决定，本地和镜像读到同一份内容。"""
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8")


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
    "starlette": "fastapi 带入（requirements 另有显式 pin）",
    "anyio": "starlette 带入",
}


class TestSuiteDependencyTests(unittest.TestCase):
    def mounted_root_modules(self):
        """release.sh 明确挂进 /app 的仓库根 .py 是自家模块，不是第三方包。

        写死名单会在「挂载被删掉」时仍然放行，所以直接从脚本里读挂载式。
        """
        script = _text(os.path.join(ROOT, "release.sh"))
        return {match.group(1).rsplit(".", 1)[0]
                for match in re.finditer(r'-v "\$STAGE/([\w.]+\.py):/app/\1:ro"', script)}

    def test_tests_import_only_image_dependencies(self):
        local = {"app", "tests", "_css"} | self.mounted_root_modules()  # _css：tests/ 内本地助手（纯 stdlib）
        offenders = {}
        for name in sorted(os.listdir(TESTS_DIR)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(TESTS_DIR, name), encoding="utf-8") as fh:
                roots = import_roots(fh.read())
            bad = [r for r in roots if r not in sys.stdlib_module_names
                   and r not in IMAGE_IMPORTS and r not in local]
            if bad:
                offenders[name] = sorted(bad)
        self.assertEqual({}, offenders,
                         "tests/ 引用了候选镜像里不存在的第三方包（requirements.txt 未 pin 也非传递依赖）")

    def test_scanner_catches_an_unpinned_import(self):
        # 反证：扫描器真的能认出 httpx，否则上面的等式可能是空跑
        self.assertIn("httpx", import_roots("import httpx\nfrom httpx import AsyncClient\n"))
        self.assertIn("orjson", import_roots("def f():\n    import orjson\n"))
        # 反证：本地模块名单来自 release.sh 的挂载，不是随手写死的字符串
        self.assertIn("release", self.mounted_root_modules())
        self.assertNotIn("tools", self.mounted_root_modules())


def gzip_wiring(source):
    """AST 里的 GZip 接线（import + 名字引用），注释与 docstring 不计——暂缓理由要写在注释里。"""
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("middleware.gzip"):
            hits.append(f"import {node.module}")
        elif isinstance(node, (ast.Name, ast.Attribute)) and getattr(node, "id", getattr(node, "attr", None)) == "GZipMiddleware":
            hits.append("GZipMiddleware")
    return hits


def starlette_table_reads(source):
    """AST 里对 Starlette 内部排除表的引用（import + 名字），注释与 docstring 不计。

    `gzip_wiring` 只能抓「挂了 GZip 中间件」，抓不到「把白名单抄成
    `DEFAULT_EXCLUDED_CONTENT_TYPES` 的补集」这种更隐蔽的借表——后者同样让行为
    随 pin 版本漂移（§16 的病根），所以判定必须只看自己的名单。
    """
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("middleware.gzip"):
            hits.append("import %s" % node.module)
        elif isinstance(node, (ast.Name, ast.Attribute)) and \
                getattr(node, "id", getattr(node, "attr", None)) == "DEFAULT_EXCLUDED_CONTENT_TYPES":
            hits.append("DEFAULT_EXCLUDED_CONTENT_TYPES")
    return hits


def compress_wiring(source):
    """AST 里 `http_compress.install(...)` 的真实调用（注释不算）。

    不能用正则在源码文本上找——`pass  # http_compress.install(web_app)` 这种
    「把接线注释掉」的改法文本里仍含关键字，正则护栏会照样绿。
    """
    hits = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "install" and \
                isinstance(func.value, ast.Name) and func.value.id == "http_compress":
            hits.append(ast.unparse(node))
    return hits


class GZipDeferralTests(unittest.TestCase):
    """L14 重做后的接线口径：压缩器必须是自写白名单，不是 Starlette 的 GZip。

    批次 4 撤下 `GZipMiddleware` 的根因（§16）：当时镜像 pin `fastapi==0.115.12` →
    starlette 0.46.x，`DEFAULT_EXCLUDED_CONTENT_TYPES` 只有 `text/event-stream`，
    且构造参数不接受排除表 → 图片流会被白烧 CPU。本机 starlette 1.6 有长排除表，
    所以这个差异在本机测不出来。重做改成 `app/http_compress.py` 的 content-type
    白名单，判定只依赖自己的名单，本机与镜像必须同结论。
    """

    def test_webapi_does_not_wire_gzip_middleware(self):
        with open(WEBAPI_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual([], gzip_wiring(src),
                         "Starlette 0.46 只排除 text/event-stream，挂 GZip 会让 1 核容器压缩 JPEG/WebP")

    def test_self_written_middleware_is_the_only_compressor(self):
        """白名单中间件必须真的挂上了，而且判定不从 Starlette 内部表借。"""
        with open(WEBAPI_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(["http_compress.install(web_app)"], compress_wiring(src),
                         "L14 重做后 webapi 里必须仍有真实接线，注释掉等于又退回未启用状态")
        with open(os.path.join(ROOT, "app", "http_compress.py"), encoding="utf-8") as fh:
            compress_src = fh.read()
        self.assertIn("COMPRESSIBLE_PREFIXES", compress_src, "白名单不再是自己维护的")
        self.assertEqual([], starlette_table_reads(compress_src),
                         "判定又挂回 Starlette 的内部排除表：pin 一变行为就跟着变（§16 的病根）")

    def test_deferral_reason_travels_with_the_code(self):
        with open(WEBAPI_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertRegex(src, r"text/event-stream",
                         "L14 撤回的理由必须留在 webapi.py 里，否则下次会被当成漏配补回 GZip")

    def test_scanner_is_not_vacuous(self):
        wired = "from fastapi.middleware.gzip import GZipMiddleware\napp.add_middleware(GZipMiddleware)\n"
        self.assertEqual(2, len(gzip_wiring(wired)), "扫描器抓不到真实接线，等于没护栏")
        borrowed = ("from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES\n"
                    "ALLOW = DEFAULT_EXCLUDED_CONTENT_TYPES\n")
        self.assertEqual(2, len(starlette_table_reads(borrowed)),
                         "借表扫描器抓不到真实引用，等于没护栏")
        # 接线扫描器的反证：注释掉也必须掉，否则「真实调用」这句话是空转
        self.assertEqual([], compress_wiring("pass  # http_compress.install(web_app)\n"))
        self.assertEqual(["http_compress.install(web_app)"],
                         compress_wiring("http_compress.install(web_app)\n"))


class StageArtifactTests(unittest.TestCase):
    """tests/ 读的仓库根工件必须由发布链路送进候选镜像。

    批次 5 首次发布时 validate 只挂了 `tests`/`release.py`/`release.sh`，读
    `config.example.yaml` 的口径护栏在镜像里 `FileNotFoundError`（7 个 error），
    而本地 824 项全绿——`test_processed_prune` 自 M-19 起就在踩同一处。

    注意 `_artifacts_tests_read()` 只统计「当时文件系统里存在」的根文件：在镜像内跑
    时缺失的那个正好看不见，所以这条护栏的价值在于**发布前在本地拦截**；镜像里真缺
    文件时兜底的是门禁本身报出的 FileNotFoundError。
    """

    # release.sh 的 validate 里已单独挂载，不需要出现在通用挂载清单中。
    INDIVIDUALLY_MOUNTED = ("tests", "release.py", "release.sh")
    # 构建阶段已 COPY 进 /app，再挂载会盖掉镜像里的那份。
    BAKED_IN_IMAGE = ("requirements.txt",)

    def _root_joins(self, source):
        """把 `ROOT / 'docs' / 'OPERATIONS.md'`、`os.path.join(ROOT, 'release.sh')`
        这类链式拼接摊平成仓库相对路径；临时目录里的同名文件不算（左端不是仓库根）。"""
        out = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "os.path.join":
                # 两种写法在镜像里同样炸，只认 Path 的 `/` 会漏掉 os.path.join 那一半。
                if node.args and self._is_root_base(ast.unparse(node.args[0])):
                    parts = [a.value for a in node.args[1:]
                             if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                    if parts:
                        out.add("/".join(parts))
                continue
            if not isinstance(node, ast.BinOp):
                continue
            parts, cur = [], node
            while (isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Div)
                   and isinstance(cur.right, ast.Constant) and isinstance(cur.right.value, str)):
                parts.append(cur.right.value)
                cur = cur.left
            if not parts:
                continue
            if self._is_root_base(ast.unparse(cur)):
                out.add("/".join(reversed(parts)))
        return out

    @staticmethod
    def _is_root_base(base):
        return base == "ROOT" or base.endswith(".ROOT") or "__file__" in base

    def _artifacts_tests_read(self):
        found = set()
        for name in sorted(os.listdir(TESTS_DIR)):
            if name.endswith(".py"):
                with open(os.path.join(TESTS_DIR, name), encoding="utf-8") as fh:
                    for rel in self._root_joins(fh.read()):
                        path = os.path.join(ROOT, *rel.split("/"))
                        if os.path.isfile(path) and not rel.startswith(("app/", "tests/")):
                            found.add(rel)
        return found

    def _staged_artifacts(self):
        """release.py 真正上传的仓库根文件——直接跑它的 collect()，不另抄一份清单。

        读常量声明会漏掉「列了但没接进 collect()」这一类改动：stage 里没有该文件，
        镜像门禁照样红，而护栏是绿的。
        """
        spec = importlib.util.spec_from_file_location("tg_release_under_test",
                                                      os.path.join(ROOT, "release.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        staged = {p.relative_to(module.ROOT).as_posix() for p in module.collect()}
        root_files = set(module.ROOT_FILES)
        return staged, root_files

    def _visible_in_candidate(self):
        """stage 里的文件在候选镜像中的可见途径：通用挂载 / 构建时 COPY / validate 单独挂载。

        批次 0 起 stage 里多了子目录工件（frontend/…）。通用挂载循环是 `[ -f ]` + `basename`，
        对子目录工件根本不成立——「名字不在跳过清单里就算可见」会把它们**恒真**判成可见，
        所以子目录必须另有显式途径（Dockerfile 的 COPY、release.sh 的目录挂载或 docs/*.md）。
        """
        script = _text(os.path.join(ROOT, "release.sh"))
        dockerfile = _text(os.path.join(ROOT, "Dockerfile"))
        skipped = re.search(r'case "\$\(basename "\$artifact"\)" in\s+(.*?)\)', script, re.S)
        self.assertIsNotNone(skipped, "release.sh 的通用挂载不再有跳过清单，无法核对")
        blocked = {name.strip() for name in skipped.group(1).split("|")}
        staged, _ = self._staged_artifacts()
        visible, unmounted = set(), set()
        for artifact in sorted(staged):
            name = os.path.basename(artifact)
            if "/" in artifact:
                top = artifact.split("/", 1)[0]
                if '-v "$STAGE/%s:/app/%s' % (top, top) in script:
                    visible.add(artifact)
                elif top == "docs" and name.endswith(".md") and '"$STAGE"/docs/*.md' in script:
                    visible.add(artifact)
                elif "COPY %s /app/%s" % (top, top) in dockerfile:
                    visible.add(artifact)
                else:
                    unmounted.add(artifact)
                continue
            if name not in blocked:
                visible.add(artifact)
            elif "COPY %s /app/%s" % (name, name) in dockerfile:
                visible.add(artifact)
            elif '-v "$STAGE/%s:/app/%s' % (name, name) in script:
                visible.add(artifact)
            else:
                unmounted.add(artifact)
        return visible, unmounted, blocked, script

    def test_every_artifact_a_test_reads_is_staged(self):
        staged, _ = self._staged_artifacts()
        missing = sorted(a for a in self._artifacts_tests_read()
                         if a not in staged and os.path.basename(a) not in self.INDIVIDUALLY_MOUNTED)
        self.assertEqual([], missing,
                         "tests/ 读了候选镜像里不存在的仓库根文件：要么加进 release.py 的上传清单，"
                         "要么把这条护栏改成运行时行为断言")

    def test_every_artifact_a_test_reads_is_visible_in_the_candidate(self):
        """上传了不等于看得见：批次 5 的红点正是「stage 里有、/app 里没有」。"""
        visible, _, _, _ = self._visible_in_candidate()
        invisible = sorted(a for a in self._artifacts_tests_read()
                           if a not in visible and os.path.basename(a) not in self.INDIVIDUALLY_MOUNTED)
        self.assertEqual([], invisible,
                         "tests/ 读的仓库根文件在候选镜像里没有挂载途径，镜像门禁必然 FileNotFoundError")

    def test_no_stage_artifact_is_left_unmounted(self):
        """跳过清单只留「单独挂载」和「已 COPY 进镜像」，其余一律挂进去。"""
        _, unmounted, blocked, script = self._visible_in_candidate()
        self.assertEqual(set(self.INDIVIDUALLY_MOUNTED) - {"tests"},
                         set(blocked) - set(self.BAKED_IN_IMAGE),
                         "release.sh 跳过了一个既没单独挂载、也不在镜像里的 stage 文件")
        self.assertEqual([], sorted(unmounted),
                         "有 stage 工件在候选镜像里读不到：镜像门禁会与本地结果分叉")
        self.assertIn('for artifact in "$STAGE"/*; do', script,
                      "release.sh 不再通用挂载 stage 顶层工件，镜像读不到仓库根文件")
        self.assertIn('"$STAGE"/docs/*.md', script, "release.sh 不再挂载 docs，文档口径护栏会红")

    def test_runtime_credentials_are_never_staged(self):
        staged, _ = self._staged_artifacts()
        for forbidden in ("config.yaml", ".env", ".env.admin", ".env.deploy"):
            self.assertNotIn(forbidden, staged,
                             "%s 是运行时凭据/配置，绝不能进发布 stage" % forbidden)

    def test_scanner_is_not_vacuous(self):
        # 反证：扫描器必须真能认出「读了没上传的根文件」，否则第一条断言恒真。
        hits = self._root_joins("from pathlib import Path\nROOT = Path('.')\n"
                                "x = ROOT / 'IMPROVEMENT_PLAN.md'\n"
                                "y = Path(__file__).parents[1] / 'docs' / 'ARCHITECTURE.md'\n"
                                "z = Path(tmp) / 'config.yaml'\n"
                                "w = os.path.join(ROOT, 'docker-compose.yml')\n"
                                "v = os.path.join(base, 'config.yaml')\n")
        self.assertIn("IMPROVEMENT_PLAN.md", hits)
        self.assertIn("docs/ARCHITECTURE.md", hits)
        self.assertIn("docker-compose.yml", hits, "os.path.join 写法同样会在镜像里 FileNotFoundError")
        self.assertNotIn("config.yaml", hits, "临时目录/非仓库根左端的拼接不该算成仓库根引用")
        self.assertNotIn("IMPROVEMENT_PLAN.md", self._staged_artifacts()[0],
                         "设计文档本就不上传；若哪天要上传，这条得同步改")
        # 可见性判定也不能空转：既没挂载、也没 COPY 的文件必须落进 unmounted。
        visible, _, _, _ = self._visible_in_candidate()
        self.assertIn("config.example.yaml", visible, "通用挂载途径算不出来的话，第一条断言恒真")
        self.assertIn("requirements.txt", visible, "requirements.txt 靠 Dockerfile 的 COPY 才算可见")
        # 子目录工件不能靠「名字不在跳过清单里」蒙混过关：frontend/ 靠 release.sh 的目录挂载，
        # app/ 靠 Dockerfile 的 COPY；判定一旦退回旧写法，下面这两条会同时恒真。
        self.assertIn("frontend/package.json", visible, "frontend/ 的目录挂载没被认出来")
        self.assertIn("app/webapi.py", visible, "app/ 的 COPY 途径没被认出来")
        self.assertIn("docs/OPERATIONS.md", visible, "docs/*.md 挂载没被认出来")


class RequirementPinTests(unittest.TestCase):

    def test_web_stack_pins_include_the_cve_fixes(self):
        """依赖修复下限；压缩由 app.http_compress 负责，不再依赖 Starlette 版本。"""
        with open(REQUIREMENTS, encoding="utf-8-sig") as fh:
            pins = {name.lower(): version for name, version in
                    re.findall(r"^([A-Za-z0-9_.\[\]-]+)==([0-9.]+)", fh.read(), re.M)}
        for name, minimum in (("aiohttp", (3, 14, 5)),
                              ("fastapi", (0, 165, 0)),
                              ("pillow", (13, 0, 0)),
                              ("starlette", (1, 10, 0))):
            self.assertIn(name, pins, f"{name} 必须显式 pin，不能只靠传递依赖")
            version = tuple(int(part) for part in pins[name].split("."))
            self.assertGreaterEqual(version, minimum, f"{name} 低于已修复版本 {minimum}")
        self.assertNotIn("httpx", pins, "httpx 已进 pin，护栏可回到 ASGITransport 口径")


class ReleaseShellHygieneTests(unittest.TestCase):
    """release.sh 的口径：变量得真被用到，GPU 信号要来自探针而不是模型门禁。

    本地全量测不出这类问题——`tests/test_release_flow.py` 只在 posix 跑（镜像里才真跑脚本），
    Windows 上永远跳过（§20 那次发布中断就是这么漏的），所以判定放成纯文本扫描。
    - `MEMORY` 从写进脚本那天起没被引用过，真正生效的是 `VALIDATE_MEM`。
    - `model_check` **刻意不带** `/dev/dri`：2026-11-26 实测 GPU 无缓存 JIT 编译峰值 1953 MiB，
      门禁容器只有 768 MiB，直通设备让两次发布都在同一步 exit 137。「模型门禁绿」不等于
      「核显可用」，这条改由紧跟其后的设备探针留痕。
    """

    SCRIPT = None

    @classmethod
    def setUpClass(cls):
        cls.SCRIPT = _text(os.path.join(ROOT, "release.sh"))

    def model_check_block(self):
        start = self.SCRIPT.index('  # Real models, read-only')
        end = self.SCRIPT.index('  # Online backups are durable')
        return self.SCRIPT[start:end]

    def command_lines(self, marker, block=None):
        """取包含 marker 的那条反斜杠续行命令的全部行（注释与相邻命令不算进来）。"""
        lines = (self.model_check_block() if block is None else block).splitlines()
        hit = next(i for i, line in enumerate(lines) if marker in line)
        start = hit
        while start > 0 and lines[start - 1].rstrip().endswith('\\'):
            start -= 1
        end = hit
        while lines[end].rstrip().endswith('\\'):
            end += 1
        return '\n'.join(lines[start:end + 1])

    def dead_assignments(self, script):
        """大写下划线赋值里，之后从未被 `$X`/`${X}` 引用的那些（注释提一句不算引用）。"""
        body = '\n'.join(line.split('#', 1)[0] for line in script.splitlines())
        names = {m.group(1) for m in re.finditer(r'^\s*([A-Z][A-Z0-9_]*)=', body, re.M)}
        return sorted(name for name in names if not re.search(r'[{$]%s\b' % name, body))

    def test_no_dead_variable_left_in_the_script(self):
        self.assertEqual([], self.dead_assignments(self.SCRIPT),
                         'release.sh 里有赋值后从未被引用的变量（批次 7 之前是 MEMORY）')
        self.assertIn('VALIDATE_MEM', self.SCRIPT,
                      '删死变量时别把真正生效的校验限额一起删了')

    def test_model_gate_stays_cpu_and_the_probe_carries_the_gpu(self):
        gate = self.command_lines('python -m app.model_check')
        self.assertNotIn('--device', gate,
                         'model_check 直通 /dev/dri = 门禁容器 768 MiB 撞上 1953 MiB 的 GPU 无缓存'
                         '编译峰值，实测两次 exit 137；GPU 信号归下面的探针')
        self.assertNotIn('GPU_FLAGS', gate, '同上：flags 只能给探针用')
        self.assertIn('--memory "$VALIDATE_MEM"', gate,
                      '数值验证要受门禁限额约束，放开限额等于把「装不下」这个问题一起藏掉')
        self.assertIn('exit 137', self.model_check_block(),
                      '这条注释是「为什么不在门禁里跑 GPU」的唯一现场依据，别删')

        self.assertIn('if [ -e /dev/dri/renderD128 ]; then', self.SCRIPT,
                      '直通设备必须先探宿主有没有 /dev/dri，否则 docker run 直接报错中断发布')
        self.assertIn('--device /dev/dri/renderD128 --device /dev/dri/card0', self.SCRIPT)
        self.assertIn('--group-add 44 --group-add 105', self.SCRIPT,
                      '镜像已是非 root（O-01），少了 video/render 组就摸不到核显')
        self.assertIn('-e HOME=/tmp', self.SCRIPT,
                      'OpenVINO 要写 $HOME/intel telemetry，只读根下必须指到 tmpfs')
        probe = self.command_lines('available_devices')
        self.assertIn('${GPU_FLAGS[@]+"${GPU_FLAGS[@]}"}', probe,
                      'set -u 下空数组直接展开会炸，必须用 ${A[@]+"${A[@]}"} 写法')
        self.assertIn('echo "model_check devices:', self.SCRIPT,
                      '设备清单要进发布日志，否则又回到「CPU 通过 = 一切正常」')
        self.assertIn('|| GPU_PROBE=', self.SCRIPT,
                      '探针故障不该卡住一次代码发布，但要留下原因')

    def test_release_syncs_frontend_back_to_the_project_dir(self):
        """--switch 成功的源码回写必须包含 frontend/（否则下一轮 collect 拿到旧前端）。

        2026-12-22 前端 Vue 化后发现：release.py::collect() 已把 frontend/ 纳入上传清单，
        但 release.sh 的 cp -a 回写只写了 app/ 与两个根文件 —— 镜像内是新产物，
        $PROJECT_DIR/frontend 却是旧的；下一轮发布 collect 旧源码，构建出旧界面。
        """
        self.assertIn('cp -a "$STAGE/frontend/." "$PROJECT_DIR/frontend/"', self.SCRIPT)
        # 回写只能在 STAGE != PROJECT_DIR 分支里（本地直接对项目目录跑时无需 cp）：
        # 从分支起始行往下数到独立的 `fi` 行，而不是字符串首遇的 'fi'（注释里就有 frontend）。
        lines = self.SCRIPT.splitlines()
        start = next(i for i, l in enumerate(lines) if 'Keep the source checkout consistent' in l)
        end = next(i for i in range(start, len(lines)) if lines[i].strip() == 'fi')
        branch = '\n'.join(lines[start:end])
        self.assertIn('$STAGE/frontend', branch)

    def test_scanner_is_not_vacuous(self):
        sample = ('  MEMORY=$(compose config)\n  FOO=2\n  bar "$FOO"\n  baz ${FOO}x\n'
                  '  # 这里只是提一句 GONE，不算引用\n  GONE=3\n')
        self.assertEqual(['GONE', 'MEMORY'], self.dead_assignments(sample))
        self.assertIn('model_check', self.model_check_block(),
                      '取块逻辑失效的话上面几条断言全是空转')
        # 命令切片要真的只框住一条命令：门禁里不含探针的行，探针里不含门禁的行。
        self.assertNotIn('available_devices', self.command_lines('python -m app.model_check'))
        self.assertNotIn('app.model_check', self.command_lines('available_devices'))
        # 命令切片必须真能框住续行命令本体：否则 `assertNotIn('--device', gate)` 会因为
        # 切片为空而恒真，整条判定退化成空转。
        fake = ('  # Real models, read-only\n'
                '  GPU_FLAGS=(--device /dev/dri/renderD128)\n'
                '  docker run --rm \\\n'
                '    ${GPU_FLAGS[@]+"${GPU_FLAGS[@]}"} "$CANDIDATE" python -m app.model_check\n'
                '  # Online backups are durable\n')
        with_fake = self.command_lines('python -m app.model_check', fake)
        self.assertIn('${GPU_FLAGS[@]', with_fake,
                      '切片没框住续行 = 上面那条 assertNotIn("GPU_FLAGS") 是空转（这才是真正的判点：'
                      '命令里写的是数组展开，字面 `--device` 只出现在定义行）')
        self.assertNotIn('GPU_FLAGS=(--device', with_fake, '数组定义行不属于命令本体')


if __name__ == "__main__":
    unittest.main()
