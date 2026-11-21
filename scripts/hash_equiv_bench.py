# -*- coding: utf-8 -*-
"""C1/C6 等价性对拍（在 NAS 容器内运行，只读图库，不写库、不联网）。

- C1：全分辨率双哈希 vs draft 512 后双哈希（pHash/dHash 逐位一致率），
  draft(None) 与 draft('RGB') 两种模式分别对拍，供 image_meta 切换决策。
- C6：纯 Python DCT vs numpy 矩阵乘 DCT（同一解码输入下 pHash 逐位一致率）。

用法：python /tmp/hash_equiv_bench.py [--library /data/library] [--sample 1000] [--big 100]
结果 JSON 打到 stdout，并写 /tmp/hash_equiv_result.json。
"""
import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, '/app')

from PIL import Image  # noqa: E402


def pick_files(root, sample_n, big_n, seed):
    files = [p for p in root.rglob('*')
             if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif')]
    # 按体积降序取头部（大图最能触发 draft，也最能暴露哈希漂移），其余随机补足
    files.sort(key=lambda p: p.stat().st_size, reverse=True)
    big = files[:big_n]
    rest = files[big_n:]
    random.Random(seed).shuffle(rest)
    return big + rest[:max(0, sample_n - len(big))]


def perceptual_hash_np(image, cosine_table, hash_size=8, highfreq_factor=4):
    """与 app.phash.perceptual_hash 完全同构，仅把双重循环 DCT 换成两次矩阵乘。"""
    import numpy as np
    size = hash_size * highfreq_factor
    gray = image.convert('L').resize((size, size), Image.Resampling.LANCZOS)
    if hasattr(gray, 'get_flattened_data'):
        pixels = list(gray.get_flattened_data())
    else:
        pixels = list(gray.getdata())
    P = np.asarray(pixels, dtype=np.float64).reshape(size, size)
    C = np.asarray(cosine_table, dtype=np.float64)
    coefs = (C @ P @ C.T).ravel()
    midpoint = float(np.median(coefs))
    value = 0
    for c in coefs:
        value = (value << 1) | int(c > midpoint)
    return f'{value:0{hash_size * hash_size // 4}x}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--library', default='/data/library')
    ap.add_argument('--sample', type=int, default=1000)
    ap.add_argument('--big', type=int, default=100)
    ap.add_argument('--seed', type=int, default=42)
    args = ap.parse_args()

    from app.phash import _cosine_table, difference_hash, hamming_distance, perceptual_hash
    cosine = _cosine_table(32, 8)

    sample = pick_files(Path(args.library), args.sample, args.big, args.seed)
    r = {
        'n': 0, 'errors': 0, 'format_errors': 0,
        'draft_none_engaged': 0, 'draft_rgb_engaged': 0,
        'c1_none_p_match': 0, 'c1_none_d_match': 0,
        'c1_rgb_p_match': 0, 'c1_rgb_d_match': 0,
        'c1_engaged_n': 0, 'c1_engaged_p_match': 0, 'c1_engaged_d_match': 0,
        'c6_match': 0,
        't_full_ms': [], 't_none_ms': [], 't_rgb_ms': [],
        't_hash_py_ms': [], 't_hash_np_ms': [],
        'mismatch_examples': [],
    }

    for path in sample:
        try:
            # A：全分辨率（生产现状）
            t0 = time.perf_counter()
            with Image.open(path) as a:
                size0 = a.size
                t_h0 = time.perf_counter()
                pa = perceptual_hash(a)
                da = difference_hash(a)
                t_hash_py = (time.perf_counter() - t_h0) * 1000
                t_h1 = time.perf_counter()
                pc = perceptual_hash_np(a, cosine)
                t_hash_np = (time.perf_counter() - t_h1) * 1000
            t_full = (time.perf_counter() - t0) * 1000

            # B1：draft(None, 512)（不动像素模式）
            t0 = time.perf_counter()
            with Image.open(path) as b1:
                b1.draft(None, (512, 512))
                engaged1 = (b1.size != size0)
                pb1 = perceptual_hash(b1)
                db1 = difference_hash(b1)
            t_none = (time.perf_counter() - t0) * 1000

            # B2：draft('RGB', 512)
            t0 = time.perf_counter()
            with Image.open(path) as b2:
                b2.draft('RGB', (512, 512))
                engaged2 = (b2.size != size0)
                pb2 = perceptual_hash(b2)
                db2 = difference_hash(b2)
            t_rgb = (time.perf_counter() - t0) * 1000
        except Exception as exc:
            if isinstance(exc, Image.UnidentifiedImageError):
                r['format_errors'] += 1
            else:
                r['errors'] += 1
                r['mismatch_examples'].append({'file': str(path), 'error': str(exc)[:120]})
            continue

        r['n'] += 1
        r['draft_none_engaged'] += int(engaged1)
        r['draft_rgb_engaged'] += int(engaged2)
        p_match = (pa == pb1)
        d_match = (da == db1)
        r['c1_none_p_match'] += int(p_match)
        r['c1_none_d_match'] += int(d_match)
        r['c1_rgb_p_match'] += int(pa == pb2)
        r['c1_rgb_d_match'] += int(da == db2)
        r['c6_match'] += int(pa == pc)
        if engaged1:
            r['c1_engaged_n'] += 1
            r['c1_engaged_p_match'] += int(p_match)
            r['c1_engaged_d_match'] += int(d_match)
        r['t_full_ms'].append(t_full)
        r['t_none_ms'].append(t_none)
        r['t_rgb_ms'].append(t_rgb)
        r['t_hash_py_ms'].append(t_hash_py)
        r['t_hash_np_ms'].append(t_hash_np)
        if not (p_match and d_match) and len(r['mismatch_examples']) < 5:
            r['mismatch_examples'].append({
                'file': str(path), 'size': list(size0), 'drafted_size': list(b1.size),
                'engaged': engaged1,
                'p_changed': not p_match, 'd_changed': not d_match,
                'p_hamming_vs_none': hamming_distance(pa, pb1),
                'p_hamming_vs_rgb': hamming_distance(pa, pb2),
            })

    def _sum(key):
        vals = r.get(key) or []
        return {
            'avg': round(statistics.mean(vals), 2) if vals else None,
            'p50': round(statistics.median(vals), 2) if vals else None,
            'max': round(max(vals), 2) if vals else None,
        }

    summary = {k: v for k, v in r.items() if not k.endswith('_ms')}
    summary['timing_ms'] = {k: _sum(k) for k in
                            ('t_full_ms', 't_none_ms', 't_rgb_ms', 't_hash_py_ms', 't_hash_np_ms')}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    Path('/tmp/hash_equiv_result.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
