# -*- coding: utf-8 -*-
"""Assemble per-memory full text from fetched source pages and report coverage.

Inputs:
  .tmp/pages_manifest.json
  outputs/评测资产/长期情景记忆/v3/corpus_v3.json
  outputs/评测资产/长期情景记忆/v4/dev/{dev_set_draft,rerank_scores_k20_10}.json

Outputs:
  .tmp/memory_texts.json   {memory_id? actually keyed by query: text}
  .tmp/fulltext_report.json
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
from gpt_researcher.memory.episodic_memory import _extract_years  # noqa: E402

PER_MEMORY_CAP = int(__import__("os").environ.get("PER_MEMORY_CAP", "2400"))
PER_PAGE_FLOOR = 350
CAP_TOP = 8
THRESHOLDS = [3.0, 4.0, 5.5]
MIN_PARA_CHARS = 40
BOILERPLATE = (
    "signed in", "signed out", "switched accounts", "sign in", "log in",
    "版权", "免责声明", "责任编辑", "扫码", "关注我们", "下载客户端", "登录",
    "注册", "分享到", "邮件订阅", "cookie", "隐私政策", "使用条款", "联系我们",
)


def bigrams(text: str) -> set[str]:
    t = "".join(ch for ch in text if not ch.isspace())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def select_paragraphs(pages, query: str, summary: str, cap: int) -> str:
    """Pick the paragraphs of the source pages that are most about this memory.

    Sources are raw web pages; their heads are usually nav/TOC. Selecting by
    overlap with the memory's own query+summary surfaces the passages a reader
    would use, while keeping the output within the judge-input budget.
    """
    ref = bigrams(query + " " + summary)
    scored = []
    for pi, page in enumerate(pages):
        body = content_paragraphs(page["body"], page["title"])
        for para in body.splitlines():
            if len(para) < MIN_PARA_CHARS:
                continue
            score = sum(1 for bg in ref if bg in para)
            scored.append((score, pi, para))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen = []
    used = 0
    for score, pi, para in scored:
        if score <= 0 and chosen:
            break
        cost = len(para) + 1
        if used + cost > cap:
            continue
        chosen.append((pi, para))
        used += cost
        if used >= cap - 50:
            break
    chosen.sort(key=lambda x: x[0])
    grouped = {}
    for pi, para in chosen:
        grouped.setdefault(pi, []).append(para)
    parts = []
    for pi in sorted(grouped):
        page = pages[pi]
        header = f"[来源{pi + 1}] {page['title'] or page['url']}"
        parts.append(header + "\n" + "\n".join(grouped[pi]))
    return "\n\n".join(parts)[:cap]


def content_paragraphs(body: str, title: str = "") -> str:
    """Drop duplicated title lines, TOC/nav short lines and boilerplate."""
    title_core = (title or "").strip()
    lines = [ln.strip() for ln in body.splitlines()]
    kept = []
    for ln in lines:
        if len(ln) < MIN_PARA_CHARS:
            continue
        low = ln.lower()
        if any(b in low for b in BOILERPLATE):
            continue
        if title_core and (ln == title_core or ln.startswith(title_core[:20])):
            continue
        kept.append(ln)
    return "\n".join(kept)


manifest = {r["url"]: r for r in json.loads((ROOT / ".tmp/pages_manifest.json").read_text(encoding="utf-8"))}
corpus = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v3/corpus_v3.json").read_text(encoding="utf-8"))["corpus"]
dev = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/dev/dev_set_draft.json").read_text(encoding="utf-8"))
scores = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/dev/rerank_scores_k20_10.json").read_text(encoding="utf-8"))

# memory_id -> corpus entry mapping: need the eval's memory ids. rerank scores keys are memory ids.
# corpus has no memory_id; map via query text (memory_full_text.json carries memory_id + query).
mft = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/dev/memory_full_text.json").read_text(encoding="utf-8"))
qid_of_query = {}
by_query = {c["query"]: c for c in corpus}
for m in mft:
    qid_of_query[m["query"]] = m["memory_id"]

mem_text = {}
coverage = {}
for m in mft:
    mid = m["memory_id"]
    c = by_query.get(m["query"])
    if not c:
        coverage[mid] = {"pages_total": 0, "pages_ok": 0, "chars": 0, "note": "no corpus entry"}
        mem_text[mid] = ""
        continue
    urls = c.get("source_urls") or []
    ok_pages = []
    for u in urls:
        row = manifest.get(u, {})
        if not row.get("ok"):
            continue
        body = (ROOT / row["path"]).read_text(encoding="utf-8")
        ok_pages.append({"url": u, "title": row["title"], "body": body})
    text = select_paragraphs(ok_pages, m["query"], m["summary"], PER_MEMORY_CAP) if ok_pages else ""
    mem_text[mid] = text
    coverage[mid] = {"pages_total": len(urls), "pages_ok": len(ok_pages), "chars": len(text),
                     "query": m["query"][:40]}

summary = {m["memory_id"]: m["summary"] for m in mft}
qtext = {q["id"]: q["q"] for q in dev["queries"]}

pools = {}
for t in THRESHOLDS:
    per_q = {}
    for q in dev["queries"]:
        sm = scores[q["id"]].get("scores", {})
        ordered = sorted(sm.items(), key=lambda kv: (-kv[1], kv[0]))
        passing = [m for m, s in ordered if s >= t]
        qy = _extract_years(q["q"])
        if qy:
            kept = []
            for m in passing:
                my = _extract_years(q["q"] + " " + summary[m])
                if my and qy.isdisjoint(my):
                    continue
                kept.append(m)
            passing = kept
        per_q[q["id"]] = passing[:CAP_TOP]
    pools[t] = per_q

tasks = {}
for t in THRESHOLDS:
    for qid, pool in pools[t].items():
        if not pool:
            continue
        sig = f"{qid}|{'|'.join(pool)}"
        tasks.setdefault(sig, (qid, pool, t))

no_ft = [m for m in summary if not mem_text.get(m)]
task_sizes = [len(p) for (_q, p, _t) in tasks.values()]
est_chars = 0
for qid, pool, _t in tasks.values():
    for m in pool:
        text = mem_text.get(m) or summary[m]
        est_chars += min(len(text), PER_MEMORY_CAP)

report = {
    "thresholds": THRESHOLDS,
    "unique_tasks": len(tasks),
    "pool_size_avg": round(sum(task_sizes) / len(task_sizes), 2) if task_sizes else 0,
    "pool_size_max": max(task_sizes) if task_sizes else 0,
    "est_candidate_chars_total": est_chars,
    "memories_without_full_text": no_ft,
    "coverage": {k: v for k, v in sorted(coverage.items(), key=lambda kv: kv[1]["chars"])},
}
(ROOT / ".tmp/memory_texts.json").write_text(json.dumps(mem_text, ensure_ascii=False), encoding="utf-8")
(ROOT / ".tmp/fulltext_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print("tasks:", len(tasks), "no_ft:", len(no_ft), "est_chars:", est_chars)
