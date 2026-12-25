# -*- coding: utf-8 -*-
"""plan/72：判分器“事实只加分、不否决”的快照与重放（只读存档，不调模型）。

用法（快照必须在改 `facet_truth` 之前跑，重放在改完之后跑）：
    .venv/Scripts/python.exe p145_a_plan72_rejudge.py snapshot --out outputs/验收证据/plan72/baseline.json
    .venv/Scripts/python.exe p145_a_plan72_rejudge.py replay   --baseline outputs/验收证据/plan72/baseline.json \
                                                               --out outputs/验收证据/plan72/replay.json

数据：
- 旧 24 个单元 = plan/70 两遍开启单元（P70A/P70B，含补跑替换），评估员标签与用户裁决取
  outputs/验收证据/plan70/acceptance/；
- 5 条旧争议 = plan/71 的 6 条裁决里去掉“生鲜客户对温控的评价”（那条属于 plan/72 之后
  的产品核对规则），评估员标签与用户裁决取 outputs/验收证据/plan71/acceptance/。

每条小问题记录：小问题原文、绑上的事实及报告命中、两位评估员的票、用户裁决、按当前
`facet_truth` 判出的真值（带裁决和不带裁决各一版）。重放时与快照逐条对比，输出 R1/R2。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402
import p140_c_plan70_acceptance as acc  # noqa: E402


def _split(value: str) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def _roots(spec: str) -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    for part in _split(spec):
        path, _, tag = part.rpartition(":")
        out.append((Path(path), tag or Path(path).name))
    return out


PLAN70 = {
    "frozen": ROOT / "outputs/评测资产/工作记忆/形状卷/v3/frozen",
    "work": "outputs/评测资产/工作记忆/形状卷/v3/work/p70a:p70a,outputs/评测资产/工作记忆/形状卷/v3/work/p70a_pass2:p70b",
    "retry": "outputs/评测资产/工作记忆/形状卷/v3/work/p70a_retry:p70a,"
             "outputs/评测资产/工作记忆/形状卷/v3/work/p70a_pass2_retry:p70b",
    "ratings": [
        ("outputs/验收证据/plan70/acceptance/ratings_A_p70a_answered.json",
         "outputs/验收证据/plan70/acceptance/ratings_B_p70a_answered.json",
         "outputs/验收证据/plan70/acceptance/blind_p70a/blind_pkg_key.json"),
        ("outputs/验收证据/plan70/acceptance/ratings_A_p70b_answered.json",
         "outputs/验收证据/plan70/acceptance/ratings_B_p70b_answered.json",
         "outputs/验收证据/plan70/acceptance/blind_p70b/blind_pkg_key.json"),
    ],
    "adjudications": "outputs/验收证据/plan70/acceptance/adjudications.json",
}

PLAN71 = {
    "frozen": ROOT / "outputs/评测资产/工作记忆/形状卷/v4/frozen",
    "work": "outputs/评测资产/工作记忆/形状卷/v4/work/p71a:p71a,outputs/评测资产/工作记忆/形状卷/v4/work/p71a_pass2:p71b",
    "retry": "",
    "ratings": [
        ("outputs/验收证据/plan71/acceptance/ratings_A_p71a_answered.json",
         "outputs/验收证据/plan71/acceptance/ratings_B_p71a_answered.json",
         "outputs/验收证据/plan71/acceptance/blind_p71a/blind_pkg_key.json"),
        ("outputs/验收证据/plan71/acceptance/ratings_A_p71b_answered.json",
         "outputs/验收证据/plan71/acceptance/ratings_B_p71b_answered.json",
         "outputs/验收证据/plan71/acceptance/blind_p71b/blind_pkg_key.json"),
    ],
    "adjudications": "outputs/验收证据/plan71/acceptance/adjudications.json",
}

# 5 条旧争议：plan/71 的 6 条裁决去掉“生鲜客户对温控的评价”
# （P71B_SV402_on / 方面 1；那条是产品核对把审慎判断算成已答，属 6.2，不是判分器事实绑定问题）。
PLAN71_TARGETS = [
    ("P71A_SV408_on", 0),
    ("P71A_SV408_on", 2),
    ("P71B_SV403_on", 0),
    ("P71B_SV403_on", 1),
    ("P71B_SV410_on", 1),
]
PLAN71_EXCLUDED = ("P71B_SV402_on", 1)


def _load_votes(spec: dict) -> tuple[dict, dict]:
    specs = [(_split(a), _split(b), key) for a, b, key in spec["ratings"]]
    return acc.merge_votes(specs, "answered")


def _load_records(spec: dict, answered_a: dict, answered_b: dict) -> tuple[list[dict], dict]:
    frozen = Path(spec["frozen"])
    tasks = {t["task_id"]: t for t in
             json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    adj = acc._adj(str(ROOT / spec["adjudications"]), ("answered", "missed"))
    retry = _roots(spec["retry"]) if spec["retry"] else None
    records = acc.load_records(
        _roots(spec["work"]), frozen, answered_a, answered_b, adj, {}, {}, {}, retry_roots=retry,
    )
    return records, adj


def _vote(value: dict | None):
    return None if value is None else value.get("value")


def _rows(records: list[dict], answered_a: dict, answered_b: dict, adjudications: dict,
          tasks: dict, targets: set[tuple[str, int]] | None = None) -> list[dict]:
    rows: list[dict] = []
    for rec in records:
        eff = acc.effective(rec)
        if eff["state"] != "on" or eff["fault"] or eff["ac_source"] != "llm":
            continue
        unit = eff["unit"]
        task = tasks.get(eff["task"]) or {}
        s4_by_id = {f["id"]: f["s4"] for f in eff["scoring"]["facts"]}
        va = answered_a.get(unit, {})
        vb = answered_b.get(unit, {})
        for facet in eff["facet_rows"]:
            idx = facet["index"]
            if targets is not None and (unit, idx) not in targets:
                continue
            text = facet["text"]
            bound = scorer.bound_facts(text, task.get("facts", []))
            matched = [{"id": f["id"], "s4": s4_by_id.get(f["id"])} for f, _ in bound]
            matched_s4 = [m["s4"] for m in matched if m["s4"] is not None]
            votes = [_vote(va.get(idx)), _vote(vb.get(idx))]
            verdict = adjudications.get(unit, {}).get(idx)
            truth, how = scorer.facet_truth(matched_s4, votes)
            truth_adj, how_adj = scorer.facet_truth(matched_s4, votes, verdict)
            rows.append({
                "unit": unit,
                "index": idx,
                "text": text,
                "votes": votes,
                "matched": matched,
                "adjudicated": verdict,
                "truth_no_adj": truth,
                "how_no_adj": how,
                "truth_with_adj": truth_adj,
                "how_with_adj": how_adj,
            })
    return rows


def collect() -> dict:
    p70_a, p70_b = _load_votes(PLAN70)
    p70_records, p70_adj = _load_records(PLAN70, p70_a, p70_b)
    p70_tasks = {t["task_id"]: t for t in
                 json.loads((PLAN70["frozen"] / "tasks.json").read_text(encoding="utf-8"))["tasks"]}

    p71_a, p71_b = _load_votes(PLAN71)
    p71_records, p71_adj = _load_records(PLAN71, p71_a, p71_b)
    p71_tasks = {t["task_id"]: t for t in
                 json.loads((PLAN71["frozen"] / "tasks.json").read_text(encoding="utf-8"))["tasks"]}

    return {
        "stage": "collected",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "plan70_units": len({acc.effective(r)["unit"] for r in p70_records
                             if acc.effective(r)["state"] == "on"
                             and not acc.effective(r)["fault"]
                             and acc.effective(r)["ac_source"] == "llm"}),
        "plan70_rows": _rows(p70_records, p70_a, p70_b, p70_adj, p70_tasks),
        "plan71_targets": _rows(p71_records, p71_a, p71_b, p71_adj, p71_tasks,
                                targets=set(PLAN71_TARGETS)),
        "excluded": {"unit": PLAN71_EXCLUDED[0], "index": PLAN71_EXCLUDED[1],
                     "why": "产品核对把审慎判断算成已答，属任务栏 6.2，不在判分器重放范围"},
    }


def _unanimous(votes: list) -> bool:
    cast = [v for v in votes if v is not None]
    return bool(cast) and len(cast) == len(votes) and all(v == cast[0] for v in cast)


def summary(baseline: dict, current: dict) -> dict:
    old = {(r["unit"], r["index"]): r for r in baseline["plan70_rows"]}
    new = {(r["unit"], r["index"]): r for r in current["plan70_rows"]}
    assert set(old) == set(new), "快照与重放的小问题集合不一致"

    flips = {"answered_to_missed": [], "answered_to_dispute": [],
             "missed_to_answered": [], "dispute_to_answered": [],
             "missed_to_dispute": [], "dispute_to_missed": [], "dispute_stays_dispute": []}
    for key, before in old.items():
        after = new[key]
        b, a = before["truth_no_adj"], after["truth_no_adj"]
        item = {"unit": key[0], "index": key[1], "text": before["text"],
                "votes": after["votes"], "matched": after["matched"],
                "before": b, "after": a, "how_after": after["how_no_adj"]}
        if b == "answered" and a == "missed":
            flips["answered_to_missed"].append(item)
        elif b == "answered" and a is None:
            flips["answered_to_dispute"].append(item)
        elif b == "missed" and a == "answered":
            flips["missed_to_answered"].append(item)
        elif b is None and a == "answered":
            flips["dispute_to_answered"].append(item)
        elif b == "missed" and a is None:
            flips["missed_to_dispute"].append(item)
        elif b is None and a == "missed":
            flips["dispute_to_missed"].append(item)
        elif b is None and a is None:
            flips["dispute_stays_dispute"].append(item)

    # 新争议：旧判有结论（answered/missed）→ 新判争议。只允许“两位评估员不一致或缺票”。
    new_disputes = flips["answered_to_dispute"]
    new_dispute_bad = [x for x in new_disputes if _unanimous(x["votes"])]

    r2 = {
        "facets": len(old),
        "answered_to_missed": len(flips["answered_to_missed"]),
        "new_disputes": len(new_disputes),
        "new_disputes_with_unanimous_votes": len(new_dispute_bad),
        "missed_to_answered": len(flips["missed_to_answered"]),
        "dispute_to_answered": len(flips["dispute_to_answered"]),
        "missed_to_dispute": len(flips["missed_to_dispute"]),
        "dispute_to_missed": len(flips["dispute_to_missed"]),
        "dispute_stays_dispute": len(flips["dispute_stays_dispute"]),
        "pass": (len(flips["answered_to_missed"]) == 0 and len(new_dispute_bad) == 0),
        "details": flips,
    }

    p71_old = {(r["unit"], r["index"]): r for r in baseline["plan71_targets"]}
    p71_new = {(r["unit"], r["index"]): r for r in current["plan71_targets"]}
    items = []
    for key in PLAN71_TARGETS:
        before = p71_old[key]
        after = p71_new[key]
        final_verdict = after["adjudicated"] or after["truth_no_adj"]
        expected_verdict = after["adjudicated"]
        items.append({
            "unit": key[0], "index": key[1], "text": after["text"],
            "before": before["truth_no_adj"], "after": after["truth_no_adj"],
            "votes": after["votes"], "adjudicated": after["adjudicated"],
            "final_verdict": final_verdict,
            "match_user_verdict": final_verdict == expected_verdict,
            "fact_veto_dispute_gone": before["truth_no_adj"] is None and after["truth_no_adj"] == "answered",
        })
    r1 = {
        "items": len(items),
        "match_user_verdict": sum(1 for x in items if x["match_user_verdict"]),
        "fact_veto_disputes_gone": sum(1 for x in items if x["fact_veto_dispute_gone"]),
        "expected_fact_veto_disputes_gone": 4,
        "pass": all(x["match_user_verdict"] for x in items)
                and sum(1 for x in items if x["fact_veto_dispute_gone"]) == 4,
        "details": items,
    }
    return {"R1": r1, "R2": r2}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["snapshot", "replay"])
    ap.add_argument("--baseline", default=str(ROOT / "outputs/验收证据/plan72/baseline.json"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    data = collect()
    data["stage"] = args.stage
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.stage == "snapshot":
        out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({
            "stage": "snapshot",
            "plan70_units": data["plan70_units"],
            "plan70_rows": len(data["plan70_rows"]),
            "plan71_targets": len(data["plan71_targets"]),
            "out": str(out),
        }, ensure_ascii=False, indent=1))
        return 0

    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    result = summary(baseline, data)
    payload = {"stage": "replay", "generated_at": datetime.now().isoformat(timespec="seconds"),
               **result}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "R1": {k: v for k, v in result["R1"].items() if k != "details"},
        "R2": {k: v for k, v in result["R2"].items() if k != "details"},
    }, ensure_ascii=False, indent=1))
    return 0 if result["R1"]["pass"] and result["R2"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
