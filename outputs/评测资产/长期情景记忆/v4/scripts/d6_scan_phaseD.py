# -*- coding: utf-8 -*-
"""D6-5 阶段 D：门槛离线扫描与诊断（纯离线，不耗重排预算）。

输入：4 臂分数文件（阶段 C）+ 开发集标签 + 主题矩阵。
输出：
  1. 每臂的门槛扫描表（各切分点上的 p5 精确率 / 命中率 / 覆盖分 / 无关误召回），
     按"先误召回、再精确率与命中率、最后最大化覆盖"的选择规则给出建议门槛；
  2. k20_10 臂的"只重排前 10"诊断；
  3. k20_10 臂的"同主题最多 3 条"后处理诊断。
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.rank_fusion import rrf_fuse  # noqa: E402

DEV_DIR = Path(__file__).resolve().parent.parent / "dev"
ARMS = ["k20_10", "k60_10", "k10_5", "dense"]


def load_all():
    dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
    cache = json.loads((DEV_DIR / "scan_cache.json").read_text(encoding="utf-8"))
    matrix = json.loads((DEV_DIR / "theme_matrix_draft.json").read_text(encoding="utf-8"))
    scores = {
        arm: json.loads((DEV_DIR / f"rerank_scores_{arm}.json").read_text(encoding="utf-8"))
        for arm in ARMS
    }
    theme_of_memory = {}
    for theme in matrix["themes"]:
        for mid in theme["memories"]:
            theme_of_memory[mid] = theme["id"]
    return dev, cache, scores, theme_of_memory


def metrics(dev, scores, ranked_by_query, threshold, theme_cap=None, theme_of_memory=None):
    """按门槛过滤后的最终 top5 指标。ranked_by_query: id8 -> 候选列表（按重排前顺序）。"""
    p5_correct = p5_total = 0
    hit_hits = hit_total = 0
    cov_num = cov_den = 0.0
    irr_ret = 0
    irr_total = 0
    for q in dev["queries"]:
        pairs = scores[q["id"]]
        if "error" in pairs:
            continue
        score_map = pairs["scores"]
        candidates = ranked_by_query[q["id"]]
        passed = [
            (score_map[m], i, m)
            for i, m in enumerate(candidates)
            if m in score_map and score_map[m] >= threshold
        ]
        passed.sort(key=lambda item: (-item[0], item[1], item[2]))
        if theme_cap is not None and theme_of_memory is not None:
            theme_count: dict[str, int] = {}
            capped = []
            for score, order, mid in passed:
                t = theme_of_memory.get(mid, "?")
                if theme_count.get(t, 0) >= theme_cap:
                    continue
                theme_count[t] = theme_count.get(t, 0) + 1
                capped.append((score, order, mid))
            passed = capped
        top5 = [m for _s, _o, m in passed[:5]]
        label = q["label"]
        if label == "irrelevant":
            irr_total += 1
            if top5:
                irr_ret += 1
            continue
        evidence = set(q.get("evidence", []))
        correct = [m for m in top5 if m in evidence]
        p5_correct += len(correct)
        p5_total += len(top5)
        if label == "direct":
            hit_total += 1
            if correct:
                hit_hits += 1
            cov = sum(
                1.0 / math.log2(j + 1)
                for j, m in enumerate(top5, 1)
                if m in evidence
            )
            cov_num += cov
            cov_den += min(len(evidence), 5)
    return {
        "p5": round(p5_correct / p5_total, 4) if p5_total else None,
        "hit": round(hit_hits / hit_total, 4) if hit_total else None,
        "cov": round(cov_num / cov_den, 4) if cov_den else None,
        "irr": f"{irr_ret}/{irr_total}",
        "irr_rate": round(irr_ret / irr_total, 4) if irr_total else None,
    }


def scan_thresholds(dev, scores, ranked_by_query):
    """以观察分数的相邻切分点为候选门槛，输出扫描表与建议门槛。"""
    all_scores = sorted(
        {
            round(s, 4)
            for q in dev["queries"]
            for s in scores[q["id"]].get("scores", {}).values()
        }
    )
    # 候选门槛：每个观测分数本身（>= threshold 含边界）
    rows = []
    for t in all_scores:
        rows.append((t, metrics(dev, scores, ranked_by_query, t)))
    # 选择规则（§11.4 开发版）：可行域 = 误召回 ≤5% 且 命中率 ≥92% 且 精确率 ≥95%；
    # 可行域内最大化覆盖分，并列取最低门槛。无可行域时输出帕累托前沿供人工裁定。
    def feasible(m):
        return (
            m["irr_rate"] is not None
            and m["irr_rate"] <= 0.05
            and m["hit"] is not None
            and m["hit"] >= 0.92
            and m["p5"] is not None
            and m["p5"] >= 0.95
        )

    best = None
    for t, m in rows:
        if feasible(m):
            key = (m["cov"] or 0, -t)
            if best is None or key > best[0]:
                best = (key, t, m)
    if best is None:
        # 帕累托前沿：误召回 ≤5% 中按 (hit, p5, cov) 最优者，标注“无可行域”
        cand = [r for r in rows if r[1]["irr_rate"] is not None and r[1]["irr_rate"] <= 0.05]
        if cand:
            best_pareto = max(cand, key=lambda r: (r[1]["hit"] or 0, r[1]["p5"] or 0, r[1]["cov"] or 0))
            return rows, best_pareto[0], {**best_pareto[1], "no_feasible": True}
        return rows, None, None
    return rows, best[1], best[2]


def main() -> None:
    dev, cache, scores, theme_of_memory = load_all()
    report = {}
    for arm in ARMS:
        # 重排前候选顺序（含全部候选，用于还原重排池）
        ranked_by_query = {}
        for q in dev["queries"]:
            entry = cache["queries"][q["id"]]
            if arm == "dense":
                ranked = [m[:8] for m in entry["dense_ranked"][:10]]
            else:
                k, per_path = {
                    "k20_10": (20, 10),
                    "k60_10": (60, 10),
                    "k10_5": (10, 5),
                }[arm]
                dense = [m[:8] for m in entry["dense_ranked"][:per_path]]
                keyword = [m[:8] for m in entry["keyword_ranked"][:per_path]]
                ranked = [c.memory_id for c in rrf_fuse(dense, keyword, k=k)][:20]
            ranked_by_query[q["id"]] = ranked
        errors = sum(1 for q in dev["queries"] if "error" in scores[arm][q["id"]])
        rows, best_t, best_m = scan_thresholds(dev, scores[arm], ranked_by_query)
        report[arm] = {
            "rerank_errors": errors,
            "threshold_scan": [
                {"threshold": t, **m} for t, m in rows
            ],
            "suggested_threshold": best_t,
            "metrics_at_suggested": best_m,
        }
        print(f"[D] {arm}: errors={errors} suggested_threshold={best_t} metrics={best_m}", flush=True)

    # 诊断 1：只重排前 10（k20_10 臂）
    ranked10 = {}
    for q in dev["queries"]:
        entry = cache["queries"][q["id"]]
        dense = [m[:8] for m in entry["dense_ranked"][:10]]
        keyword = [m[:8] for m in entry["keyword_ranked"][:10]]
        ranked10[q["id"]] = [c.memory_id for c in rrf_fuse(dense, keyword, k=20)][:10]
    t = report["k20_10"]["suggested_threshold"]
    diag1 = metrics(dev, scores["k20_10"], ranked10, t if t is not None else 0.0)
    report["k20_10"]["diagnostic_rerank_top10_only"] = {"threshold": t, **diag1}
    print(f"[D] diag top10-only: {diag1}", flush=True)

    # 诊断 2：同主题最多 3 条（k20_10 臂）
    diag2 = metrics(
        dev, scores["k20_10"], ranked_by_query, t if t is not None else 0.0,
        theme_cap=3, theme_of_memory=theme_of_memory,
    )
    report["k20_10"]["diagnostic_theme_cap3"] = {"threshold": t, **diag2}
    print(f"[D] diag theme-cap3: {diag2}", flush=True)

    out = DEV_DIR / "phaseD_threshold_scan.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[D] -> {out.name}", flush=True)


if __name__ == "__main__":
    main()
