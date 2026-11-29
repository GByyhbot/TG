# -*- coding: utf-8 -*-
"""Phase 1（REFACTOR_AND_GPU_PLAN §3.5）：运行期 GPU 调用链路的行为守卫。

六组验收点：
  1. 单模型编译失败只冷却自己，不连坐其它模型（原单桶 _GPU_STATE 的核心缺陷）；
  2. 设备级失败重置 _OV_CORE，冷却到期后重建全新 Core 并恢复 GPU 会话；
  3. NEO_CACHE_DIR 不可写时进程内降级 /tmp，缓存问题不升级成 GPU 故障；
  4. backend_info() 旧四键 100% 兼容 + 新诊断字段齐全；
  5. nude_detect 推理异常产生 warning 日志而非静默吞错；
  6. POST /admin/gpu/retry 的 401 / 403 / 200 语义。

openvino 在本地 Windows venv 与候选镜像门禁（纯 CPU，无 GPU 设备）里都可能缺席，
所以全部用注入 sys.modules 的假 openvino 驱动，不用真硬件。
"""
import asyncio
import base64
import os
import secrets
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from app import model_runtime
from app import nude_detect

PASSWORD = "gpu-retry-test-password"
# _fresh_state 会把 _ort_cpu_session patch 成哨兵；登记测试用真实实现，先在导入期捕获。
_REAL_ORT_CPU_SESSION = model_runtime._ort_cpu_session
CREDENTIAL = "Basic " + base64.b64encode(("admin:%s" % PASSWORD).encode()).decode("ascii")


def _fresh_state():
    """给每个用例一套隔离的模块级状态（原字典被既有测试以四键 patch，这里照抄口径）。"""
    return [
        patch.object(model_runtime, "_GPU_STATE",
                     {"cooldown_until": 0.0, "last_error": "", "fallback_count": 0,
                      "last_fallback_at": ""}),
        patch.object(model_runtime, "_MODEL_COOLDOWN", {}),
        patch.object(model_runtime, "_OV_CORE", None),
        patch.object(model_runtime, "_CACHE_PREPARED", {"done": False}),
        patch.object(model_runtime, "_inference_device", lambda: "auto"),
        patch.object(model_runtime, "_ort_cpu_session", lambda path: ("ort-cpu-sentinel", path)),
    ]


class _FakeCompiled:
    """OVSession 只要求可调用对象；本测试不跑推理，object() 即可。"""


# 假硬件的共享配置：每个 ov.Core() 都构造全新的 _FakeCore 并登记到 instances，
# 这样「冷却到期后重建全新 Core」的断言才有意义。
_CORE_CONFIG = {"available": ["CPU", "GPU"], "fail_models": set()}


class _FakeCore:
    instances = []

    def __init__(self):
        type(self).instances.append(self)
        self.available_devices = list(_CORE_CONFIG["available"])
        self.fail_models = set(_CORE_CONFIG["fail_models"])

    def get_property(self, device, prop):
        return "Intel(R) UHD Graphics (Fake)"

    def compile_model(self, path, device, props=None):
        if os.path.basename(str(path)) in self.fail_models:
            raise RuntimeError("模拟编译失败: %s" % path)
        return _FakeCompiled()


def _install_fake_openvino():
    module = types.ModuleType("openvino")
    module.Core = _FakeCore
    patcher = patch.dict(sys.modules, {"openvino": module})
    patcher.start()
    return patcher


def _reset_fake_hardware(available=("CPU", "GPU"), fail_models=()):
    _CORE_CONFIG["available"] = list(available)
    _CORE_CONFIG["fail_models"] = set(fail_models)
    _FakeCore.instances.clear()


