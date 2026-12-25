# -*- coding: utf-8 -*-
"""plan/27 §2.2：v8 记忆预分配 + 历史题避开清单（结构性保证全局约束）。

输入：扩库后的 SQLite（episodic_memories）
输出：
  frozen/work/memory_bank_for_generator_v8.json（全库 id/own_query/summary，供 13 次出题调用）
  frozen/work/v8_memory_allocation.json（池 A/B/C、13 个子批的 allowed 清单、种子）
  frozen/work/v8_avoid_list.json（历史全部查询文本 + 来源集名）

分配规则（plan/27 §2.2，固定种子）：
  池 A 80 条 → 单记忆直接（每题 1 条、池内不复用）
  池 B 80 条 → 双记忆直接（每条恰好 2 次：D1+D3 用 B[0:40]，D2+D4 用 B[40:80]）
  池 C = 余下 40 条 + 池 A 前 20 条 → 部分（每条在部分查询 ≤1 次）
  无关题不占记忆；构成 80/80/60/80，不同记忆 ≥150（由分配结构性满足）
若扩库不足 200 条，按实际条数自适应并在文件里如实记录（不伪造数量）。
"""
import hashlib
import io
import json
import random
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
BASE = ROOT / "outputs/评测资产/长期情景记忆/v4"
DB = BASE / "data_gap_expanded2/mem_v3_expanded2.sqlite3"
SEED = 20261116

BANK_OUT = WORK / "memory_bank_for_generator_v8.json"
ALLOC_OUT = WORK / "v8_memory_allocation.json"
AVOID_OUT = WORK / "v8_avoid_list.json"

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
rows = [dict(r) for r in conn.execute("SELECT id, query, summary FROM episodic_memories ORDER BY id")]
conn.close()
N = len(rows)
assert N >= 150, f"库只有 {N} 条，不同记忆下限 150 不满足"
ids = [r["id"] for r in rows]
short = {r["id"]: r["id"][:8] for r in rows}
assert len({s for s in short.values()}) == N, "8 位前缀有碰撞"

bank = {"memories": [{"memory_id": short[r["id"]], "own_query": r["query"], "summary": r["summary"]} for r in rows]}
BANK_OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")

rng = random.Random(SEED)
shuffled = list(ids)
rng.shuffle(shuffled)

A = shuffled[:80]
B = shuffled[80:160]
rest = shuffled[160:]
C = rest[:40]
A_reuse = A[:20]
if len(C) < 40:
    # 扩库不足 200：C 用剩余全部，部分块 60 条中其余由 A 前 N 条补（如实记录）
    A_reuse = A[: max(0, 60 - len(C))]

batches = {}
def add(batch, ids_range, label, allowed, extra=None):
    item = {"id_range": ids_range, "label": label, "allowed": [short[m] for m in allowed]}
    if extra:
        item.update(extra)
    batches[batch] = item

add("S1", ["Z001", "Z040"], "direct_single", A[:40])
add("S2", ["Z041", "Z080"], "direct_single", A[40:80])
add("D1", ["Z081", "Z100"], "direct_double", B[:40])
add("D2", ["Z101", "Z120"], "direct_double", B[40:80])
add("D3", ["Z121", "Z140"], "direct_double", B[:40], {"avoid_pair_batches": ["D1"]})
add("D4", ["Z141", "Z160"], "direct_double", B[40:80], {"avoid_pair_batches": ["D2"]})
p3 = C[40:60] + A_reuse if len(C) >= 60 else C[40:] + A_reuse
add("P1", ["Z161", "Z180"], "partial", C[0:20])
add("P2", ["Z181", "Z200"], "partial", C[20:40])
add("P3", ["Z201", "Z220"], "partial", p3)
add("I1", ["Z221", "Z240"], "irrelevant", [], {"layer": "L1"})
add("I2", ["Z241", "Z260"], "irrelevant", [], {"layer": "L2"})
add("I3", ["Z261", "Z280"], "irrelevant", [], {"layer": "L3"})
add("I4", ["Z281", "Z300"], "irrelevant", [], {"layer": "L4"})

alloc = {
    "note": "plan/27 §2.2 记忆预分配：出题调用只需遵守本批 allowed 清单；全局频次/不同记忆数由分配结构性满足。",
    "seed": SEED,
    "db_total": N,
    "pools": {"A": [short[m] for m in A], "B": [short[m] for m in B],
              "C": [short[m] for m in C], "A_partial_reuse": [short[m] for m in A_reuse]},
    "expected_composition": {"direct_single": 80, "direct_double": 80, "partial": 60, "irrelevant": 80},
    "batches": batches,
    "bank_sha256": hashlib.sha256(BANK_OUT.read_bytes()).hexdigest(),
}
ALLOC_OUT.write_text(json.dumps(alloc, ensure_ascii=False, indent=1), encoding="utf-8")

# 历史题避开清单：v1/v2/v5/v6/v7/W1/dev_set_v2（plan/27 §2.3 指定口径）
HIST = [
    FROZEN / "frozen_set_v1.json", FROZEN / "frozen_set_v2.json",
    WORK / "frozen_set_v5.json", WORK / "frozen_set_v6.json", WORK / "frozen_set_v7.json",
    WORK / "frozen_set_w1.json", BASE / "dev/dev_set_v2.json",
]
avoid = []
sources = []
for p in HIST:
    if not p.exists():
        print(f"[warn] 历史集缺失: {p}")
        continue
    d = json.loads(p.read_text(encoding="utf-8"))
    qs = d.get("queries", [])
    sources.append({"file": p.name, "count": len(qs), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    for q in qs:
        avoid.append({"id": f"{p.stem}:{q.get('id')}", "q": q.get("q", "")})
AVOID_OUT.write_text(json.dumps({
    "note": "v8 出题避开清单：历史全部评测查询文本（plan/27 §2.3）。出题调用须逐条避开语义与措辞。",
    "sources": sources,
    "queries": avoid,
}, ensure_ascii=False, indent=1), encoding="utf-8")

print(f"[bank] {N} 条 -> {BANK_OUT.name}  sha {alloc['bank_sha256'][:16]}…")
print(f"[alloc] A={len(A)} B={len(B)} C={len(C)} A_reuse={len(A_reuse)}")
print(f"[avoid] {len(avoid)} 条历史查询 <- {[s['file'] for s in sources]}")
print("distinct expected:", len(set([short[m] for m in A] + [short[m] for m in B] + [short[m] for m in C] + [short[m] for m in A_reuse])))
