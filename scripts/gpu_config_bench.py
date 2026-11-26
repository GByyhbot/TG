# -*- coding: utf-8 -*-
"""G2 GPU compile 配置实测选型（在 NAS 容器内运行，每次 exec 跑一个配置）。

三组配置：
  (a) 现状等价：仅 CACHE_DIR（独立缓存目录，不读不写生产 /data/ov_cache）
  (b) INFERENCE_PRECISION_HINT=f16
  (c) PERFORMANCE_HINT=THROUGHPUT + NUM_STREAMS=2

每组输出：编译耗时、单图推理延迟 mean/p50/min/max、cgroup 内存水位；
embedding 存 /tmp/g2_<tag>_embs.npy，--compare 模式做 (b)/(c) 对 (a) 的
分数漂移与阈值翻转统计。全部走生产同款预处理（app.ai_classify._preprocess_crops）
与 OVSession 适配器。

用法：
  python /tmp/gpu_config_bench.py --tag a|b|c [--samples 100]
  python /tmp/gpu_config_bench.py --compare
"""
import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, '/app')

PROPS = {
    'a': {},
    'b': {'INFERENCE_PRECISION_HINT': 'f16'},
    'c': {'PERFORMANCE_HINT': 'THROUGHPUT', 'NUM_STREAMS': '2'},
}


