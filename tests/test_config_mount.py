# -*- coding: utf-8 -*-
"""H-04：配置必须以目录挂载，管理台的原子写才可能成立。

2026-11-26 NAS 实测（IMPROVEMENT_PLAN.md §19）：容器 rootfs 只读 + 单文件挂载
`./config.yaml:/app/config.yaml:rw` 时，`app/admin.py:1819` 的兄弟临时文件
`/app/config.yaml.tmp` 在**创建那一刻**就 `errno=30 Read-only file system`——
原计划担心的 `os.replace` EBUSY/EXDEV 根本没走到。本地开发（Windows、无 bind mount）
看不到，所以只能靠 Compose 口径钉住。

修复形态：`./config:/app/config:rw` + `TG_CONFIG=/app/config/config.yaml`。
本模块断三件事，缺一都会让修复悄悄退化：
1. 挂载口径自洽——目录、`TG_CONFIG`、代码默认值三者指向同一个文件；
2. `app/` 与 `scripts/` 里不再残留第二个写死的旧路径（历史上同一件事有 5 处重复字面量）；
3. 写配置真的是「同目录 tmp + os.replace」，而不是原地写。

只读 stdlib + 仓库内模块，候选镜像门禁可直接跑。
"""
import ast
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"
SCRIPTS_DIR = ROOT / "scripts"
COMPOSE = ROOT / "docker-compose.yml"
RELEASE_SH = ROOT / "release.sh"


def _text(path):
    return path.read_bytes().decode("utf-8")


def compose_config_mount(source):
    """取 `./config:/app/config:rw` 这类配置目录挂载，返回 match 或 None。

    只看目标路径含 config 的那一行：compose 里还有 `./data:/data`（无 mode）和
    `tgbot-token.txt:...:ro`，靠「第一条匹配」会随挂载顺序变化而失真。
    """
    for match in re.finditer(r'^\s*-\s*\./([\w.-]+):(/[\w./-]+):(ro|rw)\s*$', source, re.M):
        if "config" in match.group(2):
            return match
    return None


def compose_tg_config(source):
    m = re.search(r'^\s*TG_CONFIG:\s*(\S+)\s*$', source, re.M)
    return m.group(1) if m else None


class ComposeConfigMountTests(unittest.TestCase):
    def test_config_is_mounted_as_a_directory_read_write(self):
        match = compose_config_mount(_text(COMPOSE))
        self.assertIsNotNone(match, "docker-compose.yml 里没有任何 `./dir:/path:mode` 形式的挂载")
        host, target, mode = match.group(1), match.group(2), match.group(3)
        self.assertEqual("config", host, "配置挂载源目录名变了，同步改文档与迁移步骤")
        self.assertEqual("/app/config", target)
        self.assertEqual("rw", mode, "配置目录必须可写，否则 _write_config 连临时文件都建不出来")

    def test_legacy_single_file_config_mount_is_gone(self):
        script = _text(COMPOSE)
        self.assertNotIn("config.yaml:/app/config.yaml", script,
                         "单文件 bind mount 会让原子替换退回 EROFS/EBUSY，H-04 就是这个坑")

    def test_tg_config_points_inside_the_mounted_directory(self):
        script = _text(COMPOSE)
        target = compose_config_mount(script).group(2)
        value = compose_tg_config(script)
        self.assertIsNotNone(value, "compose 不再显式设置 TG_CONFIG，代码默认值会变成唯一依据")
        self.assertTrue(value.startswith(target + "/"),
                        "TG_CONFIG=%s 不在挂载点 %s 里，容器读到的是只读 rootfs 上的空路径" % (value, target))
        self.assertTrue(value.endswith(".yaml"), value)

    def test_compose_parser_is_not_vacuous(self):
        # 反证：解析器要真能读出口径，否则上面几条恒真。
        legacy = "    environment:\n      TG_CONFIG: /app/config.yaml\n"
        self.assertIsNone(compose_config_mount(legacy), "旧布局不该再被解析成目录挂载")
        self.assertEqual("/app/config.yaml", compose_tg_config(legacy))


class SingleSourceTests(unittest.TestCase):
    """H-04 的根因之一是「同一个路径在 5 个模块各写一遍默认值」，收敛到 common.config_path()。"""

    LEGACY = "/app/config.yaml"

    def string_constants(self, source):
        return {node.value for node in ast.walk(ast.parse(source))
                if isinstance(node, ast.Constant) and isinstance(node.value, str)}

    def test_no_legacy_config_path_literal_left(self):
        offenders = ["%s/%s:%d" % (directory.name, p.name, lineno)
                     for directory in (APP_DIR, SCRIPTS_DIR) for p in sorted(directory.glob("*.py"))
                     for lineno, line in enumerate(p.read_bytes().decode("utf-8").splitlines(), 1)
                     if self.LEGACY in line]
        self.assertEqual([], offenders,
                         "还写着旧的单文件挂载路径，容器按目录挂载后这些读取全部落空"
                         "（scripts/gpu_config_bench.py 就是这样漂到不存在的文件上的）")

    def test_scanner_catches_a_legacy_literal(self):
        # 反证：常量扫描真能认出旧路径，否则上一条等于没断。
        source = 'path = "%s"\n' % self.LEGACY
        self.assertIn(self.LEGACY, self.string_constants(source))
        self.assertNotIn(self.LEGACY, self.string_constants('path = "/app/config/config.yaml"\n'))


