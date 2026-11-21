import math
import statistics
from functools import lru_cache

try:
    import numpy as _np
except ImportError:  # 运行时硬依赖；个别测试环境可能缺失，缺失时回退纯 Python DCT
    _np = None

@lru_cache(maxsize=4)
def _cosine_table(size, hash_size):
    return tuple(
        tuple(
            math.cos(math.pi * frequency * (2 * position + 1) / (2 * size))
            for position in range(size)
        )
        for frequency in range(hash_size)
    )


def perceptual_hash(image, hash_size=8, highfreq_factor=4):
    '''Return an ImageHash-compatible pHash.

    DCT 用两次矩阵乘（C @ P @ C.T）计算，单图哈希计算 ~44ms → ~10ms；
    与逐像素循环版在 1000 张存量真实图上逐位一致（2026-11-21 对拍，
    scripts/hash_equiv_bench.py）。numpy 缺失时回退纯 Python 循环，
    结果同构、仅耗时不同。
    '''
    from PIL import Image

    size = hash_size * highfreq_factor
    grayscale = image.convert('L').resize(
        (size, size),
        Image.Resampling.LANCZOS,
    )
    if hasattr(grayscale, 'get_flattened_data'):
        pixels = tuple(grayscale.get_flattened_data())
    else:
        pixels = tuple(grayscale.getdata())
    cosine = _cosine_table(size, hash_size)

    if _np is not None:
        P = _np.asarray(pixels, dtype=_np.float64).reshape(size, size)
        C = _np.asarray(cosine, dtype=_np.float64)
        coefficients = (C @ P @ C.T).ravel()
        midpoint = float(_np.median(coefficients))
        value = 0
        for coefficient in coefficients:
            value = (value << 1) | int(coefficient > midpoint)
        return f'{value:0{hash_size * hash_size // 4}x}'

    vertical = []
    for frequency_y in range(hash_size):
        weights = cosine[frequency_y]
        vertical.append(tuple(
            sum(pixels[y * size + x] * weights[y] for y in range(size))
            for x in range(size)
        ))

    coefficients = []
    for frequency_y in range(hash_size):
        row = vertical[frequency_y]
        for frequency_x in range(hash_size):
            weights = cosine[frequency_x]
            coefficients.append(sum(row[x] * weights[x] for x in range(size)))

    midpoint = statistics.median(coefficients)
    value = 0
    for coefficient in coefficients:
        value = (value << 1) | int(coefficient > midpoint)
    return f'{value:0{hash_size * hash_size // 4}x}'


def hamming_distance(left, right):
    return (int(left, 16) ^ int(right, 16)).bit_count()


def similar_hash_pairs(records, phash_threshold=5, dhash_threshold=6):
    """Return similar record-id pairs using all eight dHash bands.

    Small thresholds use all eight 8-bit dHash bands. Larger thresholds fall
    back to an exhaustive comparison so an 80% policy cannot miss pairs that
    differ in every band. Both pHash and dHash must pass to keep destructive
    cleanup conservative.
    """
    phash_threshold = max(0, int(phash_threshold))
    dhash_threshold = max(0, min(64, int(dhash_threshold)))
    hashes = {}
    buckets = {}
    for record in records:
        image_id = int(record.get("id") or 0)
        phash = str(record.get("phash") or "").strip().lower()
        dhash = str(record.get("dhash") or "").strip().lower()
        if image_id <= 0 or len(phash) != 16 or len(dhash) != 16:
            continue
        try:
            int(phash, 16)
            int(dhash, 16)
        except ValueError:
            continue
        hashes[image_id] = (int(phash, 16), int(dhash, 16))
        for index in range(8):
            band = dhash[index * 2:index * 2 + 2]
            buckets.setdefault((index, band), []).append(image_id)

    if dhash_threshold <= 7:
        candidates = set()
        for ids in buckets.values():
            for left_index in range(len(ids)):
                for right_index in range(left_index + 1, len(ids)):
                    left, right = ids[left_index], ids[right_index]
                    candidates.add((min(left, right), max(left, right)))
    else:
        ids = sorted(hashes)
        candidates = (
            (ids[left_index], ids[right_index])
            for left_index in range(len(ids))
            for right_index in range(left_index + 1, len(ids))
        )

    pairs = []
    candidate_count = 0
    for left, right in candidates:
        candidate_count += 1
        left_phash, left_dhash = hashes[left]
        right_phash, right_dhash = hashes[right]
        if (
            (left_phash ^ right_phash).bit_count() <= phash_threshold
            and (left_dhash ^ right_dhash).bit_count() <= dhash_threshold
        ):
            pairs.append((left, right))
    return pairs, candidate_count


def difference_hash(image, hash_size=8):
    """差异哈希（dHash）：基于相邻像素亮度差，对水印 / 轻微裁切 / JPEG 更鲁棒。

    与 pHash 互补——pHash 对缩放、轻微拉伸鲁棒，dHash 对整体亮度平移与
    小幅裁切鲁棒。两者 OR 组合可覆盖"加水印 / 裁边"的重复图绕过场景。
    返回与 pHash 同格式的 16 位十六进制字符串（64 位）。
    """
    from PIL import Image

    grayscale = image.convert('L').resize(
        (hash_size + 1, hash_size),
        Image.Resampling.LANCZOS,
    )
    if hasattr(grayscale, 'get_flattened_data'):
        pixels = tuple(grayscale.get_flattened_data())
    else:
        pixels = tuple(grayscale.getdata())
    value = 0
    for y in range(hash_size):
        row = y * (hash_size + 1)
        for x in range(hash_size):
            value = (value << 1) | int(pixels[row + x] > pixels[row + x + 1])
    return f'{value:0{hash_size * hash_size // 4}x}'