class ModelIsolationTests(unittest.TestCase):
    """验收点 1：单模型失败不连坐。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        _reset_fake_hardware(fail_models={"cn_clip_text.onnx"})
        self.addCleanup(_install_fake_openvino().stop)
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_single_model_failure_cools_only_itself(self):
        first = model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        self.assertEqual(("ort-cpu-sentinel", "/data/model/cn_clip_text.onnx"), first)
        self.assertIn("cn_clip_text.onnx", model_runtime._MODEL_COOLDOWN)
        self.assertEqual(1, model_runtime.backend_info()["fallback_count"])

        # 同一进程、同一设备：另一个模型不受连坐，直接拿到 GPU 会话。
        second = model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        self.assertIsInstance(second, model_runtime.OVSession)
        self.assertEqual("ov-gpu", model_runtime.backend_info()["backend"])
        # 复审 P1 修复：成功也登记（cooldown_until=0），models 诊断不再恒为空
        visual_state = model_runtime._MODEL_COOLDOWN["cn_clip_visual.onnx"]
        self.assertEqual("ov-gpu", visual_state["backend"])
        self.assertEqual(0.0, visual_state["cooldown_until"])
        self.assertEqual("cn_clip_text.onnx", model_runtime.backend_info()["last_error_model"])

    def test_cooldown_remaining_is_reported_per_model(self):
        model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        info = model_runtime.backend_info()
        self.assertIn("cn_clip_text.onnx", info["models"])
        self.assertGreaterEqual(info["models"]["cn_clip_text.onnx"]["cooldown_remaining"],
                                model_runtime.GPU_COOLDOWN_SECONDS - 5)
        self.assertEqual("ort-cpu", info["models"]["cn_clip_text.onnx"]["backend"])

    def test_model_cooldown_blocks_only_that_model(self):
        model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        # 冷却期内：该模型直接走 CPU，不再尝试编译；visual 依旧 GPU。
        again = model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        self.assertEqual(("ort-cpu-sentinel", "/data/model/cn_clip_text.onnx"), again)
        self.assertIsInstance(model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx"),
                              model_runtime.OVSession)


class BackendRegistrationTests(unittest.TestCase):
    """复审 P1：GPU 成功与 CPU 回退都必须登记进 models 诊断。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        _reset_fake_hardware()
        self.addCleanup(_install_fake_openvino().stop)
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_gpu_success_reports_model_with_ov_gpu_backend(self):
        model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        info = model_runtime.backend_info()
        self.assertIn("cn_clip_visual.onnx", info["models"])
        self.assertEqual("ov-gpu", info["models"]["cn_clip_visual.onnx"]["backend"])
        self.assertEqual(0, info["models"]["cn_clip_visual.onnx"]["cooldown_remaining"])
        self.assertTrue(info["gpu_available"], "GPU 编译成功后 devices/gpu_available 必须如实更新")

    def test_cpu_fallback_registers_ort_cpu_backend(self):
        """GPU 失败回退 CPU 后，该模型的 models 条目是 ort-cpu（冷却结束后仍保留登记）。"""
        import types
        _CORE_CONFIG["fail_models"] = {"cn_clip_text.onnx"}
        fake_ort = types.ModuleType("onnxruntime")

        class _FakeSessionOptions:
            intra_op_num_threads = 0
            inter_op_num_threads = 0

            def add_session_config_entry(self, key, value):
                pass

        fake_ort.SessionOptions = _FakeSessionOptions
        fake_ort.InferenceSession = lambda path, sess_options=None, providers=None: object()
        with patch.dict(sys.modules, {"onnxruntime": fake_ort}):
            # 强制 CPU 路径并恢复真实 _ort_cpu_session（_fresh_state 把它换成了哨兵）
            with patch.object(model_runtime, "_ort_cpu_session", _REAL_ORT_CPU_SESSION), \
                 patch.object(model_runtime, "_inference_device", lambda: "cpu"):
                model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        info = model_runtime.backend_info()
        self.assertEqual("ort-cpu", info["models"]["cn_clip_text.onnx"]["backend"])

    def test_excluded_model_does_not_flip_global_summary(self):
        """靛夜 2.0 R1.1：CLIP 走 GPU 后再加载被排除的 320n，全局汇总必须保持 ov-gpu。"""
        import types
        fake_ort = types.ModuleType("onnxruntime")

        class _FakeSessionOptions:
            intra_op_num_threads = 0
            inter_op_num_threads = 0

            def add_session_config_entry(self, key, value):
                pass

        fake_ort.SessionOptions = _FakeSessionOptions
        fake_ort.InferenceSession = lambda path, sess_options=None, providers=None: object()
        with patch.dict(sys.modules, {"onnxruntime": fake_ort}):
            with patch.object(model_runtime, "_ort_cpu_session", _REAL_ORT_CPU_SESSION),                  patch.object(model_runtime, "_inference_device", lambda: "auto"):
                self.assertIsInstance(
                    model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx"),
                    model_runtime.OVSession)
                model_runtime.create_cpu_session("/data/model/320n.onnx")
        info = model_runtime.backend_info()
        self.assertEqual("ov-gpu", info["backend"], "加载排除模型不得把全局汇总拽成 CPU")
        self.assertEqual("ov-gpu", info["models"]["cn_clip_visual.onnx"]["backend"])
        self.assertEqual("ort-cpu", info["models"]["320n.onnx"]["backend"])

    def test_cooling_entry_is_not_overwritten_by_cpu_registration(self):
        """冷却中的失败条目不得被 CPU 登记覆盖（冷却期与错误信息要保留）。"""
        import types
        _CORE_CONFIG["fail_models"] = {"cn_clip_text.onnx"}
        fake_ort = types.ModuleType("onnxruntime")

        class _FakeSessionOptions:
            intra_op_num_threads = 0
            inter_op_num_threads = 0

            def add_session_config_entry(self, key, value):
                pass

        fake_ort.SessionOptions = _FakeSessionOptions
        fake_ort.InferenceSession = lambda path, sess_options=None, providers=None: object()
        with patch.dict(sys.modules, {"onnxruntime": fake_ort}):
            with patch.object(model_runtime, "_ort_cpu_session", _REAL_ORT_CPU_SESSION), \
                 patch.object(model_runtime, "_inference_device", lambda: "auto"):
                model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx")
        state = model_runtime._MODEL_COOLDOWN["cn_clip_text.onnx"]
        self.assertGreater(state["cooldown_until"], 0.0, "冷却截止被 CPU 登记清掉了")
        self.assertIn("模拟编译失败", state["last_error"])
        self.assertEqual("ort-cpu", state["backend"])


