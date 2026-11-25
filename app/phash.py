import math
import statistics
from functools import lru_cache

try:
    import numpy as _np
except ImportError:  # 运行时硬依赖；个别测试环境可能缺失，缺失时回退纯 Python DCT
    _np = None

# M-11：dHash 召回分桶形状。64 位 = BAND_COUNT 个 BAND_BITS-bit band，
# 鸽巢下界 RECALL_GUARANTEE＝BAND_COUNT-1（差异 ≤ 该值时必有 ≥1 个 band 相同）。
# 改这几个数必须同步 similar_hash_pairs 的召回完备性论证，勿只改一处。
HASH_BITS = 64
HASH_HEX_LEN = HASH_BITS // 4
BAND_BITS = 4
BAND_COUNT = HASH_BITS // BAND_BITS
RECALL_GUARANTEE = BAND_COUNT - 1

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
    """Return similar record-id pairs using the dHash band buckets.

    召回按鸽巢原理分 band：64 位 dHash 切成 BAND_COUNT 个 BAND_BITS-bit band
    （16 × 4），两串差异 ≤ RECALL_GUARANTEE(=BAND_COUNT-1) 位时至多打散
    BAND_COUNT-1 个 band，必有 ≥1 个 band 完全相同，因此在同一 (index, band)
    桶里一定相遇。M-11 前是 8 × 8-bit，只在阈值 ≤7 时成立，而 config 默认
    dhash_distance=12 落不进召回、只能靠穷举兜底——候选集因此是 O(N²)。
    切成 4-bit 后默认阈值走桶路径，≤ RECALL_GUARANTEE 都保持完备；再高则鸽巢
    不再保证同桶，退回穷举比较。精度由逐对校验保证，分桶只决定候选多少。
    """
    phash_threshold = max(0, int(phash_threshold))
    dhash_threshold = max(0, min(64, int(dhash_threshold)))
    hashes = {}
    buckets = {}
    for record in records:
        image_id = int(record.get("id") or 0)
        phash = str(record.get("phash") or "").strip().lower()
        dhash = str(record.get("dhash") or "").strip().lower()
        if image_id <= 0 or len(phash) != HASH_HEX_LEN or len(dhash) != HASH_HEX_LEN:
            continue
        try:
            int(phash, 16)
            int(dhash, 16)
        except ValueError:
            continue
        hashes[image_id] = (int(phash, 16), int(dhash, 16))
        for index in range(BAND_COUNT):
            buckets.setdefault((index, dhash[index]), []).append(image_id)

    if dhash_threshold <= RECALL_GUARANTEE:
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
    # band 分支的候选来自 set，遍历序随哈希种子变化；排序后返回，
    # 保证同库同配置的扫描结果可复现（对拍/回归断言都依赖这点）。
    return sorted(pairs), candidate_count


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
