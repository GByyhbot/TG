# -*- coding: utf-8 -*-
"""AI 分类验证集、人工复核与逐标签评估。"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from . import ai_classify

_LOCK = threading.RLock()
EVAL_STATE = {"running": False, "done": 0, "total": 0, "error": "", "metrics": [], "time": "",
             "cancelled": False, "force_rescore": False, "reused": 0, "computed": 0}
GEN_STATE = {"running": False, "done": 0, "total": 0, "error": "", "added": 0, "labels": [], "time": ""}

MIN_POSITIVE_SAMPLES = 10
MIN_NEGATIVE_SAMPLES = 10
MIN_SUGGESTED_PRECISION = 0.80
MIN_SUGGESTED_RECALL = 0.25
MIN_SUGGESTED_TRUE_POSITIVES = 5
MIN_F05_GAIN = 0.03

# 校准曲线：0.30 → 0.60 步长 0.02
CURVE_STEPS = [round(0.30 + i * 0.02, 2) for i in range(16)]


def _curve_points(rows):
    """逐标签校准曲线：每个候选阈值下的 precision / recall / tp。"""
    points = []
    for t in CURVE_STEPS:
        st = _threshold_stats(rows, t)
        points.append({
            "t": t,
            "p": st["precision"],
            "r": st["recall"],
            "tp": st["tp"],
        })
    return points


def _path(data_dir):
    return Path(data_dir) / "ai-validation.json"


def load(data_dir):
    path = _path(data_dir)
    if not path.exists():
        return {"version": 1, "items": [], "metrics": [], "updated_at": ""}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {"version": 1, "items": []}
    except Exception:
        return {"version": 1, "items": [], "metrics": [], "updated_at": ""}


def save(data_dir, value):
    path = _path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    value["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fd, temp = tempfile.mkstemp(prefix=".ai-validation-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def generate_candidates(db, labels, data_dir, per_kind=30):
    """追加一轮正/负候选；保留旧轮次及人工结果，不重复抽取同一标签图片。"""
    labels = [str(x).strip() for x in labels if str(x).strip()]
    rows = []
    cursor = 0
    while True:
        page = [dict(r) for r in db.image_records_after(cursor, limit=500)]
        if not page:
            break
        cursor = int(page[-1]["id"])
        rows.extend(r for r in page if r.get("status") == "active")
    with _LOCK:
        data = load(data_dir)
        items = list(data.get("items", []))
        previous = {(str(x.get("label")), int(x.get("image_id") or 0)): x for x in items}
        current_round = max([int(x.get("round") or 1) for x in items] or [0])
        next_round = current_round + 1
        added = 0
        for label in labels:
            available = [row for row in rows if (label, int(row["id"])) not in previous]
            positives = []
            for row in available:
                tags = {t.strip() for t in str(row.get("tags") or "").split(",") if t.strip()}
                if label in tags and len(positives) < per_kind:
                    positives.append((row, True, "model_positive_candidate"))
                if len(positives) >= per_kind:
                    break
            positive_ids = {int(x[0]["id"]) for x in positives}
            # 历史标签不足时补足待发现候选；仍需人工确认，不视为机器真值。
            for row in _spread_rows([x for x in available if int(x["id"]) not in positive_ids], per_kind):
                if len(positives) >= per_kind:
                    break
                positives.append((row, None, "discovery_candidate")); positive_ids.add(int(row["id"]))
            negatives = []
            negative_pool = []
            for row in available:
                tags = {t.strip() for t in str(row.get("tags") or "").split(",") if t.strip()}
                if int(row["id"]) not in positive_ids and label not in tags:
                    negative_pool.append(row)
            negatives = [(row, False, "contrast_candidate") for row in _spread_rows(negative_pool, per_kind)]
            for candidates in (positives, negatives):
                for row, suggested, source in candidates:
                    key = (label, int(row["id"]))
                    if key in previous:
                        continue
                    item = {
                        "label": label,
                        "image_id": int(row["id"]),
                        "file_path": str(row.get("file_path") or ""),
                        "suggested": suggested,
                        "expected": None,
                        "reviewed": False,
                        "score": None,
                        "source": source,
                        "round": next_round,
                    }
                    items.append(item)
                    previous[key] = item
                    added += 1
        if not added:
            return summary(data)
        history = list(data.get("round_history") or [])
        history.append({
            "round": next_round,
            "labels": list(labels),
            "added": added,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        data.update(version=2, items=items, metrics=[], round_history=history)
        save(data_dir, data)
    return summary(data)


def generate_stratified_candidates(
    db, labels, data_dir, library_dir, cfg, per_label=18, high_frequency_limit=5,
    explicit=False,
):
    """按高分、阈值附近和阈值下方三层追加候选，适合后续精确率优化。

    explicit=False：labels 为全部标签，自动选取高频 + 稀缺标签；
    explicit=True ：labels 为指定标签列表，只对它们生成（稀缺标签补样本用）。
    """
    labels = [str(x).strip() for x in labels if str(x).strip()]
    rows = []
    cursor = 0
    while True:
        page = [dict(r) for r in db.image_records_after(cursor, limit=500)]
        if not page:
            break
        cursor = int(page[-1]["id"])
        rows.extend(r for r in page if r.get("status") == "active")

    with _LOCK:
        initial = load(data_dir)
    if int(summary(initial).get("pending") or 0):
        raise ValueError("请先完成当前待复核样本，再生成下一轮候选。")

    previous = {
        (str(x.get("label") or ""), int(x.get("image_id") or 0))
        for x in initial.get("items", [])
    }
    reviewed_positive = {
        str(x.get("label") or ""): int(x.get("positive") or 0)
        for x in summary(initial).get("label_stats", [])
    }
    hit_counts = {label: 0 for label in labels}
    row_tags = {}
    for row in rows:
        tags = {x.strip() for x in str(row.get("tags") or "").split(",") if x.strip()}
        row_tags[int(row["id"])] = tags
        for label in tags & set(labels):
            hit_counts[label] += 1
    high_frequency = [
        label for label in sorted(labels, key=lambda x: (-hit_counts.get(x, 0), x))
        if hit_counts.get(label, 0) > 0
    ][:max(0, int(high_frequency_limit or 0))]
    scarce = [label for label in labels if reviewed_positive.get(label, 0) < MIN_POSITIVE_SAMPLES]
    if explicit:
        target_labels = list(dict.fromkeys(labels))
    else:
        target_labels = list(dict.fromkeys(high_frequency + scarce))
        if not target_labels:
            target_labels = high_frequency or labels[:max(1, int(high_frequency_limit or 1))]

    per_label = max(3, int(per_label or 18))
    pool_each = max(18, per_label * 2)
    plans = {}
    unique_rows = {}
    for label in target_labels:
        available = [r for r in rows if (label, int(r["id"])) not in previous]
        positives = [r for r in available if label in row_tags.get(int(r["id"]), set())]
        negatives = [r for r in available if label not in row_tags.get(int(r["id"]), set())]
        pool = _spread_rows(positives, pool_each) + _spread_rows(negatives, pool_each)
        deduped = []
        seen = set()
        for row in pool:
            image_id = int(row["id"])
            if image_id not in seen:
                deduped.append(row); seen.add(image_id); unique_rows[image_id] = row
        plans[label] = deduped

    GEN_STATE.update(
        running=True, done=0, total=len(unique_rows), error="", added=0,
        labels=target_labels, time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    analyses = {}
    try:
        for index, (image_id, row) in enumerate(unique_rows.items(), 1):
            path = Path(library_dir) / str(row.get("file_path") or "")
            analyses[image_id] = ai_classify.clip_analyze(path, cfg) if path.is_file() else {
                "ok": False, "scores": [], "error": "图片文件不存在",
            }
            GEN_STATE["done"] = index

        model = cfg.get("model") or {}
        default_threshold = float(model.get("threshold") or 0.42)
        strict = model.get("strict_thresholds") or {}
        selected = []
        for label in target_labels:
            threshold = float(strict.get(label, default_threshold))
            scored = []
            for row in plans.get(label, []):
                result = analyses.get(int(row["id"])) or {}
                score_row = next((x for x in result.get("scores", []) if x.get("tag") == label), None)
                if score_row is not None:
                    scored.append((row, float(score_row.get("score") or 0), threshold))
            used = set()
            quota_high = (per_label + 2) // 3
            quota_boundary = (per_label - quota_high + 1) // 2
            quota_negative = per_label - quota_high - quota_boundary

            def take(candidates, count, source):
                if count <= 0:
                    return
                for row, score, limit in candidates:
                    image_id = int(row["id"])
                    if image_id in used:
                        continue
                    selected.append((label, row, score, limit, source))
                    used.add(image_id)
                    if sum(1 for x in selected if x[0] == label and x[4] == source) >= count:
                        break

            high = sorted((x for x in scored if x[1] >= x[2]), key=lambda x: x[1], reverse=True)
            boundary = sorted(scored, key=lambda x: (abs(x[1] - x[2]), -x[1]))
            hard_negative = sorted((x for x in scored if x[1] < x[2]), key=lambda x: x[1], reverse=True)
            take(high, quota_high, "high_score_candidate")
            take(boundary, quota_boundary, "boundary_candidate")
            take(hard_negative, quota_negative, "hard_negative_candidate")
            remaining = sorted(scored, key=lambda x: x[1], reverse=True)
            for row, score, limit in remaining:
                if len(used) >= per_label:
                    break
                image_id = int(row["id"])
                if image_id not in used:
                    selected.append((label, row, score, limit, "discovery_candidate"))
                    used.add(image_id)

        with _LOCK:
            data = load(data_dir)
            items = list(data.get("items", []))
            latest_previous = {
                (str(x.get("label") or ""), int(x.get("image_id") or 0)) for x in items
            }
            current_round = max([int(x.get("round") or 1) for x in items] or [0])
            next_round = current_round + 1
            added = 0
            for label, row, score, threshold, source in selected:
                key = (label, int(row["id"]))
                if key in latest_previous:
                    continue
                items.append({
                    "label": label,
                    "image_id": int(row["id"]),
                    "file_path": str(row.get("file_path") or ""),
                    "suggested": score >= threshold,
                    "expected": None,
                    "reviewed": False,
                    "score": score,
                    "source": source,
                    "stratum": source,
                    "round": next_round,
                })
                latest_previous.add(key); added += 1
            if not added:
                raise ValueError("图库中没有可追加的新候选图片。")
            history = list(data.get("round_history") or [])
            history.append({
                "round": next_round, "labels": target_labels, "added": added,
                "strategy": "score_stratified", "per_label": per_label,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            data.update(version=3, items=items, metrics=[], round_history=history)
            save(data_dir, data)
        GEN_STATE.update(running=False, added=added, error="", time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        return summary(data)
    except Exception as exc:
        GEN_STATE.update(running=False, error=str(exc), time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        raise


def _spread_rows(rows, limit):
    """从完整图库均匀取样，避免每轮候选集中在最早入库的一小段图片。"""
    rows = list(rows)
    limit = max(0, int(limit or 0))
    if len(rows) <= limit:
        return rows
    return [rows[min(len(rows) - 1, int((index + 0.5) * len(rows) / limit))] for index in range(limit)]


def reset(db, labels, data_dir, per_kind=30):
    """清空验证集并从第一轮重新生成候选；旧数据备份为 archive（保留最近 3 份）。"""
    import shutil
    path = _path(data_dir)
    if path.exists():
        archive = Path(data_dir) / ("ai-validation.archive-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
        try:
            shutil.copy2(path, archive)
        except Exception:
            pass
        archives = sorted(Path(data_dir).glob("ai-validation.archive-*.json"))
        for stale in archives[:-3]:
            try:
                stale.unlink()
            except Exception:
                pass
    EVAL_STATE.update(running=False, done=0, total=0, error="", metrics=[], time="",
                      cancelled=False, reused=0, computed=0)
    with _LOCK:
        save(data_dir, {"version": 3, "items": [], "metrics": [], "round_history": []})
        if not labels:
            return summary(load(data_dir))
        return generate_candidates(db, labels, data_dir, per_kind=per_kind)


def review(data_dir, label, image_id, expected):
    with _LOCK:
        data = load(data_dir)
        found = False
        for item in data.get("items", []):
            if str(item.get("label")) == str(label) and int(item.get("image_id") or 0) == int(image_id):
                item["expected"] = bool(expected)
                item["reviewed"] = True
                found = True
                break
        if not found:
            raise ValueError("验证样本不存在，请先生成候选集。")
        save(data_dir, data)
        return summary(data)


def summary(data, cfg=None):
    items = data.get("items", [])
    reviewed = [x for x in items if x.get("reviewed")]
    labels = sorted({str(x.get("label") or "") for x in items if x.get("label")})
    label_stats = []
    for label in labels:
        subset = [x for x in items if x.get("label") == label]
        done = [x for x in subset if x.get("reviewed")]
        label_stats.append({"label": label, "total": len(subset), "reviewed": len(done),
                            "positive": sum(1 for x in done if x.get("expected") is True),
                            "negative": sum(1 for x in done if x.get("expected") is False)})
    metrics = [_enrich_metric(x, items, cfg) for x in (data.get("metrics") or [])]
    rounds = max([int(x.get("round") or 1) for x in items] or [0])
    return {
        "total": len(items), "reviewed": len(reviewed), "pending": len(items) - len(reviewed),
        "positive": sum(1 for x in reviewed if x.get("expected") is True),
        "negative": sum(1 for x in reviewed if x.get("expected") is False),
        "metrics": metrics, "updated_at": data.get("updated_at") or "", "rounds": rounds,
        "applicable_thresholds": sum(1 for x in metrics if x.get("recommendation") == "apply"),
        "label_stats": label_stats,
        "generation": dict(GEN_STATE),
    }


def next_item(data, label="", after_id=0):
    items = data.get("items", [])
    if label:
        items = [x for x in items if str(x.get("label")) == str(label)]
    pending = [x for x in items if not x.get("reviewed")]
    if after_id:
        return next((x for x in pending if int(x.get("image_id") or 0) > int(after_id)), pending[0] if pending else None)
    return pending[0] if pending else None


def _best_threshold(rows, default):
    if not rows:
        return default
    candidates = sorted({round(float(x[0]), 4) for x in rows} | {round(float(default), 4)})
    best = (float(default), -1.0)
    for threshold in candidates:
        stats = _threshold_stats(rows, threshold)
        if (
            stats["precision"] < MIN_SUGGESTED_PRECISION
            or stats["recall"] < MIN_SUGGESTED_RECALL
            or stats["tp"] < MIN_SUGGESTED_TRUE_POSITIVES
        ):
            continue
        f05 = stats["f05"]
        if f05 > best[1] or (f05 == best[1] and abs(threshold - default) < abs(best[0] - default)):
            best = (threshold, f05)
    return best[0]


def _threshold_stats(rows, threshold):
    tp = fp = fn = tn = 0
    for score, expected in rows:
        predicted = float(score) >= float(threshold)
        tp += int(predicted and expected); fp += int(predicted and not expected)
        fn += int(not predicted and expected); tn += int(not predicted and not expected)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    beta2 = 0.25
    f05 = (1 + beta2) * precision * recall / (beta2 * precision + recall) if precision + recall else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(precision, 4), "recall": round(recall, 4),
        "f1": round(f1, 4), "f05": round(f05, 4),
    }


def _compute_metrics(items, cfg=None):
    """按当前配置与当前人工样本计算逐标签指标与建议阈值（评估与渲染共用同一口径）。"""
    model = (cfg or {}).get("model") or {}
    default = float(model.get("threshold") or 0.42)
    strict = model.get("strict_thresholds") or {}
    metrics = []
    for label in ai_classify.get_label_names(cfg):
        label_items = [x for x in items if x.get("reviewed") and x.get("label") == label]
        # 样本分布 = 已复核且预期明确的项（不要求已有分数）；指标 = 已评分子集
        reviewed_items = [x for x in label_items if x.get("expected") is not None]
        scored_items = [x for x in reviewed_items if x.get("score") is not None]
        threshold = float(strict.get(label, default))
        rows = [(float(x["score"]), bool(x.get("expected"))) for x in scored_items]
        if rows:
            calculated = _threshold_stats(rows, threshold)
            suggested_threshold = _best_threshold(rows, threshold)
        else:
            calculated = _threshold_stats([], threshold)
            suggested_threshold = threshold
        metrics.append({
            "label": label, "samples": len(reviewed_items),
            "scored": len(scored_items),
            "positive": sum(1 for x in reviewed_items if x.get("expected") is True),
            "negative": sum(1 for x in reviewed_items if x.get("expected") is False),
            "precision": calculated["precision"], "recall": calculated["recall"],
            "f1": calculated["f1"], "f05": calculated["f05"],
            "threshold": threshold,
            "suggested_threshold": suggested_threshold,
            "curve": _curve_points(rows) if rows else [],
        })
    return metrics
def _enrich_metric(metric, items, cfg=None):
    """渲染层实时重算：阈值/统计/建议均基于当前人工样本与当前模型配置，保证页面与评估结果自洽。"""
    result = dict(metric)
    label = str(result.get("label") or "")
    label_items = [
        x for x in items
        if x.get("reviewed") and x.get("label") == label and x.get("expected") is not None
    ]
    positive = sum(1 for x in label_items if x.get("expected") is True)
    negative = len(label_items) - positive
    rows = [
        (float(x["score"]), bool(x.get("expected")))
        for x in label_items if x.get("score") is not None
    ]
    if not rows:
        # 已复核但无分数：提示重新计算指标（评估会补分）
        result.update(
            samples=len(label_items), positive=positive, negative=negative,
            precision=0.0, recall=0.0, f1=0.0, f05=0.0,
            recommendation="collect",
            recommendation_text="已复核 " + str(len(label_items)) + " 条，需重新计算指标",
        )
        return result
    if positive < MIN_POSITIVE_SAMPLES or negative < MIN_NEGATIVE_SAMPLES:
        result.update(
            samples=len(label_items), positive=positive, negative=negative,
            recommendation="collect", recommendation_text="继续补充正负样本",
        )
        return result
    model = (cfg or {}).get("model") or {}
    default = float(model.get("threshold", result.get("threshold", 0.42) if cfg is None else 0.42))
    strict = model.get("strict_thresholds") or {}
    current_threshold = float(strict.get(label, default))
    current = _threshold_stats(rows, current_threshold)
    suggested_threshold = _best_threshold(rows, current_threshold)
    suggested = _threshold_stats(rows, suggested_threshold)
    result.update(
        samples=len(label_items), positive=positive, negative=negative,
        threshold=current_threshold,
        suggested_threshold=suggested_threshold,
        precision=current["precision"],
        recall=current["recall"],
        f1=current["f1"],
        f05=current["f05"],
        suggested_precision=suggested["precision"],
        suggested_recall=suggested["recall"],
        suggested_f1=suggested["f1"],
        suggested_f05=suggested["f05"],
        curve=_curve_points(rows),
    )
    current_f05 = current["f05"]
    if (
        suggested["precision"] >= MIN_SUGGESTED_PRECISION
        and suggested["recall"] >= MIN_SUGGESTED_RECALL
        and suggested["tp"] >= MIN_SUGGESTED_TRUE_POSITIVES
        and suggested["f05"] >= current_f05 + MIN_F05_GAIN
    ):
        result.update(recommendation="apply", recommendation_text="建议应用")
    else:
        result.update(recommendation="keep", recommendation_text="暂时保持")
    return result


def _save_evaluation(data_dir, metrics, score_updates):
    """合并评估输出，同时保留评估期间新增的人工复核字段。"""
    with _LOCK:
        latest = load(data_dir)
        for item in latest.get("items", []):
            key = (str(item.get("label") or ""), int(item.get("image_id") or 0))
            if key in score_updates:
                item["score"] = score_updates[key]
        latest["metrics"] = metrics
        save(data_dir, latest)


def _evaluate(db, library_dir, cfg, data_dir):
    global EVAL_STATE
    data = load(data_dir)
    items = [x for x in data.get("items", []) if x.get("reviewed")]
    EVAL_STATE.update(running=True, done=0, total=len(items), error="", metrics=[],
                      cancelled=False, reused=0, computed=0)
    score_updates = {}
    # 复用已有分数（模型/阈值未变时无需重算）；缺分数的样本走批量推理
    to_compute = []
    for item in items:
        if not EVAL_STATE.get("force_rescore") and item.get("score") is not None:
            EVAL_STATE["reused"] = int(EVAL_STATE.get("reused") or 0) + 1
            continue
        image_id = int(item.get("image_id") or 0)
        row = db.get_image_full(image_id)
        path = Path(library_dir) / str((row or {}).get("file_path") or "")
        if not path.is_file():
            item["score"] = None
            score_updates[(str(item.get("label") or ""), image_id)] = None
            continue
        to_compute.append((item, image_id, path))
    batch_size = 8
    for start in range(0, len(to_compute), batch_size):
        if EVAL_STATE.get("cancelled"):
            break
        chunk = to_compute[start:start + batch_size]
        results = ai_classify.clip_analyze_batch(
            [p for _, _, p in chunk], cfg, batch_size=batch_size,
        )
        for k, (item, image_id, _path) in enumerate(chunk):
            result = results.get(k) or {}
            score_row = next(
                (x for x in result.get("scores", []) if x.get("tag") == item.get("label")), None
            )
            item["score"] = float(score_row.get("score")) if score_row else None
            score_updates[(str(item.get("label") or ""), image_id)] = item["score"]
            EVAL_STATE["computed"] = int(EVAL_STATE.get("computed") or 0) + 1
        EVAL_STATE["done"] = int(EVAL_STATE.get("done") or 0) + len(chunk)
    metrics = _compute_metrics(items, cfg)
    if EVAL_STATE.get("cancelled"):
        EVAL_STATE.update(running=False, error="已取消", metrics=[])
        return
    # 评估可能持续数十秒；结束时重新读取人工结果，避免覆盖评估期间的新复核。
    _save_evaluation(data_dir, metrics, score_updates)
    # 评估可能耗时较长；用保存后的最新样本重算一次，纳入评估期间新增的人工复核。
    latest = load(data_dir)
    final_metrics = _compute_metrics(latest.get("items", []), cfg)
    with _LOCK:
        data2 = load(data_dir)
        data2["metrics"] = final_metrics
        save(data_dir, data2)
    EVAL_STATE.update(running=False, metrics=final_metrics, time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


def start_evaluation(db, library_dir, cfg, data_dir):
    if EVAL_STATE.get("running"):
        return False
    def run():
        evaluate(db, library_dir, cfg, data_dir)
    threading.Thread(target=run, name="ai-validation", daemon=True).start()
    return True


def evaluate(db, library_dir, cfg, data_dir):
    """同步执行验证集评估，供统一后台重任务队列调用。"""
    try:
        _evaluate(db, library_dir, cfg, data_dir)
        return dict(EVAL_STATE)
    except Exception as exc:
        EVAL_STATE.update(running=False, error=str(exc), time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        raise
