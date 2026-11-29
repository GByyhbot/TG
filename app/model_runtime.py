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
# probe_gpu_status 的探测 TTL：诊断读数走缓存，force=True（重新探测按钮）才真正触碰 OpenVINO。
GPU_PROBE_TTL = 300.0
# 全局聚合状态。cooldown_until 现在只承载「设备级」冷却（单模型故障冷却在
# _MODEL_COOLDOWN）；既有测试以 {cooldown_until, last_error, fallback_count,
# last_fallback_at} 四键 patch 本表，访问一律 .get / 下标赋值，不要求新增键必须存在。
_GPU_STATE = {"cooldown_until": 0.0, "last_error": "", "fallback_count": 0, "last_fallback_at": ""}
# 按模型的独立冷却：单模型（如 cn_clip_text.onnx）编译失败只冷却它自己，
# 不再连坐其它模型（原单桶设计的核心缺陷）。
_MODEL_COOLDOWN = {}

# GPU 排除名单（2026-11-28 fnOS 实测，REFACTOR_AND_GPU_PLAN §6.1 采样）：
# 320n.onnx（YOLO-NAS）输入全动态 [batch,3,height,width]，OpenVINO GPU 在真实
# 输入 [1,3,320,320] 推断时报 "to_shape was called on a dynamic shape"
#（compile 能过、run 必炸，且崩溃发生在 run 期——不经过会话创建路径，冷却机制
# 兜不住）；同机实测 OpenVINO CPU（318ms）与 onnxruntime CPU（169ms）均正常。
# 生产 inference_device: gpu 下 NudeNet 自 2026-11-21 起每次 GPU 推断都在 run
# 时崩溃、被 _detect_nude 静默吞掉（融合标签已静默失效）。GPU 会话创建处直接
# 排除，让 320n 固定走 onnxruntime CPU——等价于既有「GPU 不可用」回退路径。
_GPU_EXCLUDED_MODELS = frozenset({"320n.onnx"})
_OV_CORE = None
_LAST_BACKEND = {"backend": None, "path": None}
_DEVICE_CFG_CACHE = {"value": None, "at": 0.0}
_DEVICE_CFG_TTL = 30.0
# NEO/XDG 缓存目录自愈每进程只跑一次；测试可复位 _CACHE_PREPARED["done"] 重跑。
_CACHE_PREPARED = {"done": False}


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


def _model_key(path):
    """冷却状态的粒度：模型文件名（cn_clip_visual.onnx / 320n.onnx / cn_clip_text.onnx）。"""
    return os.path.basename(str(path)) or "unknown"


def _model_cooldown_remaining(model_key, now=None):
    state = _MODEL_COOLDOWN.get(model_key)
    if not state:
        return 0.0
    if now is None:
        now = time.monotonic()
    return max(0.0, state.get("cooldown_until", 0.0) - now)


def _diagnostics():
    """GPU 诊断字典：probe / reset / backend_info 的统一出口。

    原有四键（backend / path / fallback_count / last_fallback_at）永不移除；
    其余为 Phase 1 新增的只读诊断字段。"""
    now = time.monotonic()
    info = dict(_LAST_BACKEND)
    remaining = max(0.0, _GPU_STATE.get("cooldown_until", 0.0) - now)
    models = {}
    for key, state in _MODEL_COOLDOWN.items():
        rem = _model_cooldown_remaining(key, now)
        models[key] = {
            "backend": state.get("backend", ""),
            "last_error": state.get("last_error", ""),
            "cooldown_remaining": int(rem),
        }
        remaining = max(remaining, rem)
    info.update(
        configured_device=_inference_device(),
        available_devices=list(_GPU_STATE.get("devices", []) or []),
        gpu_available=bool(_GPU_STATE.get("gpu_available")),
        gpu_name=_GPU_STATE.get("gpu_name", ""),
        fallback_count=int(_GPU_STATE.get("fallback_count", 0)),
        last_fallback_at=_GPU_STATE.get("last_fallback_at", ""),
        last_error=_GPU_STATE.get("last_error", ""),
        last_error_model=_GPU_STATE.get("last_error_model", ""),
        cooldown_remaining=int(remaining),
        models=models,
    )
    return info


def backend_info():
    """当前推理后端与 GPU 诊断（供状态快照/日志展示）：ov-gpu / ort-cpu / None（尚未创建会话）。

    兼容口径：backend / path / fallback_count / last_fallback_at 永不移除；
    Phase 1 新增 configured_device / available_devices / gpu_available / gpu_name /
    last_error / cooldown_remaining / models 等只读诊断字段。"""
    return _diagnostics()


