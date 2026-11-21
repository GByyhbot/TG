"""One model family at a time across web and background worker threads."""
import logging
import os
import threading
import time
import gc
import sys

log = logging.getLogger("model_runtime")
LOCK = threading.RLock()

# GPU 故障冷却：失败后 10 分钟内直接走 CPU，冷却后允许重试一次（成功即复位）。
# 不再使用「一次失败永久 CPU」的粘性回退——那会让启动早期的瞬时失败把 GPU
# 打入假死状态且只能靠重启恢复。
GPU_COOLDOWN_SECONDS = 600
_GPU_STATE = {"cooldown_until": 0.0, "last_error": "", "fallback_count": 0, "last_fallback_at": ""}
_OV_CORE = None
_LAST_BACKEND = {"backend": None, "path": None}
_DEVICE_CFG_CACHE = {"value": None, "at": 0.0}
_DEVICE_CFG_TTL = 30.0


def _inference_device():
    """runtime.inference_device：auto（默认，GPU 优先失败回退 CPU）/ cpu（强制 CPU）。

    带 30 s TTL 缓存，避免每次建会话都全量读盘解析 config.yaml（热更在 TTL 内生效）。"""
    now = time.monotonic()
    if now - _DEVICE_CFG_CACHE["at"] < _DEVICE_CFG_TTL:
        return _DEVICE_CFG_CACHE["value"]
    try:
        from .common import load_config
        value = str((load_config().get("runtime", {}) or {}).get("inference_device", "auto") or "auto").strip().lower()
    except Exception:
        value = "auto"
    _DEVICE_CFG_CACHE.update(value=value, at=now)
    return value


def backend_info():
    """当前推理后端（供状态快照/日志展示）：ov-gpu / ort-cpu / None（尚未创建会话）。

    附 GPU 回退可观测口径：fallback_count 累计回退次数（成功复位不清零），
    last_fallback_at 为最近一次回退的本地时间字符串。"""
    info = dict(_LAST_BACKEND)
    info["fallback_count"] = int(_GPU_STATE.get("fallback_count", 0))
    info["last_fallback_at"] = _GPU_STATE.get("last_fallback_at", "")
    return info


class OVSession:
    """OpenVINO 编译模型的 onnxruntime 兼容适配器。

    调用方（ai_classify / nude_detect / model_check）只依赖两个接口：
      sess.run(None, feed)  -> list[ndarray]（与 onnxruntime 输出顺序一致）
      sess.get_inputs()     -> 带 .name / .shape 的输入描述
    """

    __slots__ = ("_compiled",)

    def __init__(self, compiled):
        self._compiled = compiled

    def run(self, _output_names, feed):
        result = self._compiled(feed)
        import numpy as np
        return [np.asarray(result[o.get_any_name()]) for o in self._compiled.outputs]

    def get_inputs(self):
        class _Arg:
            __slots__ = ("name", "shape", "type")

            def __init__(self, output):
                self.name = output.get_any_name()
                # 静态维取实际长度；动态维取 -1（调用方对非正整数维统一走默认值逻辑）
                self.shape = [d.get_length() if d.is_static else -1 for d in output.partial_shape]
                self.type = str(output.get_element_type())

        return [_Arg(i) for i in self._compiled.inputs]


def create_cpu_session(path):
    """统一的推理会话工厂（CLIP / NudeNet / 文本编码器共用）。

    runtime.inference_device = auto（默认）时优先用核显 GPU（OpenVINO GPU）：
    N100 核显实测 CLIP 推理 ~140ms/张（CPU 650-950ms），且推理期间基本不占 CPU。
    GPU 失败进入冷却期（默认 10 分钟）后自动重试，成功即复位；冷却期内直接走
    onnxruntime CPU，不影响可用性。GPU 首次编译较慢（CLIP ~8s），JIT 结果缓存在
    /data/ov_cache（持久卷），容器重启后无需全量重编译。
    1GiB 容器内禁用 arena 预分配与内存模式，按需申请；计算线程数可经
    runtime.onnx_threads 配置（默认 2，给主循环/下载留核），仅 CPU 路径使用。
    """
    if _inference_device() in ("gpu", "auto"):
        sess = _ov_gpu_session(path)
        if sess is not None:
            return sess
    return _ort_cpu_session(path)


