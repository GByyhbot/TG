"""One model family at a time across web and background worker threads."""
import threading
import gc
import sys

LOCK = threading.RLock()


def create_cpu_session(path):
    """统一的 ONNX CPU 会话工厂（CLIP / NudeNet / 文本编码器共用）。

    1GiB 容器内禁用 arena 预分配与内存模式，按需申请，避免 ONNX
    预留大内存触发 OOM；计算线程数可经 runtime.onnx_threads 配置
    （默认 2：3 核 NAS 上给主循环/下载留一核），CPU Provider。
    """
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