def pick_files(root, n, seed):
    files = [p for p in root.rglob('*')
             if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif')]
    random.Random(seed).shuffle(files)
    return files[:n]


def cgroup_memory():
    try:
        cur = int(Path('/sys/fs/cgroup/memory.current').read_text())
        mx = int(Path('/sys/fs/cgroup/memory.max').read_text())
        return cur, mx
    except Exception:
        return None, None


def run_config(args):
    import numpy as np
    import openvino as ov
    import yaml
    from app.ai_classify import _preprocess_crops, _prompt_layout
    from app.model_runtime import OVSession

    cfg = (yaml.safe_load(Path(args.config).read_text(encoding='utf-8')) or {}).get('ai_classify') or {}
    names, spans, total, negative = _prompt_layout(cfg)
    labels = np.load(args.labels)
    if labels.shape[0] != total:
        print(json.dumps({'fatal': f'labels 行数 {labels.shape[0]} != 配置行数 {total}'}))
        return

    crops = []
    for p in pick_files(Path(args.library), args.samples, args.seed):
        c = _preprocess_crops(str(p), 'single')
        if c:
            crops.append(c[0])
    if len(crops) < 10:
        print(json.dumps({'fatal': f'有效预处理样本不足：{len(crops)}'}))
        return

    cur, mx = cgroup_memory()
    headroom = (mx - cur) if (mx and mx > 0) else None
    if headroom is not None and headroom < 350_000_000:
        print(json.dumps({'fatal': f'cgroup 余量不足 {headroom}B，跳过 {args.tag} 以防 OOM 误伤主进程'}))
        return

    props = dict(PROPS[args.tag])
    cache_dir = Path('/data') / f'g2_cache_{args.tag}'
    props['CACHE_DIR'] = str(cache_dir)

    t0 = time.perf_counter()
    core = ov.Core()
    compiled = core.compile_model(args.model, 'GPU', props)
    compile_s = time.perf_counter() - t0
    sess = OVSession(compiled)

    for crop in crops[:args.warmup]:
        sess.run(None, {'pixel_values': crop[None, ...]})
    cur2, _ = cgroup_memory()

    lat, embs = [], []
    for crop in crops:
        t = time.perf_counter()
        e = sess.run(None, {'pixel_values': crop[None, ...]})[0]
        lat.append((time.perf_counter() - t) * 1000)
        embs.append(e[0])

    np.save(f'/tmp/g2_{args.tag}_embs.npy', np.asarray(embs, dtype=np.float32))
    meta = {
        'tag': args.tag, 'props': props, 'compile_s': round(compile_s, 2),
        'n': len(lat),
        'latency_ms': {
            'mean': round(statistics.mean(lat), 1),
            'p50': round(statistics.median(lat), 1),
            'min': round(min(lat), 1), 'max': round(max(lat), 1),
        },
        'mem_current_mb': round(cur2 / 1048576, 1) if cur2 else None,
        'mem_before_mb': round(cur / 1048576, 1) if cur else None,
    }
    Path(f'/tmp/g2_{args.tag}_meta.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(meta, ensure_ascii=False, indent=2))


def compare(args):
    import numpy as np
    import yaml
    from app.ai_classify import _prompt_layout

    cfg = (yaml.safe_load(Path(args.config).read_text(encoding='utf-8')) or {}).get('ai_classify') or {}
    names, spans, total, negative = _prompt_layout(cfg)
    m = cfg.get('model') or {}
    neg_scale = float(m.get('negative_scale') or 1.0)
    default_th = float(m.get('threshold') or 0.42)
    strict = {str(k): float(v) for k, v in (m.get('strict_thresholds') or {}).items()}
    thresholds = np.asarray([strict.get(n, default_th) for n in names], dtype=np.float32)
    labels = np.load(args.labels)

    def label_scores(embs):
        e = embs / (np.linalg.norm(embs, axis=1, keepdims=True) + 1e-9)
        sims = e @ labels.T            # (N, rows)
        if negative and sims.shape[1] > max(end for _, end in spans):
            sims = sims - sims[:, -1:] * neg_scale
        out = np.empty((sims.shape[0], len(spans)), dtype=np.float32)
        for i, (s, end) in enumerate(spans):
            out[:, i] = sims[:, s:end].max(axis=1)
        return out

    embs = {t: np.load(f'/tmp/g2_{t}_embs.npy') for t in 'abc'}
    lat = {t: json.loads(Path(f'/tmp/g2_{t}_meta.json').read_text(encoding='utf-8'))
           for t in 'abc'}
    sa = label_scores(embs['a'])

    result = {'latency': {t: {'meta': lat[t]['latency_ms'], 'compile_s': lat[t]['compile_s']}
                          for t in 'abc'}}
    for tag, other in (('b(f16)', 'b'), ('c(throughput)', 'c')):
        sx = label_scores(embs[other])
        d = np.abs(sx - sa)
        pa = sa >= thresholds
        pb = sx >= thresholds
        flips = int((pa != pb).sum())
        flip_labels = {}
        if flips:
            idx = np.argwhere(pa != pb)
            for i, j in idx[:20]:
                key = f'{names[j]}:{float(sa[i, j]):.3f}->{float(sx[i, j]):.3f}'
                flip_labels[key] = flip_labels.get(key, 0) + 1
        top3_a = np.argsort(-sa, axis=1)[:, :3]
        top3_x = np.argsort(-sx, axis=1)[:, :3]
        top3_flips = int(sum(set(a_row) != set(x_row) for a_row, x_row in zip(top3_a, top3_x)))
        result[tag] = {
            'abs_drift': {'max': round(float(d.max()), 5), 'mean': round(float(d.mean()), 6)},
            'strict_threshold_flips': flips,
            'flip_examples': flip_labels,
            'argmax_label_flips': int((sa.argmax(axis=1) != sx.argmax(axis=1)).sum()),
            'top3_set_flips': top3_flips,
            'n_images': int(sa.shape[0]),
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    Path('/tmp/g2_compare.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', choices=['a', 'b', 'c'])
    ap.add_argument('--compare', action='store_true')
    ap.add_argument('--model', default='/data/model/cn_clip_visual.onnx')
    ap.add_argument('--labels', default='/data/model/labels_emb.npy')
    ap.add_argument('--config', default=None)
    ap.add_argument('--library', default='/data/library')
    ap.add_argument('--samples', type=int, default=100)
    ap.add_argument('--warmup', type=int, default=3)
    ap.add_argument('--seed', type=int, default=42)
    args = ap.parse_args()
    if args.config is None:
        # 不在这里重复默认路径：配置位置的单一口径在 app.common（H-04 起是目录挂载）。
        from app.common import config_path

        args.config = str(config_path())
    if args.compare:
        compare(args)
    elif args.tag:
        run_config(args)
    else:
        ap.error('需要 --tag 或 --compare')


if __name__ == '__main__':
    main()