def _ort_cpu_session(path):
    import onnxruntime as ort
    try:
        from .common import load_config
        threads = max(1, int((load_config().get("runtime", {}) or {}).get("onnx_threads", 2) or 2))
    except Exception:
        threads = 2
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    _LAST_BACKEND.update(backend="ort-cpu", path=str(path))
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def _ov_cache_props():
    """JIT 编译缓存属性：放持久数据卷（/data/ov_cache），重启不丢；不可写则不用缓存。"""
    cache_dir = os.path.join(os.getenv("TG_DATA_DIR", "/data"), "ov_cache")
    try:
        os.makedirs(cache_dir, exist_ok=True)
        probe = os.path.join(cache_dir, ".writable")
        with open(probe, "w") as fh:
            fh.write("1")
        os.remove(probe)
        return {"CACHE_DIR": cache_dir}
    except OSError:
        return {}


def _ov_gpu_session(path):
    """OpenVINO GPU 会话；冷却期内返回 None（调用方走 CPU），成功即清冷却。

    缓存目录不可写只降级为无缓存编译，不会当作 GPU 故障。"""
    now = time.monotonic()
    if now < _GPU_STATE["cooldown_until"]:
        return None
    try:
        import openvino as ov
        global _OV_CORE
        if _OV_CORE is None:
            _OV_CORE = ov.Core()
        if "GPU" not in _OV_CORE.available_devices:
            _gpu_fail("GPU 设备不可用（%s）" % _OV_CORE.available_devices)
            return None
        try:
            compiled = _OV_CORE.compile_model(path, "GPU", _ov_cache_props())
        except Exception as exc:
            # 缓存目录读写失败等非设备问题：去掉缓存再试一次，仍失败才算 GPU 故障
            log.warning("OpenVINO GPU 带缓存编译失败（%s: %s），改用无缓存编译重试",
                        type(exc).__name__, exc)
            compiled = _OV_CORE.compile_model(path, "GPU")
        _GPU_STATE.update(cooldown_until=0.0, last_error="")
        _LAST_BACKEND.update(backend="ov-gpu", path=str(path))
        log.info("OpenVINO GPU 会话就绪：%s", path)
        return OVSession(compiled)
    except Exception as exc:
        _gpu_fail("%s: %s" % (type(exc).__name__, exc))
        return None


def _gpu_fail(reason):
    _GPU_STATE.update(cooldown_until=time.monotonic() + GPU_COOLDOWN_SECONDS, last_error=reason,
                      fallback_count=int(_GPU_STATE.get("fallback_count", 0)) + 1,
                      last_fallback_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    log.warning("OpenVINO GPU 初始化失败（%s），冷却 %d 秒后自动重试，期间使用 CPU 推理",
                reason, GPU_COOLDOWN_SECONDS)


def trim_memory():
    gc.collect()
    if sys.platform.startswith('linux'):
        import ctypes
        try:
            ctypes.CDLL(None).malloc_trim(0)
        except (AttributeError, OSError):
            pass


def select(family):
    """Caller holds LOCK; release the other family's resident models."""
    if family == 'clip':
        from .ocr_runtime import CLIENT
        if CLIENT.stop():
            trim_memory()
    elif family == 'ocr':
        from . import ai_classify, nude_detect
        clip = ai_classify.release_idle_model(0)
        nude = nude_detect.release_model()
        if clip or nude:
            trim_memory()


def release_idle():
    if not LOCK.acquire(blocking=False):
        return
    try:
        from . import ai_classify, nude_detect
        from .ocr_runtime import CLIENT
        if ai_classify.release_idle_model():
            nude_detect.release_model()
            trim_memory()
        CLIENT.release_idle()
    finally:
        LOCK.release()


def release_all():
    if not LOCK.acquire(blocking=False):
        return False
    try:
        from .ocr_runtime import CLIENT
        CLIENT.stop()
        select('ocr')
        return True
    finally:
        LOCK.release()
