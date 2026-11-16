# -*- coding: utf-8 -*-
"""方向 A 第 1 步：把数据缺口查询列成清单（只读）。

输入：
- dev/dev_set_v2.json（missing 字段）
- dev/p27_gap_diagnosis.json（数据缺口分类）
- frozen/frozen_set_v2.json（9 条未覆盖）
- outputs/memory_eval_v3/mem_v3.sqlite3（记忆摘要 + 来源 URL）
- dev/source_pages_manifest.json（URL → 本地缓存页）

输出：
- dev/p36_gap_checklist.json
- dev/p36_gap_checklist.md
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
DB = ROOT / "outputs/memory_eval_v3/mem_v3.sqlite3"

FROZEN_IDS = ["F008", "F023", "F029", "F030", "F036", "F044", "F055", "F060", "F069"]


def load_memories():
    conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT id, query, summary, source_urls FROM episodic_memories ORDER BY created_at"
    ).fetchall()
    conn.close()
    return [
        {
            "id": r["id"],
            "query": r["query"],
            "summary": r["summary"],
            "source_urls": json.loads(r["source_urls"]),
        }
        for r in rows
    ]


def main():
    policies = json.loads((ROOT / ".cursorrules").read_text(encoding="utf-8", errors="ignore")) if False else None
    dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
    dev_q = {q["id"]: q for q in dev["queries"]}
    diag = json.loads((DEV / "p27_gap_diagnosis.json").read_text(encoding="utf-8"))
    diag_rows = {r["qid"]: r for r in diag["rows"]}
    frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
    frozen_q = {q["id"]: q for q in frozen["queries"]}
    memories = load_memories()
    mem_by_prefix = {m["id"][:8]: m for m in memories}

    manifest = json.loads((DEV / "source_pages_manifest.json").read_text(encoding="utf-8"))
    url2page = {
        m["url"]: {"path": m["path"], "chars": m.get("chars", 0), "title": m.get("title", "")}
        for m in manifest
        if m.get("ok") and m.get("path")
    }

    rows = []
    for qid, r in diag_rows.items():
        if r["category"] not in ("data_gap_ceiling_reached", "data_gap_no_partial"):
            continue
        q = dev_q[qid]
        rows.append(
            {
                "qid": qid,
                "dataset": "dev_set_v2",
                "theme": q.get("theme"),
                "label": q.get("label"),
                "query": q["q"],
                "missing": q.get("missing") or r.get("missing"),
                "current_max": r["max"],
                "category": r["category"],
                "evidence_ids": q.get("evidence", []),
            }
        )
    for qid in FROZEN_IDS:
        q = frozen_q[qid]
        rows.append(
            {
                "qid": qid,
                "dataset": "frozen_set_v2",
                "theme": q.get("theme"),
                "label": q.get("label"),
                "query": q["q"],
                "missing": q.get("missing"),
                "current_max": 0.25,
                "category": "data_gap_frozen_uncovered",
                "evidence_ids": q.get("evidence", []),
            }
        )

    for row in rows:
        ev = []
        all_urls = []
        for eid in row["evidence_ids"]:
            m = mem_by_prefix.get(eid[:8])
            if not m:
                ev.append({"id": eid, "FOUND": False})
                continue
            pages = []
            for u in m["source_urls"]:
                p = url2page.get(u)
                pages.append(
                    {
                        "url": u,
                        "cached": bool(p),
                        "path": p["path"] if p else None,
                        "chars": p["chars"] if p else 0,
                        "title": p["title"] if p else "",
                    }
                )
                if p:
                    all_urls.append(u)
            ev.append(
                {
                    "id": m["id"][:8],
                    "query": m["query"],
                    "summary": m["summary"],
                    "sources": pages,
                }
            )
        row["evidence_memories"] = ev
        row["cached_source_count"] = len(set(all_urls))
        row["source_probe"] = None

    out = {
        "note": "方向 A 数据缺口清单：dev 24 条 0.5 上限 + D093/D154 无部分候选 + frozen v2 9 条未覆盖",
        "counts": {
            "dev_ceiling_reached": sum(1 for r in rows if r["category"] == "data_gap_ceiling_reached"),
            "dev_no_partial": sum(1 for r in rows if r["category"] == "data_gap_no_partial"),
            "frozen_uncovered": sum(1 for r in rows if r["category"] == "data_gap_frozen_uncovered"),
            "total": len(rows),
        },
        "rows": rows,
    }
    (DEV / "p36_gap_checklist.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 方向 A 数据缺口清单（第 1 步）",
        "",
        f"合计 {len(rows)} 条：dev 0.5 上限 {out['counts']['dev_ceiling_reached']} 条、dev 无部分候选 "
        f"{out['counts']['dev_no_partial']} 条、冻结集 v2 未覆盖 {out['counts']['frozen_uncovered']} 条。",
        "",
        "| # | 数据集 | 查询 | 缺什么事实（missing 原文） | 证据记忆 | 缓存来源页 |",
        "|---|---|---|---|---|---:|",
    ]
    for i, r in enumerate(rows, 1):
        ev_ids = "、".join(r["evidence_ids"])
        missing = (r.get("missing") or "").replace("|", "／").replace("\n", " ")
        lines.append(
            f"| {i} | {r['dataset']} {r['qid']} | {r['query']} | {missing} | {ev_ids} | {r['cached_source_count']} |"
        )
    lines.append("")
    lines.append("## 证据记忆与来源页")
    for r in rows:
        lines.append("")
        lines.append(f"### {r['qid']}（{r['dataset']}）{r['query']}")
        lines.append("")
        lines.append(f"- missing：{r.get('missing') or '（未提供）'}")
        for m in r["evidence_memories"]:
            lines.append(f"- 记忆 {m['id']}：{m.get('query','')}")
            if m.get("summary"):
                lines.append(f"  - 摘要：{m['summary']}")
            for s in m.get("sources", []):
                flag = "已缓存" if s["cached"] else "未缓存"
                lines.append(f"  - [{flag}] {s['url']}")
    (DEV / "p36_gap_checklist.md").write_text("\n".join(lines), encoding="utf-8")
    print("rows", len(rows), "written p36_gap_checklist.json/md")


if __name__ == "__main__":
    main()
