# -*- coding: utf-8 -*-
"""AI 自动分类引擎（序号 12）。

分类策略：本地 CLIP 视觉模型（可选） + 图像视觉特征 + 文件名 / 频道关键词语义匹配 → 合并输出标签。
每个标签单独设置严格阈值（strict_thresholds），无配置时使用保守默认。

本地 CLIP 使用 numpy 与 ONNX/OpenVINO；实际耗时取决于模型和设备。
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import threading
import time
from functools import wraps
from collections import Counter

from PIL import Image

log = logging.getLogger("tgcollector")


# =========================================================
# 视觉特征提取（PIL only）
# =========================================================

def _open_small(path, edge=64):
    """打开图片并缩小到 edge×edge，统一 RGB。失败返回 None。"""
    try:
        img = Image.open(path)
        img.thumbnail((edge, edge))
        return img.convert("RGB")
    except Exception:
        return None


def visual_features(path):
    """提取一组轻量视觉特征，用于内容类别判断。

    返回 dict，字段：
      brightness  平均亮度 0-255
      saturation  平均饱和度（RGB max-min）0-255
      skin_ratio  肤色像素占比 0-1
      unique_colors 16×16 缩小后唯一色数量
      top_color   主色 (r,g,b)
    """
    img = _open_small(path, 64)
    if img is None:
        return None
    px = list(img.getdata())
    n = max(1, len(px))
    total_b = 0
    total_s = 0
    skin = 0
    for r, g, b in px:
        total_b += (r * 299 + g * 587 + b * 114) // 1000
        mx, mn = max(r, g, b), min(r, g, b)
        total_s += mx - mn
        if (
            r > 95 and g > 40 and b > 20
            and (mx - mn) > 15
            and abs(r - g) > 15
            and r > g and r > b
        ):
            skin += 1
    small = _open_small(path, 16)
    uniq = 0
    top = (0, 0, 0)
    if small is not None:
        data = small.getdata()
        uniq = len(set(data))
        top = Counter(data).most_common(1)[0][0]
    return {
        "brightness": total_b / n,
        "saturation": total_s / n,
        "skin_ratio": skin / n,
        "unique_colors": uniq,
        "top_color": top,
    }


# =========================================================
# 本地分类规则
# =========================================================

def classify_visual(feats):
    """基于视觉特征返回内容类别标签列表（启发式）。"""
    if not feats:
        return []
    tags = []
    skin = feats["skin_ratio"]
    sat = feats["saturation"]
    uniq = feats["unique_colors"]
    bright = feats["brightness"]

    # 人像 / 自拍：肤色占比高
    if skin >= 0.12:
        tags.append("人像")
    elif skin >= 0.05:
        tags.append("人物")

    # 黑白 / 素色
    if sat < 22:
        tags.append("黑白")
    elif sat < 40:
        tags.append("素色")

    # 插画 / 漫画：纯色少、饱和偏高、边缘感强（以低亮度方差近似不判定，用 unique+sat）
    if uniq < 28 and sat >= 40:
        tags.append("插画")
    elif uniq < 28 and sat < 40:
        tags.append("截图")  # 低饱和 + 少色 → 界面 / 截图特征
    elif uniq < 40:
        tags.append("简约")

    # 明暗氛围
    if bright < 60:
        tags.append("暗调")
    elif bright > 200:
        tags.append("明亮")

    return tags


def _kw_match(text, rules):
    """按关键词规则匹配，返回命中的标签列表。text 为文件名 + 频道拼接。
    关键词以 ~ 开头时按正则匹配（re.search，常量部分仍会统一小写）。"""
    if not rules or not text:
        return []
    text = text.lower()
    out = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        kw = str(rule.get("keyword") or "").strip().lower()
        tag = str(rule.get("tag") or "").strip()
        if not (kw and tag) or tag in out:
            continue
        if kw.startswith("~"):
            import re
            try:
                hit = re.search(kw[1:], text) is not None
            except re.error:
                hit = False
        else:
            hit = kw in text
        if hit:
            out.append(tag)
    return out


# =========================================================
# 分类入口
# =========================================================

def local_classify(path, filename="", channel="", rules=None, allowed=None):
    """本地分类：仅关键词语义标签（视觉属性标签已按用户要求移除），归一化后返回。"""
    text = f"{filename or ''} {channel or ''}"
    return _normalize_tags(_kw_match(text, rules or []), allowed=allowed)


# =========================================================


def json_dumps(obj):
    import json
    return json.dumps(obj, ensure_ascii=False)


def json_loads(s):
    import json
    return json.loads(s)


# =========================================================
# 本地 CLIP 视觉分类（可选，ONNX Runtime，无需 torch）
# 配置 ai_classify.model: {enabled, model_path, labels_emb, threshold}
#  =========================================================
# labels_emb.npy 的行序与 ai_classify.labels（或下方 CLIP_LABELS 兜底）一一对应，
# 可由 rebuild_label_embeddings() 用 CLIP text encoder 重新生成。
CLIP_LABELS = [
    "黑丝", "白丝", "JK制服", "校服", "制服", "泳装", "比基尼",
    "汉服", "古装", "旗袍", "和服", "女仆装", "护士装", "职场装",
    "连衣裙", "短裙", "瑜伽服", "运动装", "皮衣", "婚纱",
    "cosplay", "外套",
    "美乳", "美臀", "涩涩", "美女",
]

# 用户认可标签白名单 + 合并映射（config 未配置 labels 时的兜底）
TAG_MAP = {"JK制服": "jk", "汉服": "古装", "和服": "古装"}
ALLOWED_TAGS = {"jk", "cosplay", "古装", "白丝", "黑丝", "旗袍", "婚纱", "泳装", "瑜伽服", "校服", "职场装", "女仆装", "美乳", "美臀", "涩涩", "美女"}

# 特定标签更严格阈值（高于全局 threshold，命中该标签需更高相似度）。
# 可被 config.yaml ai_classify.model.strict_thresholds 覆盖。
STRICT_THRESHOLDS = {}

def get_label_prompts(cfg):
    """读取标签定义：返回 [(name, [prompt, ...]), ...]。

    prompt 支持用「|」或「｜」分隔多条描述（如「黑丝裙 | 黑色丝袜特写」），
    重建标签向量时为每条描述各生成一行向量，打分取该标签全部描述的最大相似度。
    """
    labels = (cfg or {}).get("labels")
    out = []
    if isinstance(labels, list) and labels:
        for it in labels:
            if not isinstance(it, dict):
                continue
            n = str(it.get("name") or "").strip()
            if not n:
                continue
            raw = str(it.get("prompt") or "").strip() or n
            prompts = []
            for seg in re.split(r"[|｜]", raw):
                seg = seg.strip()
                if seg and seg not in prompts:
                    prompts.append(seg)
            if not prompts:
                prompts = [n]
            out.append((n, prompts))
    if not out:
        out = [(n, [n]) for n in CLIP_LABELS]
    return out


def get_labels(cfg):
    """兼容接口：返回 (names, prompts)，prompt 为完整描述串（可含 |）。

    未配置时回退 CLIP_LABELS（prompt 即标签名）。
    管理页可增删改该列表，配合 rebuild_label_embeddings() 重建向量生效。
    """
    lp = get_label_prompts(cfg)
    return [n for n, _ in lp], [ps[0] for _, ps in lp]

def get_label_names(cfg):
    names, _ = get_labels(cfg)
    return names

def _normalize_tags(tags, allowed=None):
    """标签归一化：按映射合并，仅保留白名单内标签，去重保序。"""
    if allowed is None:
        allowed = ALLOWED_TAGS
    out = []
    for t in tags or []:
        if not t:
            continue
        t = TAG_MAP.get(t, t)
        if t in allowed and t not in out:
            out.append(t)
    return out

_CLIP = {"sess": None, "labels": None, "names": None, "spans": None, "negative": "", "failed": False, "signature": None}
from . import model_runtime
_CLIP_LOCK = model_runtime.LOCK
_CLIP_LAST_USED = 0.0


def _serialized_clip(function):
    @wraps(function)
    def call(*args, **kwargs):
        global _CLIP_LAST_USED
        with _CLIP_LOCK:
            model_runtime.select('clip')
            try:
                return function(*args, **kwargs)
            finally:
                _CLIP_LAST_USED = time.monotonic()
    return call


def release_idle_model(idle_seconds=300):
    """Release unused model references without waiting for an active inference."""
    if not _CLIP_LOCK.acquire(blocking=False):
        return False
    try:
        if _CLIP['sess'] is None or time.monotonic() - _CLIP_LAST_USED < idle_seconds:
            return False
        _CLIP.update(sess=None, labels=None, names=None, spans=None, negative='', failed=False)
        return True
    finally:
        _CLIP_LOCK.release()


def _preprocess_image(path):
    """打开图片 → draft 低分辨率解码 → 缩放 → 中心裁剪 224，返回 (1,3,224,224) 或 None。"""
    try:
        import numpy as np
        img = Image.open(path)
        try:
            img.draft("RGB", (512, 512))  # JPEG/部分格式直接低分辨率解码，避免整张 4K 解码
        except Exception:
            pass
        img = img.convert("RGB")
        img.thumbnail((384, 384))
        w, h = img.size
        s = 224.0 / min(w, h)
        nw, nh = max(1, round(w * s)), max(1, round(h * s))
        img = img.resize((nw, nh), Image.LANCZOS)
        l = (nw - 224) // 2
        t = (nh - 224) // 2
        img = img.crop((l, t, l + 224, t + 224))
        arr = np.asarray(img, dtype=np.float32) / 255.0
        arr = (arr - np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32))
        arr = arr / np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)
        return arr.transpose(2, 0, 1)[None]
    except Exception:
        return None


def _preprocess_crops(path, mode="single"):
    """返回 list[(3,224,224)] 或 None。

    mode='thirds'（局部裁剪融合）：整图直接缩放 224（保留全部内容，避免中心裁剪丢掉
    腿部/胸部等局部特征）+ 上 / 中 / 下三等份区域各缩放 224，供 CLIP 分别打分后取最大；
    mode='single'：旧逻辑（最短边 224 + 中心裁剪），行为与历史版本一致。

    性能：draft 低分辨率解码 → thumbnail 512 → BILINEAR 缩放 224。
    （LANCZOS 从 4K 直接缩 224 每张耗时数百 ms，而 CLIP 输入对插值质量不敏感）
    """
    try:
        import numpy as np
        img = Image.open(path)
        try:
            img.draft("RGB", (512, 512))
        except Exception:
            pass
        img = img.convert("RGB")
        img.thumbnail((512, 512))
        mean = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
        std = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

        def _norm(im):
            arr = np.asarray(im, dtype=np.float32) / 255.0
            arr = (arr - mean) / std
            return arr.transpose(2, 0, 1)

        w, h = img.size
        if mode != "thirds":
            s = 224.0 / min(w, h)
            nw, nh = max(1, round(w * s)), max(1, round(h * s))
            img = img.resize((nw, nh), Image.BILINEAR)
            l, t = (nw - 224) // 2, (nh - 224) // 2
            return [_norm(img.crop((l, t, l + 224, t + 224)))]
        # 整图 + 上 1/3 + 下 1/3：局部特征（胸/腿/臀）所在区域；
        # 中段与整图内容重叠最大，跳过以省 1 次推理（forward 不随 batch 加速时省 25% 时间）
        out = [_norm(img.resize((224, 224), Image.BILINEAR))]
        h3 = max(60, h // 3)
        for y0 in (0, 2 * h3):
            y1 = min(h, y0 + h3)
            if y1 - y0 >= 30:
                out.append(_norm(img.crop((0, y0, w, y1)).resize((224, 224), Image.BILINEAR)))
        return out
    except Exception:
        return None


def _prompt_layout(cfg):
    """返回 (names, spans, total, negative)：
    spans[i] = (start, end) 为标签 i 的 prompt 向量行区间（含多条描述）；
    total = 全部行数（含可选的负面 prompt 行）；negative = 负面 prompt 串（空=不启用）。"""
    lp = get_label_prompts(cfg)
    names = [n for n, _ in lp]
    spans = []
    start = 0
    for _, ps in lp:
        spans.append((start, start + len(ps)))
        start += len(ps)
    m = (cfg or {}).get("model") or {}
    negative = str(m.get("negative_prompt") or "").strip()
    total = start + (1 if negative else 0)
    return names, spans, total, negative


def _model_signature(cfg):
    model = cfg.get("model") or {}
    files = []
    for key in ("model_path", "labels_emb"):
        path = str(model.get(key) or "")
        try:
            stat = os.stat(path)
            files.append((path, stat.st_mtime_ns, stat.st_size, stat.st_ino))
        except OSError:
            files.append((path, None))
    return tuple(files), tuple(get_label_prompts(cfg)), str(model.get("negative_prompt") or ""), str(model.get("device") or "auto")


def _create_onnx_session(path, device="auto"):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    # 1GiB 容器内禁用 arena 预分配与内存模式，按需申请，避免 ONNX 预留大内存触发 OOM
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    # 保留 device 参数兼容旧配置；当前部署仅支持 CPU。
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def _save_embeddings_atomic(path, array):
    import numpy as np
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp = tempfile.mkstemp(prefix=".clip-labels-", suffix=".npy", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            np.save(stream, array)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)



def clip_model_configured(cfg):
    """配置了本地 CLIP 模型（enabled 且路径非空）。"""
    m = cfg.get("model") or {}
    return bool(m.get("enabled")) and bool(m.get("model_path")) and bool(m.get("labels_emb"))


def clip_model_ready(cfg):
    """预检视觉模型，避免模型损坏时把整批图片误标为已扫描。"""
    return _clip_load(cfg) is not None


def _select_clip_hits(names, scores, threshold, strict=None, max_tags=3, exclusive_groups=None):
    """按分数选择标签；互斥组按超过各自阈值的幅度选择胜者。"""
    strict = strict or {}
    ranked = sorted(
        ((str(name), float(score)) for name, score in zip(names, scores)),
        key=lambda item: item[1],
        reverse=True,
    )
    groups = [set(map(str, group)) for group in (exclusive_groups or []) if group]
    group_winners = _exclusive_group_winners(ranked, threshold, strict, groups)
    selected = []
    for tag, score in ranked:
        limit = max(0.0, min(1.0, float(strict.get(tag, threshold))))
        if score < limit:
            continue
        group_index = next((i for i, group in enumerate(groups) if tag in group), None)
        if group_index is not None and group_winners.get(group_index) != tag:
            continue
        selected.append(tag)
        if len(selected) >= max(1, int(max_tags or 3)):
            break
    return selected


def _exclusive_group_winners(ranked, threshold, strict, groups):
    """返回每个互斥组的胜者；优先比较相对阈值余量，再比较原始分数。"""
    winners = {}
    for tag, score in ranked:
        limit = max(0.0, min(1.0, float(strict.get(tag, threshold))))
        if score < limit:
            continue
        group_index = next((i for i, group in enumerate(groups) if tag in group), None)
        if group_index is None:
            continue
        candidate = (float(score) - limit, float(score), tag)
        current = winners.get(group_index)
        if current is None or candidate > current:
            winners[group_index] = candidate
    return {index: value[2] for index, value in winners.items()}


def _clip_decisions(names, scores, threshold, strict=None, max_tags=3, exclusive_groups=None):
    """返回逐标签分数与最终取舍，供分类、单图诊断和验证集评估共用。"""
    strict = strict or {}
    groups = [set(map(str, group)) for group in (exclusive_groups or []) if group]
    ranked = sorted(
        ((str(name), float(score)) for name, score in zip(names, scores)),
        key=lambda item: item[1], reverse=True,
    )
    group_winners = _exclusive_group_winners(ranked, threshold, strict, groups)
    selected = []
    rows = []
    cap = max(1, int(max_tags or 3))
    for tag, score in ranked:
        limit = max(0.0, min(1.0, float(strict.get(tag, threshold))))
        group_index = next((i for i, group in enumerate(groups) if tag in group), None)
        reason = ""
        if score < limit:
            reason = "低于阈值"
        elif len(selected) >= cap:
            reason = "超过标签数量上限"
        elif group_index is not None and group_winners.get(group_index) != tag:
            reason = "被互斥规则排除"
        else:
            selected.append(tag)
        rows.append({
            "tag": tag, "score": score, "threshold": limit,
            "selected": not reason, "reason": reason,
        })
    return selected, rows


@_serialized_clip
def _clip_load(cfg):
    """懒加载 CLIP onnx session；失败后标记 failed 不再重试。"""
    signature = _model_signature(cfg)
    if _CLIP.get("signature") != signature:
        _CLIP.update(sess=None, labels=None, names=None, spans=None, negative="", failed=False, signature=signature)
    if _CLIP["failed"]:
        return None
    if _CLIP["sess"] is not None:
        return _CLIP["sess"]
    m = cfg.get("model") or {}
    try:
        import numpy as np
        mp = str(m.get("model_path") or "")
        lp = str(m.get("labels_emb") or "")
        if not mp or not lp or not os.path.exists(mp) or not os.path.exists(lp):
            _CLIP["failed"] = True
            log.warning("CLIP 模型文件不存在：%s / %s", mp, lp)
            return None
        names, spans, total, negative = _prompt_layout(cfg)
        emb = np.load(lp, allow_pickle=False)
        if emb.ndim != 2 or not np.isfinite(emb).all():
            raise ValueError("标签向量必须是有限数值组成的二维矩阵")
        if emb.shape[0] != total:
            _CLIP["failed"] = True
            log.warning(
                "CLIP 标签向量行数 %d 与当前标签 prompt 数 %d 不一致，请在管理台「重建标签向量」",
                emb.shape[0], total,
            )
            return None
        sess = _create_onnx_session(mp, device=str(m.get("device") or "auto"))
        _CLIP["sess"] = sess
        _CLIP["labels"] = emb
        _CLIP["names"] = list(names)
        _CLIP["spans"] = list(spans)
        _CLIP["negative"] = negative
        log.info("CLIP 本地模型已加载：%s（%d 标签 / %d 条描述，device=%s）",
                 mp, len(names), total, "cpu")
        return sess
    except Exception as e:
        _CLIP["failed"] = True
        log.warning("CLIP 模型加载失败：%s", e)
        return None


@_serialized_clip
def _nude_boost(cfg, path):
    """NudeNet 部位检测融合（方案 ②）：config ai_classify.nudenet 启用时，
    对「美乳/美臀/涩涩」标签按部位暴露/覆盖置信度加成。
    返回 {标签名: 部位置信度}；未启用 / 检测失败返回 {}。
    """
    try:
        n = cfg.get("nudenet") or {}
        if not n.get("enabled"):
            return {}
        from app.nude_detect import detect_nude
        conf = float(n.get("conf_threshold") or 0.6)
        tags = n.get("tags") or {}
        if not tags:
            return {}
        scores = detect_nude(path, str(n.get("model_path") or "/data/model/320n.onnx"))
        if not scores:
            return {}
        extra = {}
        for label, classes in tags.items():
            cs = [scores.get(c, 0.0) for c in (classes or [])]
            m = max(cs) if cs else 0.0
            if m >= conf:
                extra[label] = m
        return extra
    except Exception:
        return {}


def _apply_nude_boost(label_scores, names, cfg, path):
    """把部位检测加成写进 label_scores（原地取 max）。"""
    boost = _nude_boost(cfg, path)
    if not boost:
        return
    for i, name in enumerate(names):
        if name in boost:
            label_scores[i] = max(float(label_scores[i]), float(boost[name]))


@_serialized_clip
def clip_analyze(path, cfg):
    """运行一次 CLIP，并返回标签、完整分数、延迟、低置信度和错误状态。

    支持：
    - crop_fusion=true：整图 + 上/中/下局部裁剪各打分一次，逐标签取最大（局部特征不被中心裁剪丢失）；
    - 多 prompt（| 分隔）：每条描述生成一行向量，取该标签全部描述的最大相似度；
    - negative_prompt（可选）：扣除负面描述相似度后再按阈值取舍。
    """
    import numpy as np
    started = time.perf_counter()
    sess = _clip_load(cfg)
    if sess is None:
        return {"ok": False, "tags": [], "scores": [], "latency_ms": 0.0,
                "uncertain": False, "error": "CLIP 模型或标签向量未就绪"}
    m = cfg.get("model") or {}
    threshold = float(m.get("threshold") or 0.42)
    strict = dict(STRICT_THRESHOLDS)
    try:
        extra = m.get("strict_thresholds") or {}
        if isinstance(extra, dict):
            for k, v in extra.items():
                strict[str(k)] = float(v)
    except Exception:
        pass
    allowed = set(_CLIP["names"] or get_label_names(cfg))
    spans = _CLIP.get("spans") or [(i, i + 1) for i in range(len(allowed))]
    negative = _CLIP.get("negative") or ""
    neg_scale = float(m.get("negative_scale") or 1.0)
    try:
        mode = "thirds" if m.get("crop_fusion") else "single"
        crops = _preprocess_crops(path, mode)
        if not crops:
            return {
                "ok": False, "tags": [], "scores": [],
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "uncertain": False, "error": "图片解码失败",
            }
        # 逐 crop forward（batch 实测无加速收益，逐张能显著降低 1GiB 容器内峰值内存）
        embs = []
        for crop in crops:
            e = sess.run(None, {"pixel_values": crop[None, ...]})[0]
            embs.append(e[0])  # e 是 (1, dim)，去 batch 维
        emb = np.asarray(embs, dtype=np.float32)
        emb = emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)
        sims = emb @ _CLIP["labels"].T  # (crops, 总描述行)
        sim = sims.max(axis=0)
        label_scores = np.array([sim[s:e].max() for s, e in spans])
        if negative and len(sim) > max(e for _, e in spans):
            label_scores = label_scores - float(sim[-1]) * neg_scale
        _apply_nude_boost(label_scores, _CLIP["names"], cfg, path)
        max_tags = int(m.get("max_tags_per_image") or 3)
        exclusive_groups = m.get("exclusive_groups") or [["黑丝", "白丝"]]
        hits, decisions = _clip_decisions(
            _CLIP["names"], label_scores, threshold, strict,
            max_tags=max_tags, exclusive_groups=exclusive_groups,
        )
        margin = max(0.0, min(0.2, float(m.get("uncertain_margin") or 0.04)))
        auto_high = bool(m.get("auto_tag_high_confidence_only"))
        high_margin = max(0.0, float(m.get("high_conf_margin") or 0.0))
        top = decisions[0] if decisions else None
        near_threshold = bool(top and not hits and top["score"] >= top["threshold"] - margin)
        close_pair = bool(
            len(decisions) > 1 and abs(decisions[0]["score"] - decisions[1]["score"]) < margin / 2
        )
        if auto_high and hits:
            if near_threshold or close_pair:
                hits = []
            else:
                hits = [t for t in hits
                        if any(d["tag"] == t and (float(d["score"]) - float(d["threshold"])) >= high_margin
                               for d in decisions)]
        return {
            "ok": True,
            "tags": _normalize_tags(hits, allowed=allowed),
            "scores": decisions,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "uncertain": near_threshold or close_pair,
            "error": "",
        }
    except Exception as exc:
        log.warning("CLIP 图片推理失败：%s", path, exc_info=True)
        return {"ok": False, "tags": [], "scores": [],
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "uncertain": False, "error": str(exc)}


@_serialized_clip
def clip_analyze_batch(paths, cfg, batch_size=8):
    """批量 CLIP 推理：一次 forward 多张图（含局部裁剪时每张多个 crop 一并 forward），
    返回 {index: 与 clip_analyze 同构的结果}。

    供验证集评估 / 全库重扫批量打分使用；模型会话懒加载复用。
    单张失败返回 ok=False 结果，不影响批内其他图片。
    """
    import numpy as np
    started = time.perf_counter()
    sess = _clip_load(cfg)
    if sess is None:
        err = "CLIP 模型或标签向量未就绪"
        return {i: {"ok": False, "tags": [], "scores": [], "latency_ms": 0.0,
                    "uncertain": False, "error": err} for i in range(len(paths))}
    m = cfg.get("model") or {}
    threshold = float(m.get("threshold") or 0.24)
    strict = dict(STRICT_THRESHOLDS)
    try:
        extra = m.get("strict_thresholds") or {}
        if isinstance(extra, dict):
            for k, v in extra.items():
                strict[str(k)] = float(v)
    except Exception:
        pass
    allowed = set(_CLIP["names"] or get_label_names(cfg))
    spans = _CLIP.get("spans") or [(i, i + 1) for i in range(len(allowed))]
    negative = _CLIP.get("negative") or ""
    neg_scale = float(m.get("negative_scale") or 1.0)
    max_tags = int(m.get("max_tags_per_image") or 3)
    exclusive_groups = m.get("exclusive_groups") or [["黑丝", "白丝"]]
    margin = max(0.0, min(0.2, float(m.get("uncertain_margin") or 0.04)))
    mode = "thirds" if m.get("crop_fusion") else "single"
    results = {}
    prepped = [None] * len(paths)
    for index, path in enumerate(paths):
        try:
            prepped[index] = _preprocess_crops(path, mode)
        except Exception as exc:
            results[index] = {"ok": False, "tags": [], "scores": [],
                              "latency_ms": 0.0, "uncertain": False, "error": str(exc)}
    indexes = [i for i, arr in enumerate(prepped) if arr]
    for start in range(0, len(indexes), max(1, int(batch_size))):
        chunk = indexes[start:start + max(1, int(batch_size))]
        rows = []  # (image_index, crop_index)
        pix_list = []
        for idx in chunk:
            for k, arr in enumerate(prepped[idx]):
                rows.append((idx, k))
                pix_list.append(arr)
        try:
            pix = np.stack(pix_list)
            emb = sess.run(None, {"pixel_values": pix})[0]
            emb = emb / (np.linalg.norm(emb, axis=1, keepdims=True) + 1e-9)
            sims = emb @ _CLIP["labels"].T  # (总crops, 总描述行)
        except Exception as exc:
            for i in chunk:
                results[i] = {"ok": False, "tags": [], "scores": [],
                              "latency_ms": 0.0, "uncertain": False, "error": str(exc)}
            continue
        per_img_rows = {}
        for pos, (idx, _k) in enumerate(rows):
            per_img_rows.setdefault(idx, []).append(pos)
        for idx in chunk:
            try:
                pos = per_img_rows.get(idx) or []
                sim = sims[pos].max(axis=0)
                label_scores = np.array([sim[s:e].max() for s, e in spans])
                if negative and len(sim) > max(e for _, e in spans):
                    label_scores = label_scores - float(sim[-1]) * neg_scale
                _apply_nude_boost(label_scores, _CLIP["names"], cfg, paths[idx])
                hits, decisions = _clip_decisions(
                    _CLIP["names"], label_scores, threshold, strict,
                    max_tags=max_tags, exclusive_groups=exclusive_groups,
                )
                top = decisions[0] if decisions else None
                near_threshold = bool(top and not hits and top["score"] >= top["threshold"] - margin)
                close_pair = bool(
                    len(decisions) > 1 and abs(decisions[0]["score"] - decisions[1]["score"]) < margin / 2
                )
                auto_high = bool(m.get("auto_tag_high_confidence_only"))
                high_margin = max(0.0, float(m.get("high_conf_margin") or 0.0))
                if auto_high and hits:
                    if near_threshold or close_pair:
                        hits = []
                    else:
                        hits = [t for t in hits
                                if any(d["tag"] == t and (float(d["score"]) - float(d["threshold"])) >= high_margin
                                       for d in decisions)]
                results[idx] = {
                    "ok": True,
                    "tags": _normalize_tags(hits, allowed=allowed),
                    "scores": decisions,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "uncertain": near_threshold or close_pair,
                    "error": "",
                }
            except Exception as exc:
                results[idx] = {"ok": False, "tags": [], "scores": [],
                                "latency_ms": 0.0, "uncertain": False, "error": str(exc)}
    return results


def clip_classify(path, cfg):
    """兼容旧调用：成功返回最终标签，失败或无命中返回空列表。"""
    return clip_analyze(path, cfg).get("tags") or []

# =========================================================
# CLIP 文本向量重建（管理页「重建标签向量」）
# 需要 config ai_classify.model.text_encoder / tokenizer / labels_emb
# =========================================================

def _clip_tokenize(tok, text, max_len=77):
    """编码为 CLIP input_ids：BOS(0) + tokens + EOS(49407)，补齐到 max_len。"""
    ids = tok.encode(text).ids if hasattr(tok, "encode") else list(tok.encode(text))
    if ids and ids[0] == 0 and ids[-1] == 49407:
        ids = ids[1:-1]
    ids = ids[: max_len - 2]
    ids = [0] + ids + [49407]
    pad = 49407
    if len(ids) < max_len:
        ids = ids + [pad] * (max_len - len(ids))
    return ids[:max_len]


@_serialized_clip
def rebuild_label_embeddings(cfg):
    """用 CLIP text encoder 为当前标签列表重新生成向量，保存到 labels_emb.npy。

    返回 {"ok": bool, "labels": n, "prompts": m, "path": str, "error": str?}
    失败时返回 ok=False；成功后会清除 CLIP 缓存以便下次加载新向量。

    每个标签支持多条描述（prompt 用 | 或 ｜ 分隔），每条描述生成一行向量；
    若配置了 model.negative_prompt，则在其后追加一行负面描述向量。

    支持两类文本编码器：
    - OpenAI CLIP：tokenizer 为 .json（BPE），输入仅 input_ids，77 上下文
    - Chinese-CLIP：tokenizer 为 vocab .txt（BERT WordPiece），
      输入 input_ids/attention_mask/token_type_ids，上下文取
      ai_classify.model.text_context_length（默认 52）
    """
    m = (cfg or {}).get("model") or {}
    te = str(m.get("text_encoder") or "")
    tj = str(m.get("tokenizer") or "")
    lp = str(m.get("labels_emb") or "")
    if not te or not tj or not lp:
        return {"ok": False, "error": "配置缺少 text_encoder / tokenizer / labels_emb，无法重建向量"}
    if not os.path.exists(te) or not os.path.exists(tj):
        return {"ok": False, "error": f"文本编码模型文件不存在：{te} / {tj}"}
    try:
        # 先卸载视觉模型会话并回收内存：1GiB 容器内若视觉（345MB）与
        # 文本编码器（408MB）同时常驻有 OOM 风险；分类下次调用时会自动重载。
        _CLIP.update(sess=None, labels=None, names=None, spans=None, negative="", failed=False)
        from .nude_detect import release_model
        release_model()
        import gc
        gc.collect()

        import numpy as np
        from tokenizers import Tokenizer

        label_prompts = get_label_prompts(cfg)
        if not label_prompts:
            return {"ok": False, "error": "标签列表为空"}
        negative = str(m.get("negative_prompt") or "").strip()
        all_prompts = [p for _, ps in label_prompts for p in ps]
        if negative:
            all_prompts.append(negative)
        sess = _create_onnx_session(te, device=str(m.get("device") or "auto"))
        in_names = {i.name for i in sess.get_inputs()}
        if tj.lower().endswith(".txt"):
            # Chinese-CLIP：BERT WordPiece 词表
            from tokenizers import BertWordPieceTokenizer

            ctx = int(m.get("text_context_length") or 52)
            tok = BertWordPieceTokenizer.from_file(tj, lowercase=False)
            vecs = []
            for p in all_prompts:
                ids = tok.encode(p).ids[:ctx]
                mask = [1] * len(ids)
                ids += [0] * (ctx - len(ids))
                mask += [0] * (ctx - len(mask))
                feed = {"input_ids": np.array([ids], dtype=np.int64)}
                if "attention_mask" in in_names:
                    feed["attention_mask"] = np.array([mask], dtype=np.int64)
                if "token_type_ids" in in_names:
                    feed["token_type_ids"] = np.zeros((1, ctx), dtype=np.int64)
                v = sess.run(None, feed)[0][0]
                vecs.append(v)
        else:
            tok = Tokenizer.from_file(tj)
            vecs = []
            for p in all_prompts:
                ids = _clip_tokenize(tok, p)
                v = sess.run(None, {"input_ids": np.array([ids], dtype=np.int64)})[0][0]
                vecs.append(v)
        arr = np.asarray(vecs, dtype=np.float32)
        arr = arr / (np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9)
        if arr.ndim != 2 or not np.isfinite(arr).all():
            raise ValueError("文本编码器返回无效标签向量")
        _save_embeddings_atomic(lp, arr)
        # 清除缓存，下次 clip_classify 重新加载新向量
        _CLIP.update(sess=None, labels=None, names=None, spans=None, negative="", failed=False)
        log.info("CLIP 标签向量已重建：%d 个标签 / %d 条描述 → %s", len(label_prompts), len(all_prompts), lp)
        return {"ok": True, "labels": len(label_prompts), "prompts": len(all_prompts), "path": lp}
    except Exception as e:
        log.warning("重建 CLIP 标签向量失败：%s", e)
        return {"ok": False, "error": str(e)}