class GpuExclusionTests(unittest.TestCase):
    """§6.1 采样发现（2026-11-28 fnOS）：320n 动态形状模型在 OpenVINO GPU run 期
    必炸（"to_shape was called on a dynamic shape"），且崩溃不经过会话创建路径、
    冷却机制兜不住。排除名单让它固定走 onnxruntime CPU 回退。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        _reset_fake_hardware()  # GPU 健康、无失败名单——排除必须独立于冷却生效
        self.addCleanup(_install_fake_openvino().stop)
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_excluded_model_never_touches_gpu(self):
        sess = model_runtime.create_cpu_session("/data/model/320n.onnx")
        self.assertEqual(("ort-cpu-sentinel", "/data/model/320n.onnx"), sess)
        self.assertEqual([], _FakeCore.instances, "被排除的模型不应触发任何 GPU 会话创建")

    def test_exclusion_does_not_affect_other_models(self):
        self.assertIsInstance(
            model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx"),
            model_runtime.OVSession)
        self.assertEqual("ov-gpu", model_runtime.backend_info()["backend"])


class DeviceFailureTests(unittest.TestCase):
    """验收点 2：设备级失败重置 Core，冷却到期重建恢复。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        _reset_fake_hardware()
        self.addCleanup(_install_fake_openvino().stop)
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_no_gpu_device_cools_everything_and_resets_core(self):
        _reset_fake_hardware(available=["CPU"])
        session = model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        self.assertEqual(("ort-cpu-sentinel", "/data/model/cn_clip_visual.onnx"), session)
        self.assertIsNone(model_runtime._OV_CORE, "设备级失败必须重置 _OV_CORE")
        self.assertGreater(model_runtime._GPU_STATE["cooldown_until"], 0.0)
        # 设备级冷却期内，任何模型都不再尝试 Core 构造。
        self.assertEqual(
            ("ort-cpu-sentinel", "/data/model/cn_clip_text.onnx"),
            model_runtime.create_cpu_session("/data/model/cn_clip_text.onnx"))
        self.assertEqual(1, len(_FakeCore.instances))

    def test_core_rebuilt_and_recovers_after_cooldown(self):
        _reset_fake_hardware(available=["CPU"])
        model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        # 冷却到期（cooldown_until 归 0）+ 设备恢复 GPU。
        model_runtime._GPU_STATE["cooldown_until"] = 0.0
        _reset_fake_hardware(available=["CPU", "GPU"])
        session = model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        self.assertIsInstance(session, model_runtime.OVSession)
        self.assertEqual(1, len(_FakeCore.instances), "冷却到期后必须重建全新 Core")
        self.assertEqual("ov-gpu", model_runtime.backend_info()["backend"])
        self.assertEqual(0.0, model_runtime._GPU_STATE["cooldown_until"])

    def test_openvino_import_failure_is_device_level(self):
        with patch.dict(sys.modules, {"openvino": None}):
            session = model_runtime.create_cpu_session("/data/model/cn_clip_visual.onnx")
        self.assertEqual(("ort-cpu-sentinel", "/data/model/cn_clip_visual.onnx"), session)
        self.assertIn("openvino 导入失败", model_runtime.backend_info()["last_error"])
        self.assertIsNone(model_runtime._OV_CORE)


