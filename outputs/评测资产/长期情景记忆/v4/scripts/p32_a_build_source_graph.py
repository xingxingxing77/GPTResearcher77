# -*- coding: utf-8 -*-
"""第3步跨记忆：建 50 条记忆的来源图。

- 节点：memory_id + source_urls
- 边：摘要 bge-m3 cosine top-3（≥0.6）+ 共享来源 URL
- 候选源：自己的 URL + 邻居的 URL，去重，最多 6 页，标注 source_memory_id
输出：frozen/work/source_graph.json
"""
import json
import math
import sqlite3
import sys
import io
from pathlib import Path

import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OLLAMA = "http://127.0.0.1:11434"
MODEL = "bge-m3-cpu"
MAX_CANDIDATE_PAGES = 6
MAX_OWN_PAGES = 4
MIN_NEIGHBOR_PAGES = 2
TOP_NEIGHBORS = 3
SIM_THRESHOLD = 0.6

mem = {m["memory_id"]: m["summary"] for m in json.loads((DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
conn = sqlite3.connect(DEV.parent / "scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
urls = {}
for mid, src in conn.execute("SELECT id, source_urls FROM episodic_memories"):
    urls[mid[:8]] = json.loads(src)
assert len(mem) == len(urls) == 50

man = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
url2path = {m["url"]: m.get("path") for m in man if m.get("ok") and m.get("path")}


def embed(text):
    r = httpx.post(f"{OLLAMA}/api/embed", json={"model": MODEL, "input": text}, timeout=120.0)
    r.raise_for_status()
    return r.json()["embeddings"][0]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


ids = sorted(mem)
vecs = {mid: embed(mem[mid]) for mid in ids}
print("[embed] 50 done", flush=True)

sim_edges = []
neighbors = {mid: [] for mid in ids}
for i, a in enumerate(ids):
    sims = []
    for b in ids:
        if a == b:
            continue
        s = cosine(vecs[a], vecs[b])
        if s >= SIM_THRESHOLD:
            sims.append((b, s))
    sims.sort(key=lambda x: -x[1])
    for b, s in sims[:TOP_NEIGHBORS]:
        sim_edges.append({"a": a, "b": b, "type": "sim", "weight": round(s, 4)})
        neighbors[a].append(b)

url_sets = {mid: set(urls[mid]) for mid in ids}
url_edges = []
for i, a in enumerate(ids):
    for b in ids[i + 1:]:
        shared = url_sets[a] & url_sets[b]
        if shared:
            url_edges.append({"a": a, "b": b, "type": "url", "weight": len(shared),
                              "shared": sorted(shared)})
            if b not in neighbors[a]:
                neighbors[a].append(b)
            if a not in neighbors[b]:
                neighbors[b].append(a)

candidates = {}
for mid in ids:
    seen = set()
    out = []
    own_count = 0
    for u in urls[mid]:
        if own_count >= MAX_OWN_PAGES:
            break
        if u in seen:
            continue
        seen.add(u)
        out.append({"source_memory_id": mid, "url": u, "path": url2path.get(u), "relation": "own"})
        own_count += 1
    # 邻居页：按邻居在 sim 边里的权重排序
    nb_weight = {}
    for e in sim_edges:
        if e["a"] == mid:
            nb_weight[e["b"]] = max(nb_weight.get(e["b"], 0), e["weight"])
    for nb in sorted(neighbors[mid], key=lambda x: -nb_weight.get(x, 0)):
        for u in urls[nb]:
            if u in seen:
                continue
            seen.add(u)
            out.append({"source_memory_id": nb, "url": u, "path": url2path.get(u), "relation": "neighbor"})
            if len(out) >= MAX_CANDIDATE_PAGES:
                break
        if len(out) >= MAX_CANDIDATE_PAGES:
            break
    candidates[mid] = out[:MAX_CANDIDATE_PAGES]

(WORK / "source_graph.json").write_text(json.dumps({
    "note": "50 条记忆的来源图：摘要相似度 top3 + URL 共享；候选源=自己+邻居，去重，最多 6 页。",
    "sim_edges": sim_edges,
    "url_edges": url_edges,
    "neighbors": neighbors,
    "candidates": candidates,
}, ensure_ascii=False, indent=1), encoding="utf-8")

print("sim_edges:", len(sim_edges), "url_edges:", len(url_edges))
for mid in ["b9400a90", "5af13502", "f3b4dbaf"]:
    print("====", mid, "neighbors:", neighbors[mid])
    for c in candidates[mid]:
        print("  ", c["relation"], c["source_memory_id"], c["url"][:90], "cached", bool(c["path"]))