def probe_gpu_status(force=False):
    """GPU 硬件就绪探测：TTL 内返回缓存诊断，force=True 立即重探。

    探测只做 Core 构造与设备枚举（轻量，不加载模型）；异常时记录 last_error
    并重置 _OV_CORE，让下一次会话创建重建全新 Core。"""
    with LOCK:
        now = time.monotonic()
        fresh = (now - _GPU_STATE.get("probed_at", 0.0)) < GPU_PROBE_TTL
        if force or not fresh:
            devices, error, gpu_name = [], "", ""
            try:
                import openvino as ov
                global _OV_CORE
                if _OV_CORE is None:
                    _OV_CORE = ov.Core()
                devices = list(_OV_CORE.available_devices)
                if "GPU" in devices:
                    try:
                        gpu_name = str(_OV_CORE.get_property("GPU", "FULL_DEVICE_NAME"))
                    except Exception:
                        gpu_name = "Intel GPU"
            except Exception as exc:
                error = "%s: %s" % (type(exc).__name__, exc)
                devices = []
                _OV_CORE = None
            _GPU_STATE["devices"] = devices
            _GPU_STATE["gpu_available"] = "GPU" in devices
            _GPU_STATE["gpu_name"] = gpu_name
            _GPU_STATE["probed_at"] = now
            if error:
                _GPU_STATE["last_error"] = error
        return _diagnostics()


def reset_gpu_cooldown():
    """管理台「重新探测 GPU」：清空全部冷却状态并重建 Core，立即重探并返回诊断。"""
    with LOCK:
        _MODEL_COOLDOWN.clear()
        _GPU_STATE["cooldown_until"] = 0.0
        _GPU_STATE["last_error"] = ""
        global _OV_CORE
        _OV_CORE = None
        return probe_gpu_status(force=True)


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
    # 靛夜 2.0 R1.1：排除名单模型（320n）的 CPU 会话只登记进 models 明细，
    # 不改写全局汇总 _LAST_BACKEND——CLIP 实际跑 GPU，概览卡与门户必须如实显示
    # ov-gpu，否则「加载一次 NudeNet」就把整站汇总拽成 CPU。
    _key = _model_key(path)
    if _key not in _GPU_EXCLUDED_MODELS:
        _LAST_BACKEND.update(backend="ort-cpu", path=str(path))
    # CPU 会话也登记后端明细；冷却中的条目保持原状（不覆盖冷却与错误）。
    _state = _MODEL_COOLDOWN.get(_key)
    if _state is None or _state.get("cooldown_until", 0.0) <= time.monotonic():
        _MODEL_COOLDOWN[_key] = {
            "cooldown_until": 0.0,
            "last_error": (_state or {}).get("last_error", ""),
            "backend": "ort-cpu",
        }
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def _ov_cache_props():
    """JIT 编译缓存属性：放持久数据卷（/data/ov_cache），重启不丢；不可写则不用缓存。"""
    _prepare_neo_cache()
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


def _prepare_neo_cache():
    """NEO/IGC 编译缓存的目录自愈（每进程一次，测试可复位 _CACHE_PREPARED 重跑）。

    只读根文件系统下 HOME=/home/tgapp 不可写，Intel compute-runtime 默认往
    $HOME/.cache/neo_compiler_cache 写会在编译期失败。Compose 把 NEO_CACHE_DIR /
    XDG_CACHE_HOME 显式指到 /data/ov_cache；这里校验真实可写性：不可写就在进程
    os.environ 里降级到 /tmp，连 /tmp 都不可写则置 NEO_CACHE_PERSISTENT=0——
    保证「缓存问题永远不升级成 GPU 故障」。"""
    if _CACHE_PREPARED["done"]:
        return
    _CACHE_PREPARED["done"] = True
    data_dir = os.getenv("TG_DATA_DIR", "/data")

    def _ensure_writable(path):
        if not path:
            return False
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".writable")
            with open(probe, "w") as fh:
                fh.write("1")
            os.remove(probe)
            return True
        except OSError:
            return False

    for env_name, tmp_dir in (("NEO_CACHE_DIR", "/tmp/ov_neo_cache"),
                              ("XDG_CACHE_HOME", "/tmp/ov_xdg_cache")):
        target = os.getenv(env_name) or os.path.join(
            data_dir, "ov_cache", "neo" if env_name == "NEO_CACHE_DIR" else "xdg")
        if _ensure_writable(target):
            # 显式固化到 env：env 缺省时 NEO 会退回 $HOME/.cache（只读根下必炸），
            # 必须让派生路径也真正被 compute-runtime 读到。
            os.environ[env_name] = target
            continue
        if _ensure_writable(tmp_dir):
            os.environ[env_name] = tmp_dir
            log.warning("缓存目录 %s=%s 不可写，进程内降级为 %s", env_name, target, tmp_dir)
        elif env_name == "NEO_CACHE_DIR":
            os.environ["NEO_CACHE_PERSISTENT"] = "0"
            os.environ.pop(env_name, None)
            log.warning("缓存目录与 /tmp 均不可写：置 NEO_CACHE_PERSISTENT=0，编译不落缓存")