class NeoCacheFallbackTests(unittest.TestCase):
    """验收点 3：缓存目录不可写 → 进程内降级 /tmp，绝不抛异常。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # 「不可写目录」的构造方式：目标路径的父级是一个文件，makedirs 必然 NotADirectoryError。
        blocker = Path(self.temp.name) / "blocked"
        blocker.write_text("not a dir", encoding="utf-8")
        self.blocked_neo = str(blocker / "neo")
        self.blocked_xdg = str(blocker / "xdg")

    def test_unwritable_neo_cache_degrades_to_tmp_without_raising(self):
        env = patch.dict(os.environ, {
            "TG_DATA_DIR": self.temp.name,
            "NEO_CACHE_DIR": self.blocked_neo,
            "XDG_CACHE_HOME": self.blocked_xdg,
        })
        env.start()
        self.addCleanup(env.stop)
        model_runtime._CACHE_PREPARED["done"] = False
        model_runtime._prepare_neo_cache()  # 不抛异常即达标
        self.assertEqual("/tmp/ov_neo_cache", os.environ["NEO_CACHE_DIR"])
        self.assertEqual("/tmp/ov_xdg_cache", os.environ["XDG_CACHE_HOME"])

    def test_writable_targets_are_kept_untouched(self):
        env = patch.dict(os.environ, {
            "TG_DATA_DIR": self.temp.name,
            "NEO_CACHE_DIR": self.temp.name + "/ov_cache/neo",
            "XDG_CACHE_HOME": self.temp.name + "/ov_cache/xdg",
        })
        env.start()
        self.addCleanup(env.stop)
        model_runtime._CACHE_PREPARED["done"] = False
        model_runtime._prepare_neo_cache()
        self.assertEqual(self.temp.name + "/ov_cache/neo", os.environ["NEO_CACHE_DIR"])
        self.assertEqual(self.temp.name + "/ov_cache/xdg", os.environ["XDG_CACHE_HOME"])
        self.assertTrue((Path(self.temp.name) / "ov_cache" / "neo").is_dir())
        self.assertTrue((Path(self.temp.name) / "ov_cache" / "xdg").is_dir())

    def test_default_targets_derive_from_data_dir(self):
        env = patch.dict(os.environ, {"TG_DATA_DIR": self.temp.name})
        env.start()
        self.addCleanup(env.stop)
        for leftover in ("NEO_CACHE_DIR", "XDG_CACHE_HOME"):
            os.environ.pop(leftover, None)
        model_runtime._CACHE_PREPARED["done"] = False
        model_runtime._prepare_neo_cache()
        expected_neo = os.path.join(self.temp.name, "ov_cache", "neo")
        expected_xdg = os.path.join(self.temp.name, "ov_cache", "xdg")
        self.assertEqual(expected_neo, os.environ["NEO_CACHE_DIR"])
        self.assertEqual(expected_xdg, os.environ["XDG_CACHE_HOME"])


class BackendInfoCompatTests(unittest.TestCase):
    """验收点 4：旧四键兼容 + 新诊断字段。"""

    def setUp(self):
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_old_keys_and_new_fields_coexist(self):
        model_runtime._GPU_STATE["fallback_count"] = 3
        model_runtime._GPU_STATE["last_fallback_at"] = "2026-11-28 10:00:00"
        model_runtime._MODEL_COOLDOWN["320n.onnx"] = {
            "cooldown_until": model_runtime.time.monotonic() + 600,
            "last_error": "编译失败", "backend": "ort-cpu",
        }
        info = model_runtime.backend_info()
        for key in ("backend", "path", "fallback_count", "last_fallback_at"):
            self.assertIn(key, info, "旧口径键 %s 不允许消失" % key)
        self.assertEqual(3, info["fallback_count"])
        for key in ("configured_device", "available_devices", "gpu_available", "gpu_name",
                    "last_error", "last_error_model", "cooldown_remaining", "models"):
            self.assertIn(key, info, "缺少 Phase 1 诊断字段 %s" % key)
        self.assertEqual("auto", info["configured_device"])
        self.assertGreaterEqual(info["cooldown_remaining"], 599)
        self.assertEqual("编译失败", info["models"]["320n.onnx"]["last_error"])

    def test_reset_clears_everything_and_reprobes(self):
        model_runtime._MODEL_COOLDOWN["320n.onnx"] = {
            "cooldown_until": model_runtime.time.monotonic() + 600,
            "last_error": "x", "backend": "ort-cpu",
        }
        model_runtime._GPU_STATE["cooldown_until"] = 123.0
        model_runtime._GPU_STATE["last_error"] = "x"
        info = model_runtime.reset_gpu_cooldown()
        self.assertEqual({}, model_runtime._MODEL_COOLDOWN)
        self.assertEqual(0.0, model_runtime._GPU_STATE["cooldown_until"])
        # 重探会如实反映本机硬件：有 openvino+GPU 时 gpu_available=True 且无错误；
        # 本机（Windows 无 openvino）时 gpu_available=False 且 last_error 记录导入失败。
        if info["gpu_available"]:
            self.assertEqual("", info["last_error"])
        else:
            self.assertNotEqual("", info["last_error"])
            self.assertEqual([], info["available_devices"])


class ProbeTests(unittest.TestCase):
    """probe_gpu_status 的异常路径：last_error 落账 + _OV_CORE 重置。"""

    def setUp(self):
        for stop in _fresh_state():
            stop.start()
            self.addCleanup(stop.stop)

    def test_missing_openvino_reports_error_without_raising(self):
        with patch.dict(sys.modules, {"openvino": None}):
            info = model_runtime.probe_gpu_status(force=True)
        self.assertFalse(info["gpu_available"])
        self.assertEqual([], info["available_devices"])
        self.assertIn("ModuleNotFoundError", info["last_error"])
        self.assertIsNone(model_runtime._OV_CORE)

    def test_probe_reports_devices_and_name(self):
        self.addCleanup(_install_fake_openvino().stop)
        info = model_runtime.probe_gpu_status(force=True)
        self.assertTrue(info["gpu_available"])
        self.assertEqual(["CPU", "GPU"], info["available_devices"])
        self.assertEqual("Intel(R) UHD Graphics (Fake)", info["gpu_name"])
        self.assertIn("probed_at", model_runtime._GPU_STATE)


class NudeDetectLoggingTests(unittest.TestCase):
    """验收点 5：推理异常必须留 warning，不再静默。"""

    def test_detect_failure_logs_warning_and_returns_empty(self):
        def _boom(model_path):
            raise RuntimeError("模拟会话失效")
        with patch.object(nude_detect, "_get_session", _boom):
            with self.assertLogs("nude_detect", level="WARNING") as captured:
                result = nude_detect._detect_nude("whatever.jpg", "/data/model/320n.onnx", 0.05)
        self.assertEqual({}, result)
        self.assertTrue(any("NudeNet 推理失败" in line for line in captured.output),
                        captured.output)


class GpuRetryRouteTests(unittest.TestCase):
    """验收点 6：POST /admin/gpu/retry 的 401 / 403 / 200。"""

    class Stub:
        from app.admin import AdminServer as _AdminServer

        username = "admin"
        password = PASSWORD
        session_csrf = _AdminServer.session_csrf

        def __init__(self):
            self.csrf_seed = secrets.token_urlsafe(32)

        def _auth_blocked(self, _address):
            return False

        def _authorized(self, header):
            return bool(header)  # 空 Basic 头必须按未登录处理，与真实实现一致

        def _clear_auth_failures(self, _address):
            pass

        def _record_auth_failure(self, _address):
            pass

    def setUp(self):
        patcher = patch.dict(os.environ, {"TG_ADMIN_PASSWORD": PASSWORD})
        patcher.start()
        self.addCleanup(patcher.stop)
        from app.admin_web import build_admin_router
        self.server = self.Stub()
        self.router = build_admin_router(self.server)
        self.endpoint = None
        for route in self.router.routes:
            if route.path == "/admin/gpu/retry" and "POST" in route.methods:
                self.endpoint = route.endpoint
                break
        if self.endpoint is None:
            raise AssertionError("POST /admin/gpu/retry 路由缺失")

    def _request(self, headers=None, body=b""):
        from starlette.requests import Request
        delivered = False

        async def receive():
            nonlocal delivered
            if delivered:
                return {"type": "http.request", "body": b"", "more_body": False}
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        merged = {"content-type": "application/x-www-form-urlencoded"}
        merged.update(headers or {})
        return Request({
            "type": "http", "http_version": "1.1", "method": "POST",
            "path": "/admin/gpu/retry", "raw_path": b"/admin/gpu/retry",
            "root_path": "", "scheme": "http", "query_string": b"",
            "headers": [(k.lower().encode("latin-1"), str(v).encode("latin-1"))
                        for k, v in merged.items()],
            "server": ("testserver", 80), "client": ("127.0.0.1", 4321),
        }, receive)

    def test_route_registered(self):
        paths = {route.path for route in self.router.routes}
        self.assertIn("/admin/gpu/retry", paths)

    def test_unauthenticated_gets_401(self):
        response = asyncio.run(self.endpoint(self._request()))
        self.assertEqual(401, response.status_code)

    def test_missing_csrf_gets_403(self):
        response = asyncio.run(self.endpoint(
            self._request(headers={"authorization": CREDENTIAL}, body=b"csrf=")))
        self.assertEqual(403, response.status_code)

    def test_cross_origin_gets_403(self):
        token = self.server.session_csrf(CREDENTIAL)
        response = asyncio.run(self.endpoint(self._request(
            headers={"authorization": CREDENTIAL, "host": "testserver:80",
                     "origin": "https://evil.example"},
            body=("csrf=" + token).encode())))
        self.assertEqual(403, response.status_code)

    def test_valid_request_resets_and_returns_diagnostics(self):
        token = self.server.session_csrf(CREDENTIAL)
        calls = []
        diag = {"backend": "ov-gpu", "gpu_available": True, "available_devices": ["CPU", "GPU"],
                "gpu_name": "Intel(R) UHD Graphics (Fake)", "fallback_count": 1,
                "last_fallback_at": "2026-11-28 10:00:00", "last_error": "",
                "cooldown_remaining": 0, "models": {}, "configured_device": "auto"}

        def _fake_reset():
            calls.append(True)
            return diag

        with patch.object(model_runtime, "reset_gpu_cooldown", _fake_reset):
            response = asyncio.run(self.endpoint(self._request(
                headers={"authorization": CREDENTIAL},
                body=("csrf=" + token).encode())))
        self.assertEqual(200, response.status_code)
        import json
        payload = json.loads(bytes(response.body))
        self.assertTrue(payload["ok"])
        self.assertEqual(diag, payload["gpu"])
        self.assertEqual([True], calls, "合法请求必须真的走到 reset_gpu_cooldown")


if __name__ == "__main__":
    unittest.main()
