"""One model family at a time across web and background worker threads."""
import logging
import threading
import gc
import sys

log = logging.getLogger("model_runtime")
LOCK = threading.RLock()

_GPU_DISABLED = False  # GPU 初始化失败后进程内不再重试，避免每张图片重复走失败路径
_OV_CORE = None


def _inference_device():
    """runtime.inference_device：auto（默认，GPU 优先失败回退 CPU）/ cpu（强制 CPU）。"""
    try:
        from .common import load_config
        return str((load_config().get("runtime", {}) or {}).get("inference_device", "auto") or "auto").strip().lower()
    except Exception:
        return "auto"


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
    GPU 初始化/编译失败自动回退 onnxruntime CPU，不影响可用性。
    GPU 首次编译较慢（CLIP ~8s），已用 CACHE_DIR=/tmp/ov_cache 缓存 JIT 结果。
    1GiB 容器内禁用 arena 预分配与内存模式，按需申请；计算线程数可经
    runtime.onnx_threads 配置（默认 2，给主循环/下载留核），仅 CPU 路径使用。
    """
    if not _GPU_DISABLED and _inference_device() in ("gpu", "auto"):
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
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def _ov_gpu_session(path):
    """OpenVINO GPU 会话；任何失败返回 None（调用方回退 CPU），进程内不重试。"""
    global _OV_CORE, _GPU_DISABLED
    try:
        import openvino as ov
        if _OV_CORE is None:
            _OV_CORE = ov.Core()
        if "GPU" not in _OV_CORE.available_devices:
            log.warning("OpenVINO GPU 设备不可用（%s），使用 CPU 推理", _OV_CORE.available_devices)
            _GPU_DISABLED = True
            return None
        compiled = _OV_CORE.compile_model(path, "GPU", {"CACHE_DIR": "/tmp/ov_cache"})
        log.info("OpenVINO GPU 会话就绪：%s", path)
        return OVSession(compiled)
    except Exception as exc:
        log.warning("OpenVINO GPU 初始化失败（%s: %s），回退 CPU 推理", type(exc).__name__, exc)
        _GPU_DISABLED = True
        return None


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
