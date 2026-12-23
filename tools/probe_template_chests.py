"""检查上游 template 事实是否已记录结构模板里的箱子与战利品表。"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

path = Path(sys.argv[1]) / "template.jsonl"
rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
print(f"template 事实 {len(rows)} 条")
print("顶层键", sorted(rows[0]))
print("payload 键", sorted((rows[0].get("payload") or {})))

# 新版载荷：`containers` 逐个列出带战利品表的容器，`block_counts` 是方块计数。
loot_holders = Counter()
chests = Counter()
sample = None
for row in rows:
    payload = row.get("payload") or {}
    template = payload.get("template") or ""
    for cell in payload.get("containers") or []:
        loot_holders[template] += 1
        if sample is None:
            sample = (template, cell)
    for block, amount in (payload.get("block_counts") or {}).items():
        base = block.split("{", 1)[0]
        if base.endswith(("chest", "barrel")):
            chests[template] += amount

print(f"\n含箱子或木桶的模板 {len(chests)} 个，共 {sum(chests.values())} 个")
print(f"带战利品表容器的模板 {len(loot_holders)} 个，共 {sum(loot_holders.values())} 个")
for template, count in loot_holders.most_common(8):
    print(f"  {template:<60} {count}")
if sample:
    print("\n样例容器条目：", json.dumps(sample, ensure_ascii=False)[:400])

# 是否有模板引用战利品表
print("\n含 loot_table 字样的模板：")
count = 0
for row in rows:
    payload = row.get("payload") or {}
    text = json.dumps(payload, ensure_ascii=False)
    if "loot_table" in text or "LootTable" in text:
        count += 1
        if count <= 2:
            print(f"  {payload.get('template')}（长度 {len(text)}）")
print(f"  共 {count} 条")