class ConfigPathHelperTests(unittest.TestCase):
    def test_default_matches_the_compose_value(self):
        from app.common import DEFAULT_CONFIG_PATH
        self.assertEqual(compose_tg_config(_text(COMPOSE)), DEFAULT_CONFIG_PATH,
                         "代码默认值与 compose 的 TG_CONFIG 分叉：容器不带环境变量运行时会读错文件")

    def test_env_is_read_on_every_call(self):
        """热更新与测试都在 import 之后改环境变量，模块级常量会把旧值冻住。"""
        from app.common import config_path
        with tempfile.TemporaryDirectory() as temp:
            first, second = Path(temp) / "a.yaml", Path(temp) / "b.yaml"
            with patch.dict(os.environ, TG_CONFIG=str(first)):
                self.assertEqual(first, config_path())
                with patch.dict(os.environ, TG_CONFIG=str(second)):
                    self.assertEqual(second, config_path())

    def test_default_applies_without_env(self):
        from app.common import DEFAULT_CONFIG_PATH, config_path
        with patch.dict(os.environ, clear=True):
            os.environ.pop("TG_CONFIG", None)
            self.assertEqual(Path(DEFAULT_CONFIG_PATH), config_path())


class AtomicWriteTests(unittest.TestCase):
    """`_write_config` 必须走「同目录临时文件 + os.replace」，这是目录挂载存在的唯一理由。"""

    def _server(self, config_file, data_dir):
        from app.admin import AdminServer
        return AdminServer({}, config_file, data_dir, None, None)

    def test_write_replaces_in_place_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / "data"
            config_dir = data / "config"          # 容器里的 /app/config
            config_dir.mkdir(parents=True)
            config_file = config_dir / "config.yaml"
            config_file.write_text("runtime: {auto_prune_channels: false}\n", encoding="utf-8")
            server = self._server(config_file, data)
            stale = config_file.with_suffix(".yaml.tmp")
            stale.write_text("half-written-garbage", encoding="utf-8")
            server._write_config("runtime: {auto_prune_channels: true}\n")
            self.assertEqual("runtime: {auto_prune_channels: true}\n",
                             config_file.read_text(encoding="utf-8"))
            self.assertFalse(stale.exists(),
                             "残留的 .yaml.tmp 说明这次写没走 os.replace（原地写会把半截内容暴露给读取方）")

    def test_temp_file_lands_inside_the_mounted_directory(self):
        """兄弟临时文件若落到别处（如 /app 或 data 根），跨文件系统会让 os.replace 报 EXDEV。"""
        source = _text(APP_DIR / "admin.py")
        body = next(node for node in ast.walk(ast.parse(source))
                    if isinstance(node, ast.FunctionDef) and node.name == "_write_config")
        calls = [ast.unparse(node) for node in ast.walk(body)
                 if isinstance(node, (ast.Assign, ast.Call))]
        self.assertTrue(any("with_suffix" in c for c in calls),
                        "_write_config 不再由 config_path 推导兄弟临时文件，目录挂载的前提消失")
        self.assertTrue(any("os.replace" in c for c in calls), "_write_config 失去了原子替换")

    def test_scanner_catches_an_in_place_write(self):
        # 反证：改成原地写的实现必须被上一条抓到。
        source = ("class X:\n    def _write_config(self, s):\n"
                  "        with open(self.config_path, 'w') as f:\n            f.write(s)\n")
        body = next(node for node in ast.walk(ast.parse(source))
                    if isinstance(node, ast.FunctionDef) and node.name == "_write_config")
        calls = [ast.unparse(node) for node in ast.walk(body)]
        self.assertFalse(any("os.replace" in c for c in calls))


class ReleaseValidateTests(unittest.TestCase):
    """发布校验要在两种布局之间选对文件，且缺失时明确失败。

    挂载源不存在时 Docker 会建一个**空目录**挂到 `/tmp/config.yaml`，报错只体现为
    一句 `IsADirectoryError`——排查方向会被完全带偏，所以先 `[ -f ]` 判掉。
    """

    def script(self):
        return _text(RELEASE_SH)

    def test_config_file_is_resolved_with_a_hard_failure(self):
        script = self.script()
        self.assertIn('CONFIG_FILE="$PROJECT_DIR/config/config.yaml"', script,
                      "release.sh 不再按新布局找配置")
        self.assertIn('CONFIG_FILE="$PROJECT_DIR/config.yaml"', script,
                      "存量安装还没迁移时会回退旧布局，去掉这行会让发布直接中断")
        self.assertRegex(script, r'\[ -f "\$CONFIG_FILE" \].*exit 1',
                         "配置缺失必须硬失败，不能留给 Docker 建空目录")

    def test_config_is_mounted_read_only_into_validate(self):
        script = self.script()
        self.assertIn('-v "$CONFIG_FILE:/tmp/config.yaml:ro"', script)
        self.assertEqual(0, script.count('$PROJECT_DIR/config.yaml:/tmp'),
                         "还有一处直接挂 $PROJECT_DIR/config.yaml，迁移后会指向不存在的路径")

    def test_resolver_is_not_vacuous(self):
        # 反证：迁移前的 release.sh（无 CONFIG_FILE 变量）必须被上面抓到。
        old = 'docker run -v "$PROJECT_DIR/config.yaml:/tmp/config.yaml:ro" img\n'
        self.assertNotIn('CONFIG_FILE="$PROJECT_DIR/config/config.yaml"', old)
        self.assertEqual(1, old.count('$PROJECT_DIR/config.yaml:/tmp'))


if __name__ == "__main__":
    unittest.main()
