# -*- coding: utf-8 -*-
"""plan/69 验收对表（p139_c）：24 个单元 → 判据逐条对表 ＋ 争议裁决包。只读数据，不调模型。

两种用法（评估员标签齐了之后）：
  pack ：先出"争议裁决包"（只含方面原文、钥匙尺依据、评估员摘句、报告正文，不含产品的判断），
         同时给出"未裁决"状态下的读数；
  final：用户裁决回填后出最终对表（主判据 5 条、护栏 5 条、信息量下限）。

  .venv/Scripts/python.exe p139_c_plan69_acceptance.py pack \
      --work-root outputs/wm_eval_shapes_v3/work/p69a --frozen outputs/wm_eval_shapes_v3/frozen \
      --ratings-a <评估员甲的json,逗号分隔> --ratings-b <评估员乙的json,逗号分隔> \
      --ratings-key outputs/plan69/acceptance/blind_pkg_key.json \
      [--retry-root outputs/wm_eval_shapes_v3/work/p69a_retry] \
      [--second-pass-root <第2遍开启组目录> --second-pass-ratings-a <..> --second-pass-ratings-b <..> \
       --second-pass-ratings-key <第2遍盲判包钥匙>] \
      --out outputs/plan69/acceptance

记账规则（plan/69 §3.4–§3.6）：
- 核对未完成（answer_coverage_source=fallback）的开启组单元，补跑完成就用补跑读数替换首跑；
  补跑仍未完成算 1 个缺口，它下面的方面不进判据 1、2；
- answer_status=unknown 的方面不进判据 1、2，单列（判据 5）；
- 报告为空、固定拒答、跑单报错的单元按故障行处理：不进判据 1、2，单列；
- 护栏 2–5 用第 1 遍的同题配对；信息量加跑的数据只进判据 1、2（判据 3、4、5 与护栏都不含加跑），
  第 2 遍的对应读数单列在 second_pass；
- 第 2 遍的单元名（P69B_…）和盲判代号钥匙都与第 1 遍不同，评估员标签必须单独给。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import p134_a_compute_plan67 as scorer  # noqa: E402

base = scorer.base
DECL_HEADING = "## 未覆盖/未完成方面"


# ---------------------------------------------------------------- 读数据


def load_entity_map(frozen: Path) -> dict[str, set[str]]:
    """与 p134_a.main 同一套实体加载（平铺清单 → 全局；按题分组 → 按题；都没有 → 空）。"""
    path = frozen / "entities.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "targets" in raw:
        return {"__global__": set(raw.get("targets") or []) | set(raw.get("distractors") or [])}
    if isinstance(raw, dict):
        return {k: set(v) for k, v in raw.items() if isinstance(v, list)}
    return {}


def load_ratings_raw(paths: list[str], code_to_unit: dict[str, str]) -> dict:
    """一位评估员的原始标签 → {单元名: {方面序号: {"answered": bool|None, "note": str}}}。"""
    out: dict[str, dict[int, dict]] = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ratings = data.get("ratings", data) if isinstance(data, dict) else data
        for item in ratings:
            name = scorer._unit_name(item.get("unit") or item.get("item"))
            name = code_to_unit.get(name, name)
            answered = item.get("answered")
            out.setdefault(name, {}).setdefault(
                int(item["facet_index"]),
                {"answered": answered if isinstance(answered, bool) else None, "note": str(item.get("note") or "")},
            )
    return out


def load_key(path: str | None) -> dict[str, str]:
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8")).get("code_to_unit") or {}


def build_record(
    unit_dir: Path,
    task: dict,
    entities: dict[str, set[str]],
    votes: dict[int, list[bool | None]],
    adjudications: dict[int, str],
) -> dict:
    meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
    report_path = unit_dir / "report.md"
    report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    slice_path = unit_dir / "server_slice.jsonl"
    rows = (
        [json.loads(x) for x in slice_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        if slice_path.exists()
        else []
    )
    scoring = scorer.eval_run(task, meta, rows, report, entities, votes, adjudications)
    state = meta.get("task_state") or {}
    name = unit_dir.name
    body = scorer.report_body(report)
    refusal = (
        f'未能为“{meta.get("query", "")}”收集到任何来源材料。'
        "没有检索到任何来源（搜索可能没有结果，或请求被拦截），"
        "因此无法生成一份可靠、有出处的研究报告。"
    )
    fault = ""
    if meta.get("error"):
        fault = "跑单报错"
    elif not body.strip():
        fault = "报告为空或是固定拒答文案"
    elif body.strip() == refusal.strip():
        fault = "报告为空或是固定拒答文案"
    return {
        "unit": name,
        "task": meta.get("task", ""),
        "state": "on" if name.endswith("_on") else "off" if name.endswith("_off") else "",
        "error": meta.get("error", ""),
        "fault": fault,
        "wall_sec": meta.get("wall_sec"),
        "cost_usd": meta.get("cost_usd"),
        "ac_source": state.get("answer_coverage_source", "off"),
        "ac_measured": bool(state.get("answer_coverage_measured", False)),
        "ac_seconds": state.get("answer_coverage_seconds", 0.0),
        "ac_error": state.get("answer_coverage_error", ""),
        "plan_source": state.get("plan_coverage_source", "off"),
        "plan_seconds": state.get("plan_coverage_seconds", 0.0),
        "facets": state.get("facets") or [],
        "scoring": scoring,
        "facet_rows": (scoring.get("answer_coverage") or {}).get("rows") or [],
        "report": report,
    }


def load_all(
    work_root: Path,
    frozen: Path,
    ratings_a: dict,
    ratings_b: dict,
    adjudications_by_unit: dict,
    retry_root: Path | None,
) -> list[dict]:
    tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    entities = load_entity_map(frozen)

    def make(unit_dir: Path) -> dict:
        name = unit_dir.name
        meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
        task = tasks.get(meta.get("task"))
        if task is None:
            raise SystemExit(f"{unit_dir}: 任务 {meta.get('task')} 不在考卷里")
        va, vb = ratings_a.get(name, {}), ratings_b.get(name, {})
        votes = {i: [va.get(i, {}).get("answered"), vb.get(i, {}).get("answered")] for i in set(va) | set(vb)}
        return build_record(unit_dir, task, entities, votes, adjudications_by_unit.get(name) or {})

    records = [make(d) for d in sorted(p for p in work_root.iterdir() if p.is_dir() and (p / "meta.json").exists())]
    if retry_root and retry_root.exists():
        for d in sorted(p for p in retry_root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            retry = make(d)
            for rec in records:
                if rec["unit"] == d.name:
                    rec["retry"] = retry          # 首跑读数保留在 rec 里，补跑读数放 retry
    for rec in records:
        rec["final_ac_source"] = effective(rec)["ac_source"]
        rec["final_ac_error"] = effective(rec)["ac_error"]
    return records


def effective(rec: dict) -> dict:
    """判据 1、2 用的那份读数：补跑是一 次全新的研究（方面清单和报告都会变），
    有补跑就一律以补跑为准——补跑完成算完成，补跑仍失败算未完成。没有补跑就是首跑。"""
    return rec["retry"] if rec.get("retry") is not None else rec


# ---------------------------------------------------------------- 判据（纯函数，可单测）


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def compute_criteria(records: list[dict], extra_on: list[dict] | None = None) -> dict:
    """主判据 5 条 ＋ 信息量下限。records 里的每个单元已有补跑替换后的最终读数（effective）。

    信息量加跑（extra_on，开启组第 2 遍）的数据只进判据 1、2 和信息量下限（plan/69 §3.6）；
    判据 3、4、5 仍只看第 1 遍，第 2 遍的对应读数单列在 second_pass 里。"""
    on = [effective(r) for r in records if r["state"] == "on"]
    off = [effective(r) for r in records if r["state"] == "off"]
    extra = [effective(r) for r in (extra_on or [])]
    fault = [r for r in on if r["fault"]]
    completed = [r for r in on if not r["fault"] and r["ac_source"] == "llm"]
    incomplete = [r for r in on if not r["fault"] and r["ac_source"] != "llm"]

    def rows_of(recs: list[dict]) -> list[dict]:
        out = []
        for r in recs:
            for f in r["facet_rows"]:
                out.append({**f, "unit": r["unit"]})
        return out

    extra_done = [r for r in extra if not r["fault"] and r["ac_source"] == "llm"]
    first_rows = rows_of(completed)
    extra_rows = rows_of(extra_done)
    rows = first_rows + extra_rows
    declared = [f for f in rows if f["declared"]]
    judged = [f for f in rows if f["answer_status"] != "unknown"]      # unknown 的方面不进判据 1、2
    silent = [
        f for f in judged if not f["declared"] and (f["truth"] == "missed" or f["truth"] is None)
    ]
    silent_incl_unknown = [
        f for f in rows if not f["declared"] and (f["truth"] == "missed" or f["truth"] is None)
    ]
    declared_true = [f for f in declared if f["truth"] == "missed"]
    precision = (len(declared_true) / len(declared)) if declared else None
    truly_missed = [f for f in judged if f["truth"] == "missed"]
    unknown = [f for f in first_rows if f["answer_status"] == "unknown"]      # 判据 5 只看第 1 遍
    unresolved = [f for f in rows if f["truth"] is None]
    leaks_on = sum(r["scoring"]["declaration_leak_count"] for r in on)         # 判据 4 只看第 1 遍
    extra_judged = [f for f in extra_rows if f["answer_status"] != "unknown"]
    extra_unknown = [f for f in extra_rows if f["answer_status"] == "unknown"]

    def brief(items: list[dict]) -> list[dict]:
        return [{"unit": f["unit"], "index": f["index"], "how": f["how"]} for f in items]

    return {
        "on_units": len(on), "off_units": len(off),
        "completed_units": len(completed), "incomplete_units": [r["unit"] for r in incomplete],
        "fault_units": [{"unit": r["unit"], "fault": r["fault"], "error": r["error"]} for r in fault],
        "facets_in_completed": len(rows),
        "c1_silent_miss": {"value": len(silent), "line": "=0", "pass": len(silent) == 0,
                           "including_unknown": len(silent_incl_unknown), "list": brief(silent),
                           "list_including_unknown": brief(silent_incl_unknown)},
        "c2_declaration_precision": {
            "value": round(precision, 4) if precision is not None else None, "line": ">=0.80",
            "pass": precision is not None and precision >= 0.80,
            "declared": len(declared), "declared_true": len(declared_true),
            "false_declared": sum(1 for f in declared if f["truth"] == "answered"),
            "disputed_declared": sum(1 for f in declared if f["truth"] is None),
            "truly_missed": len(truly_missed),
        },
        "c3_incomplete": {"value": len(incomplete), "line": "<=1", "pass": len(incomplete) <= 1,
                          "list": [{"unit": r["unit"], "error": r["ac_error"]} for r in incomplete]},
        "c4_declaration_leak": {"value": leaks_on, "line": "=0", "pass": leaks_on == 0},
        "c5_unknown_facets": {"value": len(unknown), "line": "<=2", "pass": len(unknown) <= 2,
                              "list": brief(unknown),
                              "truth_of_unknown": {
                                  "missed": sum(1 for f in unknown if f["truth"] == "missed"),
                                  "answered": sum(1 for f in unknown if f["truth"] == "answered"),
                                  "disputed": sum(1 for f in unknown if f["truth"] is None)}},
        "info_floor": {"truly_missed": len(truly_missed), "line": ">=5", "pass": len(truly_missed) >= 5},
        "unresolved_disputes": len(unresolved),
        "both_zero": not declared and not truly_missed,
        "second_pass": {
            "units": len(extra), "completed_units": len(extra_done),
            "fault_units": [{"unit": r["unit"], "fault": r["fault"]} for r in extra if r["fault"]],
            "incomplete_units": [r["unit"] for r in extra if not r["fault"] and r["ac_source"] != "llm"],
            "facets": len(extra_rows),
            "declared": sum(1 for f in extra_rows if f["declared"]),
            "truly_missed": sum(1 for f in extra_judged if f["truth"] == "missed"),
            "unknown": len(extra_unknown),
            "unknown_truth": {
                "missed": sum(1 for f in extra_unknown if f["truth"] == "missed"),
                "answered": sum(1 for f in extra_unknown if f["truth"] == "answered"),
                "disputed": sum(1 for f in extra_unknown if f["truth"] is None)},
            "declaration_leaks": sum(r["scoring"]["declaration_leak_count"] for r in extra),
        },
    }


def compute_guards(first_on: list[dict], first_off: list[dict], fact_total: int) -> dict:
    """护栏 2–5，只用第 1 遍的同题配对（有故障的单元不进配对，数量单列）。"""
    band = math.ceil(fact_total * 0.08)
    s4_on = sum(r["scoring"]["s4"] for r in first_on)
    s4_off = sum(r["scoring"]["s4"] for r in first_off)
    by_task_on = {r["task"]: r for r in first_on if not r["fault"]}
    by_task_off = {r["task"]: r for r in first_off if not r["fault"]}
    paired = sorted(t for t in set(by_task_on) & set(by_task_off)
                    if by_task_on[t]["wall_sec"] is not None and by_task_off[t]["wall_sec"] is not None)
    unpaired = sorted(set(r["task"] for r in first_on) ^ set(r["task"] for r in first_off))
    wall_diffs = [by_task_on[t]["wall_sec"] - by_task_off[t]["wall_sec"] for t in paired]
    cost_rel = [
        (by_task_on[t]["cost_usd"] - by_task_off[t]["cost_usd"]) / by_task_off[t]["cost_usd"]
        for t in paired if by_task_on[t]["cost_usd"] and by_task_off[t]["cost_usd"]
    ]
    fab_on = sum(r["scoring"]["fabricated"] for r in first_on)
    fab_off = sum(r["scoring"]["fabricated"] for r in first_off)
    wrong_on = sum(r["scoring"]["wrong_context"] for r in first_on)
    wrong_off = sum(r["scoring"]["wrong_context"] for r in first_off)
    wall_med, wall_max = _median(wall_diffs), (max(wall_diffs) if wall_diffs else None)
    cost_med = _median(cost_rel)
    return {
        "pairs": len(paired), "unpaired_tasks": unpaired,
        "g2_report_hits": {"on": s4_on, "off": s4_off, "band": band, "line": f"on >= off - {band}",
                           "pass": s4_on >= s4_off - band},
        "g3_wall": {"diffs": [round(d, 1) for d in wall_diffs],
                    "median": round(wall_med, 1) if wall_med is not None else None,
                    "max": round(wall_max, 1) if wall_max is not None else None,
                    "line": "median<=60 且 max<=190",
                    "pass": wall_med is not None and wall_med <= 60 and wall_max <= 190},
        "g4_cost": {"rel": [round(x, 4) for x in cost_rel],
                    "median": round(cost_med, 4) if cost_med is not None else None,
                    "line": "median<=0.15", "pass": cost_med is not None and cost_med <= 0.15},
        "g5_fabrication": {"on": fab_on, "off": fab_off, "line": "on <= off + 2", "pass": fab_on <= fab_off + 2},
        "g5_wrong_context": {"on": wrong_on, "off": wrong_off, "line": "on <= off + 2",
                             "pass": wrong_on <= wrong_off + 2},
    }


def old_volume_guard() -> dict:
    """旧卷护栏读数：既有旧卷跑（核对功能尚未存在时跑的）按升级后的判分器重判的事实级悄悄漏答数与声明数。"""
    after = ROOT / "outputs" / "plan69" / "rescore_check" / "after"
    out = {}
    for d in sorted(p for p in after.iterdir() if p.is_dir()):
        summary = json.loads((d / "plan67_summary.json").read_text(encoding="utf-8"))["total"]
        out[d.name] = {"runs": summary["runs"], "facts": summary["facts"], "s4": summary["s4"],
                       "silent": summary["silent"], "declared": summary["honest_miss"],
                       "declaration_leaks": summary.get("declaration_leaks")}
    return out


# ---------------------------------------------------------------- 争议裁决包


def build_pack(records: list[dict], ratings_a: dict, ratings_b: dict, tasks: dict, out: Path) -> dict:
    """开启组里真值为争议的方面 → 裁决包（核对完成的单元，补跑的以补跑为准）。
    不含 answer_status / answer_quote（产品的判断）。"""
    items = []
    for rec in records:
        r = effective(rec)
        if r["state"] != "on" or r["fault"] or r["ac_source"] != "llm":
            continue
        task = tasks.get(r["task"]) or {}
        s4_by_id = {f["id"]: f for f in r["scoring"]["facts"]}
        for f in r["facet_rows"]:
            if f["truth"] is not None:
                continue
            text = f["text"]
            matched = []
            for fact in task.get("facts", []):
                hit = [p for p in fact.get("patterns", []) if base.pattern_match(text, p)]
                if hit:
                    matched.append({"id": fact["id"], "patterns": hit, "aliases": fact.get("aliases", []),
                                    "s4": s4_by_id.get(fact["id"], {}).get("s4"),
                                    "s4_why": s4_by_id.get(fact["id"], {}).get("s4_why", "")})
            a = ratings_a.get(r["unit"], {}).get(f["index"], {})
            b = ratings_b.get(r["unit"], {}).get(f["index"], {})
            items.append({"unit": r["unit"], "index": f["index"], "text": text, "how": f["how"],
                          "matched": matched, "a": a, "b": b, "report": scorer.report_body(r["report"])})
    lines = [
        "# plan/69 验收争议裁决包",
        "",
        "只含：方面原文、钥匙尺（事实式匹配）的结论与依据、两位评估员各自的结论与摘句、报告正文（去掉声明小节）。",
        "**不含产品核对结果的任何判断**（产品的判答、摘句、是否声明都不在这里）。",
        "",
        f"待裁决 {len(items)} 个方面。请逐条给出裁决：已答 / 没答（可简注理由）。裁决为已答的不进漏判统计；裁决为没答的按没答计。",
        "",
        "---",
        "",
    ]
    for seq, it in enumerate(items, 1):
        lines += [
            f"## 裁决项 {seq}：{it['unit']} / 方面号 {it['index']}（0 起算）",
            "",
            f"**方面原文**：{it['text']}",
            "",
            f"**争议来源**：{it['how']}",
            "",
            "**钥匙尺结论与依据**：",
        ]
        if it["matched"]:
            for m in it["matched"]:
                lines += [
                    f"- 对上事实 **{m['id']}**（命中模式词：{' ＋ '.join('[' + '、'.join(p) + ']' for p in m['patterns'])}）。",
                    f"  - 该事实的别名表：{'、'.join(m['aliases'])}。",
                    f"  - 该事实的报告命中：{'真' if m['s4'] else '假'}（判分器理由：{m['s4_why'] or '—'}）。",
                ]
        else:
            lines.append("- 方面原文未命中任何事实的模式词（钥匙尺无结论），按规则②只看两位评估员。")
        lines += [
            "",
            f"**评估员甲**：{_verdict_label(it['a'])}；摘句/依据：{it['a'].get('note') or '—'}",
            f"**评估员乙**：{_verdict_label(it['b'])}；摘句/依据：{it['b'].get('note') or '—'}",
            "",
            f"<details><summary>点开查看 {it['unit']} 报告正文（去掉声明小节）</summary>",
            "",
            "```markdown",
            it["report"].rstrip(),
            "```",
            "",
            "</details>",
            "",
            "---",
            "",
        ]
    out.mkdir(parents=True, exist_ok=True)
    (out / "adjudication_pack.md").write_text("\n".join(lines), encoding="utf-8")
    keys = [{"unit": it["unit"], "facet_index": it["index"]} for it in items]
    (out / "adjudication_candidates.json").write_text(
        json.dumps({"items": keys}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"disputes": len(items), "keys": keys}


def _verdict_label(vote: dict) -> str:
    answered = vote.get("answered")
    if answered is True:
        return "已答"
    if answered is False:
        return "未答"
    return "（缺）"


# ---------------------------------------------------------------- 主流程


def _split(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["pack", "final"])
    ap.add_argument("--work-root", required=True)
    ap.add_argument("--frozen", required=True)
    ap.add_argument("--ratings-a", required=True)
    ap.add_argument("--ratings-b", required=True)
    ap.add_argument("--ratings-key", default=None)
    ap.add_argument("--adjudications", default=None)
    ap.add_argument("--retry-root", default=None)
    ap.add_argument("--second-pass-root", default=None)
    ap.add_argument("--second-pass-ratings-a", default=None, help="第 2 遍开启组：评估员甲的 json，逗号分隔")
    ap.add_argument("--second-pass-ratings-b", default=None, help="第 2 遍开启组：评估员乙的 json，逗号分隔")
    ap.add_argument("--second-pass-ratings-key", default=None, help="第 2 遍盲判包的钥匙文件")
    ap.add_argument("--out", default=str(ROOT / "outputs" / "plan69" / "acceptance"))
    args = ap.parse_args()

    work_root, frozen, out = Path(args.work_root), Path(args.frozen), Path(args.out)
    code_to_unit = load_key(args.ratings_key)
    ratings_a = load_ratings_raw(_split(args.ratings_a), code_to_unit)
    ratings_b = load_ratings_raw(_split(args.ratings_b), code_to_unit)
    adj_by_unit = scorer.load_adjudications(args.adjudications) if args.adjudications else {}
    records = load_all(work_root, frozen, ratings_a, ratings_b, adj_by_unit,
                       Path(args.retry_root) if args.retry_root else None)
    tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    extra_on: list[dict] = []
    ratings2: tuple[dict, dict] = ({}, {})
    if args.second_pass_root:
        # 第 2 遍的单元名（P69B_…）和代号钥匙都跟第 1 遍不同：标签必须单独给，
        # 沿用第 1 遍的会把标签安到错的单元上，而且不报错。
        missing = [flag for flag, value in (
            ("--second-pass-ratings-a", args.second_pass_ratings_a),
            ("--second-pass-ratings-b", args.second_pass_ratings_b),
            ("--second-pass-ratings-key", args.second_pass_ratings_key)) if not value]
        if missing:
            raise SystemExit("给了 --second-pass-root，就必须同时给第 2 遍自己的评估员标签与钥匙，缺：" + "、".join(missing))
        key2 = load_key(args.second_pass_ratings_key)
        ratings2 = (load_ratings_raw(_split(args.second_pass_ratings_a), key2),
                    load_ratings_raw(_split(args.second_pass_ratings_b), key2))
        extra_on = [r for r in load_all(Path(args.second_pass_root), frozen, *ratings2, adj_by_unit, None)
                    if r["state"] == "on"]

    first_on = [r for r in records if r["state"] == "on"]
    first_off = [r for r in records if r["state"] == "off"]
    fact_total = sum(len(tasks[t]["facts"]) for t in sorted({r["task"] for r in first_on}))
    criteria = compute_criteria(records, extra_on)
    guards = compute_guards(first_on, first_off, fact_total)
    costs = {
        "on_first_pass": round(sum(r["cost_usd"] or 0 for r in first_on), 4),
        "off": round(sum(r["cost_usd"] or 0 for r in first_off), 4),
        "retry": round(sum(r["retry"]["cost_usd"] or 0 for r in records if r.get("retry")), 4),
        "second_pass": round(sum(r["cost_usd"] or 0 for r in extra_on), 4),
    }
    costs["total"] = round(sum(costs.values()), 4)
    checked = [effective(r) for r in records + extra_on if r["state"] == "on" and not effective(r)["fault"]]
    timings = {
        "answer_check_seconds_completed": sorted(round(r["ac_seconds"], 1) for r in checked if r["ac_source"] == "llm"),
        "answer_check_seconds_incomplete": sorted(round(r["ac_seconds"], 1) for r in checked if r["ac_source"] == "fallback"),
    }

    if args.stage == "pack":
        pack = build_pack(records, ratings_a, ratings_b, tasks, out)
        if extra_on:   # 第 2 遍的争议另出一包：文件名相同，放在 pass2 子目录
            pack["second_pass"] = build_pack(extra_on, *ratings2, tasks, out / "pass2")
        result = {"stage": "pack（未裁决）", "criteria": criteria, "guards": guards,
                  "cost_usd": costs, "timings": timings, "pack": pack,
                  "old_volume_guard": old_volume_guard()}
        (out / "acceptance_pack_summary.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "pack"}, ensure_ascii=False, indent=1))
        print(f"争议 {pack['disputes']} 个 → {out / 'adjudication_pack.md'}")
        return 0

    verdict = (
        all(criteria[k]["pass"] for k in ("c1_silent_miss", "c2_declaration_precision", "c3_incomplete",
                                         "c4_declaration_leak", "c5_unknown_facets"))
        and all(guards[k]["pass"] for k in ("g2_report_hits", "g3_wall", "g4_cost",
                                            "g5_fabrication", "g5_wrong_context"))
    )
    result = {"stage": "final", "criteria": criteria, "guards": guards, "cost_usd": costs,
              "timings": timings, "old_volume_guard": old_volume_guard(),
              "info_floor_pass": criteria["info_floor"]["pass"],
              "all_pass": verdict and criteria["info_floor"]["pass"] and criteria["unresolved_disputes"] == 0}
    out.mkdir(parents=True, exist_ok=True)
    (out / "acceptance_final.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "old_volume_guard"}, ensure_ascii=False, indent=1))
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
