# -*- coding: utf-8 -*-
"""NudeNet 人体部位检测器（v3.4 YOLO-NAS 320n，ONNX，18 类部位暴露/覆盖）。

供 AI 分类的「美乳 / 美臀 / 涩涩」标签做部位级融合判定：
- 涩涩：私密/乳房/臀部暴露
- 美乳：乳房暴露或覆盖
- 美臀：臀部暴露或覆盖

性能：N100 CPU 单张约 30-65ms；模型懒加载、会话复用。
"""

import logging

import numpy as np
from PIL import Image

log = logging.getLogger("nude_detect")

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
                from .model_runtime import create_cpu_session
                _session = create_cpu_session(model_path)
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
        # draft：JPEG 等格式在解码阶段即降采样到 ~640px（模型输入仅 320x320），
        # 避免为 320 输入付全分辨率解码；PNG/WebP 无 draft 支持时静默回退原路径。
        with Image.open(path) as src:
            src.draft("RGB", (640, 640))
            img = src.convert("RGB")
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
        # 不再静默吞错：GPU/推理异常（设备丢失、会话失效、前处理崩溃）必须留痕，
        # 否则「标签没打出来」永远查不到原因。
        log.warning("NudeNet 推理失败（%s）", model_path, exc_info=True)
        return {}
