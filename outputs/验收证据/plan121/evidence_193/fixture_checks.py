#!/usr/bin/env python
# -*- coding: utf-8 -*-
import asyncio, json, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path.cwd()))
from gpt_researcher.context.evidence_relevance import rank_evidence_entries

OUT = Path("outputs/验收证据/plan121/evidence_193")


class FixedRerank:
    def __init__(self, score):
        self.score = score

    async def rerank(self, query, candidates):
        return SimpleNamespace(
            scores={cid: self.score(int(cid)) for cid, _ in candidates},
            model_revision="fixture@1",
        )


async def main():
    results = {}

    entries100 = [(f"https://x.example/{i}", f"T{i}", f"C{i}") for i in range(100)]
    sent = {}

    class CountRerank:
        async def rerank(self, query, candidates):
            sent["n"] = len(candidates)
            return SimpleNamespace(
                scores={cid: float(1000 - int(cid)) for cid, _ in candidates},
                model_revision="fixture@1",
            )

    out = await rank_evidence_entries(entries100, "查询", CountRerank())
    results["synthetic_100"] = {
        "reranked": sent["n"],
        "kept": len(out.kept),
        "dropped": len(out.dropped),
        "kept_sources": [s for s, _, _ in out.kept][:3],
        "top_n": out.top_n,
        "pass": sent["n"] == 20 and len(out.kept) == 10 and len(out.dropped) == 90,
    }

    entries_facet = [
        ("https://high.example/1", "高", "C1"),
        ("https://low.example/1", "低", "C2"),
        ("https://mid.example/1", "中", "C3"),
    ]
    out2 = await rank_evidence_entries(
        entries_facet, "查询", FixedRerank(lambda i: {0: 9.0, 1: -5.0, 2: 1.0}[i]),
        top_n=2, facet_sources=[{"https://low.example/1"}],
    )
    kept2 = [s for s, _, _ in out2.kept]
    results["facet_coverage_guarantee"] = {
        "kept": kept2,
        "pass": "https://low.example/1" in kept2 and len(kept2) == 2,
    }

    entries_evict = [
        ("https://high1.example/1", "高1", "C1"),
        ("https://low.example/1", "低", "C2"),
    ]
    out3 = await rank_evidence_entries(
        entries_evict, "查询", FixedRerank(lambda i: {0: 9.0, 1: -5.0}[i]),
        top_n=1, facet_sources=[{"https://high1.example/1"}, {"https://low.example/1"}],
    )
    kept3 = [s for s, _, _ in out3.kept]
    results["no_evict_sole_cover"] = {
        "kept": kept3,
        "pass": len(kept3) == 2 and "https://low.example/1" in kept3,
    }

    entries6 = [(f"https://six.example/{i}", f"T{i}", f"C{i}") for i in range(6)]
    out4 = await rank_evidence_entries(
        entries6, "查询", FixedRerank(lambda i: 6 - i), top_n=0,
    )
    results["top_n_zero_rollback"] = {
        "kept": len(out4.kept),
        "dropped": len(out4.dropped),
        "pass": len(out4.kept) == 6 and out4.dropped == [],
    }

    out5 = await rank_evidence_entries(
        entries6, "查询", FixedRerank(lambda i: {0: 1.0, 1: -2.0, 2: 5.0, 3: 0.0, 4: 3.0, 5: -1.0}[i]),
        drop_below_min_score=True,
    )
    kept5 = sorted(s for s, _, _ in out5.kept)
    results["explicit_drop_kept_old_logic"] = {
        "kept": kept5,
        "dropped": sorted(d["source"] for d in out5.dropped),
        "pass": "https://six.example/1" in [d["source"] for d in out5.dropped]
        and "https://six.example/5" in [d["source"] for d in out5.dropped],
    }

    entries_lt10 = entries6[:5]
    out6 = await rank_evidence_entries(entries_lt10, "查询", FixedRerank(lambda i: 5 - i), top_n=10)
    results["fewer_than_10_keeps_all"] = {
        "kept": len(out6.kept),
        "pass": len(out6.kept) == 5 and out6.dropped == [],
    }

    (OUT / "fixture_checks.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v["pass"] for k, v in results.items()}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
