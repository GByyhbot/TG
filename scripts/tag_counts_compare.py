# -*- coding: utf-8 -*-
"""C7 对拍（在 NAS 容器内运行，只读）：images.tags 逗号拆分计数 vs
image_tag_sources GROUP BY 聚合，验证标签集合与计数逐项一致。

输出两份排序后的完整计数列表是否相等、差异明细（前 20 项）、以及
逐图口径差异统计（split(tags) 集合 != sources 集合的图数）。
"""
import json
import sqlite3
import sys
from collections import Counter

DB = sys.argv[1] if len(sys.argv) > 1 else '/data/collector.db'

conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=30)
conn.execute('PRAGMA busy_timeout=30000')

old = Counter()
for (tags,) in conn.execute("SELECT tags FROM images WHERE status='active' AND tags!=''"):
    for t in str(tags).split(','):
        t = t.strip()
        if t:
            old[t] += 1

new = Counter()
for tag, cnt in conn.execute("""
    SELECT s.tag, COUNT(DISTINCT s.image_id)
    FROM image_tag_sources s
    JOIN images i ON i.id = s.image_id
    WHERE i.status='active' AND s.tag != ''
    GROUP BY s.tag"""):
    new[str(tag)] = int(cnt)

# 逐图口径差异（信息项）：images.tags 拆分集合 vs image_tag_sources 集合
mismatch_images = []
n_checked = 0
for image_id, tags in conn.execute("SELECT id, tags FROM images WHERE status='active' AND tags!=''"):
    split_set = {t.strip() for t in str(tags).split(',') if t.strip()}
    src_rows = conn.execute(
        "SELECT DISTINCT tag FROM image_tag_sources WHERE image_id=?", (image_id,)).fetchall()
    src_set = {str(t) for (t,) in src_rows if str(t)}
    n_checked += 1
    if split_set != src_set:
        mismatch_images.append({'image_id': image_id, 'tags_only': sorted(split_set - src_set)[:5],
                                'sources_only': sorted(src_set - split_set)[:5]})
        if len(mismatch_images) >= 20:
            break

old_items = sorted(old.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
new_items = sorted(new.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)

result = {
    'db': DB,
    'old_tag_kinds': len(old_items), 'new_tag_kinds': len(new_items),
    'old_total': sum(old.values()), 'new_total': sum(new.values()),
    'lists_identical': old_items == new_items,
    'only_in_old': [{'tag': k, 'count': old[k]} for k in (old.keys() - new.keys())][:20],
    'only_in_new': [{'tag': k, 'count': new[k]} for k in (new.keys() - old.keys())][:20],
    'count_diff': [{'tag': k, 'old': old[k], 'new': new[k]}
                   for k in (old.keys() & new.keys()) if old[k] != new[k]][:20],
    'per_image_mismatch_examples': mismatch_images,
    'per_image_checked': n_checked,
}
print(json.dumps(result, ensure_ascii=False, indent=2))
conn.close()