def _ov_gpu_session(path):
    """OpenVINO GPU 会话；本模型或设备级冷却期内返回 None（调用方走 CPU），成功即清冷却。

    冷却按模型路径隔离：单个模型编译失败只冷却它自己（600 秒），其它模型照常走
    GPU；只有设备级故障（openvino 导入失败、Core 创建失败、available_devices 无
    GPU）才全模型冷却并重置 _OV_CORE，冷却到期后重建全新 Core。
    缓存目录不可写只降级为无缓存编译，不会当作 GPU 故障。"""
    key = _model_key(path)
    if key in _GPU_EXCLUDED_MODELS:
        return None
    now = time.monotonic()
    if now < _GPU_STATE.get("cooldown_until", 0.0) or _model_cooldown_remaining(key, now) > 0.0:
        return None
    global _OV_CORE
    try:
        import openvino as ov
    except Exception as exc:
        _gpu_fail("openvino 导入失败：%s: %s" % (type(exc).__name__, exc))
        return None
    try:
        if _OV_CORE is None:
            _OV_CORE = ov.Core()
        devices = list(_OV_CORE.available_devices)
        if "GPU" not in devices:
            _OV_CORE = None
            _gpu_fail("GPU 设备不可用（%s）" % devices)
            return None
    except Exception as exc:
        _OV_CORE = None
        _gpu_fail("%s: %s" % (type(exc).__name__, exc))
        return None
    try:
        try:
            compiled = _OV_CORE.compile_model(path, "GPU", _ov_cache_props())
        except Exception as exc:
            # 缓存目录读写失败 / 脏缓存等模型级问题：去掉缓存再试一次，仍失败只冷却本模型
            log.warning("OpenVINO GPU 带缓存编译失败（%s: %s），改用无缓存编译重试",
                        type(exc).__name__, exc)
            compiled = _OV_CORE.compile_model(path, "GPU")
            log.warning("无缓存编译成功：/data/ov_cache 可能存在脏缓存，建议清空该目录")
    except Exception as exc:
        _gpu_fail("%s: %s" % (type(exc).__name__, exc), model_key=key)
        return None
    # 复审 P1 修复：成功也登记（cooldown_until=0 表示「已就绪」而非冷却中），
    # 否则 _diagnostics() 的 models 恒为空，AI 页会一直显示「推理模型尚未加载」。
    _MODEL_COOLDOWN[key] = {"cooldown_until": 0.0, "last_error": "", "backend": "ov-gpu"}
    _GPU_STATE["cooldown_until"] = 0.0
    _GPU_STATE["last_error"] = ""
    _GPU_STATE["devices"] = list(devices)
    _GPU_STATE["gpu_available"] = True
    if not _GPU_STATE.get("gpu_name"):
        try:
            _GPU_STATE["gpu_name"] = str(_OV_CORE.get_property("GPU", "FULL_DEVICE_NAME"))
        except Exception:
            pass
    _LAST_BACKEND.update(backend="ov-gpu", path=str(path))
    log.info("OpenVINO GPU 会话就绪：%s", path)
    return OVSession(compiled)


def _gpu_fail(reason, model_key=None):
    """GPU 故障登记。model_key=None 为设备级：全模型冷却并在下次重建 Core；
    传入 model_key 时只冷却该模型。聚合口径（fallback_count / last_fallback_at /
    last_error / last_error_model）两种都累计，供状态页观测。"""
    if model_key:
        _MODEL_COOLDOWN[model_key] = {
            "cooldown_until": time.monotonic() + GPU_COOLDOWN_SECONDS,
            "last_error": reason,
            "backend": "ort-cpu",
        }
    else:
        global _OV_CORE
        _OV_CORE = None
        _GPU_STATE["cooldown_until"] = time.monotonic() + GPU_COOLDOWN_SECONDS
    _GPU_STATE["last_error"] = reason
    _GPU_STATE["last_error_model"] = model_key or ""
    _GPU_STATE["fallback_count"] = int(_GPU_STATE.get("fallback_count", 0)) + 1
    _GPU_STATE["last_fallback_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    scope = "模型 %s" % model_key if model_key else "设备级（全部模型）"
    log.warning("OpenVINO GPU 初始化失败（%s：%s），冷却 %d 秒后自动重试，期间使用 CPU 推理",
                scope, reason, GPU_COOLDOWN_SECONDS)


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
