# -*- coding: utf-8 -*-
"""NudeNet 人体部位检测器（v3.4 YOLO-NAS 320n，ONNX，18 类部位暴露/覆盖）。

供 AI 分类的「美乳 / 美臀 / 涩涩」标签做部位级融合判定：
- 涩涩：私密/乳房/臀部暴露
- 美乳：乳房暴露或覆盖
- 美臀：臀部暴露或覆盖

性能：N100 CPU 单张约 30-65ms；模型懒加载、会话复用。
"""
import threading

import numpy as np
from PIL import Image

CLASSES = [
    "FEMALE_GENITALIA_EXPOSED", "FEMALE_GENITALIA_COVERED", "MALE_GENITALIA_EXPOSED",
    "ANUS_EXPOSED", "BUTTOCKS_EXPOSED", "BUTTOCKS_COVERED",
    "FEMALE_BREAST_EXPOSED", "FEMALE_BREAST_COVERED", "MALE_BREAST_EXPOSED",
    "FEMALE_FACE", "MALE_FACE", "ARMPITS_COVERED", "ARMPITS_EXPOSED",
    "BELLY_COVERED", "BELLY_EXPOSED", "FEET_COVERED", "FEET_EXPOSED",
    "MALE_GENITALIA_COVERED",
]

# 本图库为女性内容：MALE_* 误检率高且无意义，融合时忽略
_IGNORED = {"MALE_GENITALIA_EXPOSED", "MALE_GENITALIA_COVERED", "MALE_BREAST_EXPOSED",
            "MALE_FACE", "FEMALE_FACE", "ARMPITS_COVERED", "ARMPITS_EXPOSED",
            "BELLY_COVERED", "BELLY_EXPOSED", "FEET_COVERED", "FEET_EXPOSED"}

_session = None
from .model_runtime import LOCK as _session_lock
_session_path = ""


def release_model():
    global _session, _session_path
    with _session_lock:
        released = _session is not None
        _session = None
        _session_path = ''
        return released


def _get_session(model_path):
    global _session, _session_path
    if _session is None or _session_path != model_path:
        with _session_lock:
            if _session is None or _session_path != model_path:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 2
                opts.inter_op_num_threads = 1
                opts.enable_cpu_mem_arena = False
                opts.enable_mem_pattern = False
                opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
                _session = ort.InferenceSession(
                    model_path, sess_options=opts, providers=["CPUExecutionProvider"])
                _session_path = model_path
    return _session


def detect_nude(path, model_path="/data/model/320n.onnx", floor=0.05):
    with _session_lock:
        from .model_runtime import select
        select('clip')
        return _detect_nude(path, model_path, floor)


def _detect_nude(path, model_path, floor):
    """返回 {类别名: 置信度}（已忽略 MALE_*/脸/肢体等无关类）。失败返回 {}。"""
    try:
        sess = _get_session(model_path)
        img = Image.open(path).convert("RGB")
        # YOLO-NAS 前处理：拉伸到 320x320 + 0-1 归一化
        arr = (np.asarray(img.resize((320, 320), Image.BILINEAR), dtype=np.float32) / 255.0)
        arr = arr.transpose(2, 0, 1)[None, ...]
        out = sess.run(None, {"images": arr})[0]  # (1, 22, N)
        o = out[0]
        scores = 1.0 / (1.0 + np.exp(-o[4:]))     # (18, N) sigmoid
        result = {}
        for ci in range(18):
            if CLASSES[ci] in _IGNORED:
                continue
            m = float(scores[ci].max())
            if m >= floor:
                result[CLASSES[ci]] = m
        return result
    except Exception:
        return {}
