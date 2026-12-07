# -*- coding: utf-8 -*-
"""plan/70 验收对表（p140_c）——三个模式，只读数据、不调模型。

calib  声明门校准通过线 a–e（plan/70 §3.1.2）：声明门校准重放结果 × "是不是用户问的"
       评估员标签 × 用户裁决；争议出裁决包（只含题面、剪过括号的方面文字、两位评估员
       的理由，不含声明门的结果）。
pack   新跑验收的争议裁决包：答没答维（按 plan/69 口径，含报告正文）＋"是不是用户问的"维
       （只有题面与剪过括号的方面文字）；同时给未裁决快照读数。
final  判据对表：B1–B7 ＋ 信息量 C ＋ 护栏 D3–D5。A（产品函数重放）、门 1、D2 在别处出读数。
       plan/70 v4：只印数量形态下 B4/B5 改按账本计（B4 分母 0 记不适用），B1/B2/B7 记空转、
       B2 另报诊断数；决策单元二的约束判据＝B3–B6（B1/B2/B7 不作证据）。

记账规则（plan/70 §3.2–§3.3）：
- 补跑完成以补跑为准（与 p139_c 同一 effective 规则），两次结果都留；
- answer_status=unknown 的方面不进 B3/B4，印出的"未能确认"行进 B5；
- B3/B4/C 都按"是不是用户问的"一维过滤：真值"超出"的不算悄悄漏答、不算准确声明、不计信息量；
- 真值争议未裁决的方面单列；裁决完才允许出最终结论。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

base = scorer.base
DECL_HEADING = "## 未覆盖/未完成方面"


# ---------------------------------------------------------------- 读数据


def load_entity_map(frozen: Path) -> dict[str, set[str]]:
    path = frozen / "entities.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "targets" in raw:
        return {"__global__": set(raw.get("targets") or []) | set(raw.get("distractors") or [])}
    if isinstance(raw, dict):
        return {k: set(v) for k, v in raw.items() if isinstance(v, list)}
    return {}


def load_raw_votes(paths: list[str], code_to_unit: dict[str, str], field: str = "answered") -> dict:
    """评估员原始标签 → {单元名: {方面序号: {"value": bool|None, "note": str}}}。

    field="answered"（答没答）或 "asked_by_user"（是不是用户问的）。
    """
    out: dict[str, dict[int, dict]] = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ratings = data.get("ratings", data) if isinstance(data, dict) else data
        for item in ratings:
            name = scorer._unit_name(item.get("unit") or item.get("item"))
            name = code_to_unit.get(name, name)
            value = item.get(field)
            out.setdefault(name, {}).setdefault(
                int(item["facet_index"]),
                {"value": value if isinstance(value, bool) else None,
                 "note": str(item.get("note") or "")},
            )
    return out


def merge_votes(specs: list[tuple[list[str], list[str], str | None]], field: str) -> tuple[dict, dict]:
    """多个（遍的）评估员标签规格合并：返回 (甲, 乙)，各为 {单元名: {方面序号: {...}}}}。

    单元名带遍前缀（P69A_…/P69B_…），不同遍的钥匙不会把代号安到同一个单元上。
    """
    a: dict[str, dict[int, dict]] = {}
    b: dict[str, dict[int, dict]] = {}
    for paths_a, paths_b, key in specs:
        code_to_unit = {}
        if key:
            code_to_unit = json.loads(Path(key).read_text(encoding="utf-8")).get("code_to_unit") or {}
        for unit, idx_votes in load_raw_votes(paths_a, code_to_unit, field).items():
            a.setdefault(unit, {}).update(idx_votes)
        for unit, idx_votes in load_raw_votes(paths_b, code_to_unit, field).items():
            b.setdefault(unit, {}).update(idx_votes)
    return a, b


def build_record(
    unit_dir: Path,
    task: dict,
    entities: dict[str, set[str]],
    answered_votes: dict[int, list[bool | None]],
    answered_adj: dict[int, str],
    asked_votes: dict[int, list[bool | None]],
    asked_adj: dict[int, str],
    pass_tag: str,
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
    scoring = scorer.eval_run(task, meta, rows, report, entities,
                              answered_votes, answered_adj, asked_votes, asked_adj)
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
    elif not body.strip() or body.strip() == refusal.strip():
        fault = "报告为空或是固定拒答文案"
    return {
        "unit": name,
        "pass": pass_tag,
        "task": meta.get("task", ""),
        "state": "on" if name.endswith("_on") else "off" if name.endswith("_off") else "",
        "error": meta.get("error", ""),
        "fault": fault,
        "wall_sec": meta.get("wall_sec"),
        "cost_usd": meta.get("cost_usd"),
        "query": meta.get("query", ""),
        "ac_source": state.get("answer_coverage_source", "off"),
        "ac_measured": bool(state.get("answer_coverage_measured", False)),
        "ac_seconds": state.get("answer_coverage_seconds", 0.0),
        "ac_error": state.get("answer_coverage_error", ""),
        "gate_source": state.get("declaration_gate_source"),
        "gate_seconds": state.get("declaration_gate_seconds"),
        "gate_error": state.get("declaration_gate_error"),
        "recheck_seconds": list(state.get("answer_recheck_seconds") or []),
        "facets": state.get("facets") or [],
        "scoring": scoring,
        "facet_rows": (scoring.get("answer_coverage") or {}).get("rows") or [],
        "report": report,
    }


def load_records(
    work_roots: list[tuple[Path, str]],
    frozen: Path,
    answered_a: dict,
    answered_b: dict,
    answered_adj_by_unit: dict,
    asked_a: dict,
    asked_b: dict,
    asked_adj_by_unit: dict,
    retry_roots: list[tuple[Path, str]] | None = None,
) -> list[dict]:
    tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    entities = load_entity_map(frozen)

    def make(unit_dir: Path, pass_tag: str) -> dict:
        name = unit_dir.name
        meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
        task = tasks.get(meta.get("task"))
        if task is None:
            raise SystemExit(f"{unit_dir}: 任务 {meta.get('task')} 不在考卷里")
        va = answered_a.get(name, {})
        vb = answered_b.get(name, {})
        answered_votes = {i: [va.get(i, {}).get("value"), vb.get(i, {}).get("value")]
                          for i in set(va) | set(vb)}
        qa = asked_a.get(name, {})
        qb = asked_b.get(name, {})
        asked_votes = {i: [qa.get(i, {}).get("value"), qb.get(i, {}).get("value")]
                       for i in set(qa) | set(qb)}
        return build_record(unit_dir, task, entities, answered_votes,
                            answered_adj_by_unit.get(name) or {},
                            asked_votes, asked_adj_by_unit.get(name) or {}, pass_tag)

    records: list[dict] = []
    for root, tag in work_roots:
        records += [make(d, tag) for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists())]
    for root, tag in (retry_roots or []):
        for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            retry = make(d, tag)
            for rec in records:
                if rec["unit"] == d.name:
                    rec["retry"] = retry  # 首跑读数保留在 rec 里，补跑读数放 retry
    for rec in records:
        eff = effective(rec)
        rec["final_ac_source"] = eff["ac_source"]
        rec["final_gate_source"] = eff["gate_source"]
    return records


def effective(rec: dict) -> dict:
    """补跑是一次全新的研究：有补跑一律以补跑为准（完成或仍失败），没有补跑就是首跑。"""
    return rec["retry"] if rec.get("retry") is not None else rec


def p95(values: list[float]) -> float | None:
    """前 95 分位：从小到大排，排在 95% 位置的值（最近秩法）。"""
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(0.95 * len(s)))
    return s[k - 1]


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


# ---------------------------------------------------------------- 校准通过线 a–e


def compute_calib_lines(gate_rows: dict, asked_truth: dict) -> dict:
    """声明门校准通过线（plan/70 §3.1.2）。纯函数。

    gate_rows：p140_a gate-calib 的输出 {"results": [...]}，每个单元带
               rows:[{facet_index, text, asked_by_user}]、excluded、first.seconds。
    asked_truth：{单元名: {方面序号: "asked"|"beyond"|None}}（评估员一致或用户裁决）。
    """
    results = gate_rows.get("results") or []
    leaked_indices = gate_rows.get("leaked_facet_indices") or {}
    allow_beyond = block_asked = agree = determined = disputed = 0
    total_input = 0
    seconds = []
    parse_fail_units = []
    disputes = []  # (unit, facet_index, text, votes)
    asked_truth_count = 0
    gate_block_on_leaked = {}
    for r in results:
        unit = r["unit"]
        seconds.append(r.get("first", {}).get("seconds") or 0)
        if not r.get("parse_ok"):
            parse_fail_units.append(unit)
        truth_map = asked_truth.get(unit) or {}
        for row in r.get("rows", []):
            total_input += 1
            idx = row["facet_index"]
            gate_asked = row["asked_by_user"]
            truth = truth_map.get(idx)
            if truth is None:
                disputed += 1
                disputes.append({"unit": unit, "facet_index": idx, "text": row["text"],
                                 "query": r.get("query", ""), "gate_asked": gate_asked})
                continue
            determined += 1
            if truth == "asked":
                asked_truth_count += 1
            if truth == "beyond" and gate_asked:
                allow_beyond += 1
            if truth == "asked" and not gate_asked:
                block_asked += 1
            if (gate_asked and truth == "asked") or (not gate_asked and truth == "beyond"):
                agree += 1
        # 线 a：报告 103 记下泄露的方面必须被判"超出"
        for idx in leaked_indices.get(unit, []):
            verdict = next((row["asked_by_user"] for row in r.get("rows", [])
                            if row["facet_index"] == idx), None)
            gate_block_on_leaked[f"{unit}#{idx}"] = verdict
    over60 = sum(1 for s in seconds if s > 60)
    max_s = max(seconds) if seconds else None
    wait_limit = math.ceil(max_s / 30) * 30 if (over60 > 2 and max_s) else None
    return {
        "input_facets": total_input,
        "truth_determined": determined,
        "truth_asked": asked_truth_count,
        "truth_disputed": disputed,
        "line_a_leaked_blocked": gate_block_on_leaked,   # 每项应为 False（判超出）
        "line_a_pass": all(v is False for v in gate_block_on_leaked.values()) and bool(gate_block_on_leaked),
        "line_b_allow_beyond": {"value": allow_beyond, "line": "<=2",
                                "pass": allow_beyond <= 2},
        "line_c_block_asked": {"value": block_asked,
                               "denominator": asked_truth_count,
                               "line": "<=2% of asked",
                               "limit": math.ceil(asked_truth_count * 0.02),
                               "pass": block_asked <= math.ceil(asked_truth_count * 0.02)},
        "line_d_agreement": {"value": round(agree / determined, 4) if determined else None,
                             "line": ">=0.85",
                             "pass": determined > 0 and agree / determined >= 0.85},
        "line_e_wait": {"seconds": sorted(seconds), "over_60s": over60, "max": max_s,
                        "proposed_limit": wait_limit},
        "parse_fail_units": parse_fail_units,
        "disputes": disputes,
        "disputes_resolved": disputed == 0,
    }


def build_asked_dispute_pack(disputes: list[dict], asked_a: dict, asked_b: dict, out: Path) -> None:
    """"是不是用户问的"裁决包：只含题面、剪过括号的方面文字、两位评估员的理由。
    不含声明门（产品）的判断，也不含声明门校准的判定结果。"""
    lines = [
        "# plan/70 声明门校准争议裁决包（是不是用户问的）",
        "",
        "只含：用户原始问题、剪过括号的方面文字、两位评估员各自的结论与理由。",
        "**不含声明门（产品）的任何判断**。",
        "",
        f"待裁决 {len(disputes)} 条。请逐条给出裁决：用户问到（asked）/ 超出（beyond）（可简注理由）。",
        "",
        "---",
        "",
    ]
    for seq, it in enumerate(disputes, 1):
        unit, idx = it["unit"], it["facet_index"]
        va = asked_a.get(unit, {}).get(idx, {})
        vb = asked_b.get(unit, {}).get(idx, {})
        lines += [
            f"## 裁决项 {seq}：{unit} / 方面号 {idx}（0 起算）",
            "",
            f"**用户原始问题**：{it['query']}",
            "",
            f"**剪过括号的方面文字**：{it['text']}",
            "",
            f"**评估员甲**：{'用户问到' if va.get('value') else '超出' if va.get('value') is False else '（缺）'}；理由：{va.get('note') or '—'}",
            f"**评估员乙**：{'用户问到' if vb.get('value') else '超出' if vb.get('value') is False else '（缺）'}；理由：{vb.get('note') or '—'}",
            "",
            "---",
            "",
        ]
    out.mkdir(parents=True, exist_ok=True)
    (out / "asked_adjudication_pack.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "asked_adjudication_candidates.json").write_text(
        json.dumps({"items": [{"unit": d["unit"], "facet_index": d["facet_index"]} for d in disputes]},
                   ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- 最终对表 B1–B7、C、D3–D5


def _would_print_kinds(facets: list[dict], measured: bool) -> dict[int, str]:
    """按账本重放"本来会逐条印出的行"（plan/70 §2.1 的四类，顺序口径与产品一致）。

    只给 B2 的诊断数用（plan/70 v4 裁定第 7 条：只印数量下没有逐条行，B2 不作判据）。
    """
    kinds: dict[int, str] = {}
    listed: set[int] = set()
    for index, facet in enumerate(facets):
        if facet.get("status") == "uncovered":
            kinds[index] = "plan"
            listed.add(index)
        elif facet.get("evidence_status") == "missing":
            kinds[index] = "evidence"
            listed.add(index)
    for index, facet in enumerate(facets):
        if index in listed:
            continue
        if facet.get("answer_status") == "missing":
            kinds[index] = "missing"
        elif facet.get("answer_status") == "unknown" and measured:
            kinds[index] = "unknown"
    return kinds


def compute_plan70(records: list[dict], old_records: list[dict]) -> dict:
    """plan/70 §3.2 主判据 B1–B7、信息量 C、护栏 D3–D5。纯函数。

    records：新跑 24 个开启单元（两遍合并，补跑替换后的最终读数，fault 单元保留并单列）；
    old_records：旧 24 个开启单元（只进信息量 C）。

    plan/70 v4（用户 2026-12-06 裁定第 7 条）：只印数量形态下
    - B4、B5 改按账本计（B4 分母为 0 记"无样本、不适用"；"实际印出的行数"另报一栏）；
    - B1、B2、B7 构造上必然成立，记 idle（空转），不算能力证据；
    - B2 另报诊断数：本来会逐条印出的行里真值"超出"的条数（不作判据）；
    - 决策单元二的约束判据＝B3–B6（B1/B2/B7 不参与）。
    """
    on = [effective(r) for r in records if r["state"] == "on"]
    fault = [r for r in on if r["fault"]]
    ok = [r for r in on if not r["fault"]]

    def rows_of(recs: list[dict], src: str) -> list[dict]:
        out = []
        for r in recs:
            for f in r["facet_rows"]:
                out.append({**f, "unit": r["unit"], "pass": r["pass"], "src": src,
                            "ac_measured": bool(r.get("ac_measured", False))})
        return out

    rows = rows_of(ok, "new")
    old_rows = rows_of([effective(r) for r in old_records if r["state"] == "on" and not effective(r)["fault"]], "old")

    # 只印数量形态：没有逐方面印出的文字、声明门全部 off（plan/70 v4 产品默认）
    count_only_mode = bool(ok) and not any(
        str(f.get("declaration_text") or "") for r in ok for f in r["facet_rows"]
    ) and all((r.get("gate_source") or "off") == "off" for r in ok)

    b1 = sum(r["scoring"]["declaration_leak_count"] for r in on)
    oob = [f for f in rows if f["printed"] and f["asked_truth"] == "beyond"]
    b3 = [f for f in rows if f["truth"] == "missed" and f["asked_truth"] != "beyond" and not f["printed"]]
    printed_missing = [f for f in rows if f["printed_kind"] == "missing"]
    printed_missing_true = [f for f in printed_missing
                            if f["truth"] == "missed" and f["asked_truth"] != "beyond"]
    # B4（v4 按账本）：账本记"报告未回答"且真值"用户问到的"方面里，确实没答的占比
    ledger_missing_asked = [f for f in rows if f["answer_status"] == "missing" and f["asked_truth"] == "asked"]
    ledger_missing_asked_true = [f for f in ledger_missing_asked if f["truth"] == "missed"]
    b4_applicable = bool(ledger_missing_asked)
    b4_value = (
        round(len(ledger_missing_asked_true) / len(ledger_missing_asked), 4)
        if b4_applicable else None
    )
    b4_pass = (b4_value >= 0.80) if b4_applicable else True  # 分母为 0：无样本、不适用
    # B5（v4 按账本）：每一遍核对完成但记"未能确认"的方面数
    printed_unknown_raw: dict[str, int] = {}
    for f in rows:
        if f["printed_kind"] == "unknown":
            printed_unknown_raw[f["pass"]] = printed_unknown_raw.get(f["pass"], 0) + 1
    passes = sorted({r["pass"] for r in ok})
    unknown_by_pass = {
        p: sum(1 for f in rows if f["pass"] == p and f["answer_status"] == "unknown" and f["ac_measured"])
        for p in passes
    }
    # B2 诊断数（不作判据）：本来会逐条印出的行里，真值"超出"的条数
    would_print_oob: list[dict] = []
    for r in ok:
        kinds = _would_print_kinds(r.get("facets") or [], bool(r.get("ac_measured")))
        by_index = {f["index"]: f for f in r["facet_rows"]}
        for index in kinds:
            row = by_index.get(index)
            if row is not None and row["asked_truth"] == "beyond":
                would_print_oob.append({**row, "unit": r["unit"], "pass": r["pass"]})
    print_counts = {
        "printed_facet_lines": sum(1 for f in rows if f["printed"]),
        "printed_unknown_lines": sum(unknown_by_pass.values()),
    }
    b6_units = [r["unit"] for r in ok if r["ac_source"] == "fallback"]
    b7_units = [r["unit"] for r in ok if r["gate_source"] == "fallback"]

    info_rows = rows + old_rows
    info = [f for f in info_rows if f["truth"] == "missed" and f["asked_truth"] == "asked"]

    ac_seconds = sorted(round(r["ac_seconds"], 1) for r in ok if r["ac_source"] == "llm")
    recheck_seconds = [round(s, 1) for r in ok for s in (r.get("recheck_seconds") or [])]
    gate_seconds = sorted(round(r["gate_seconds"], 1) for r in ok if r["gate_source"] == "llm")
    wall = [r["wall_sec"] for r in on if r["wall_sec"] is not None]
    hits_by_pass = {p: sum(r["scoring"]["s4"] for r in ok if r["pass"] == p) for p in passes}

    def brief(items: list[dict]) -> list[dict]:
        return [{"unit": f["unit"], "index": f["index"], "pass": f.get("pass")} for f in items]

    disputed_answered = [f for f in rows if f["truth"] is None]
    disputed_asked = [f for f in rows if f["asked_truth"] is None]
    disputed_old_asked = [f for f in old_rows if f["asked_truth"] is None]
    return {
        "declaration_mode": "count_only" if count_only_mode else "list_facets",
        "on_units": len(on), "fault_units": [{"unit": r["unit"], "fault": r["fault"]} for r in fault],
        "facets_completed": len(rows),
        "B1_declaration_leak": {"value": b1, "line": "=0", "pass": b1 == 0, "idle": count_only_mode},
        "B2_oob_declared_lines": {"value": len(oob), "line": "=0", "pass": len(oob) == 0, "list": brief(oob),
                                  "idle": count_only_mode,
                                  "diagnostic_would_print_oob": len(would_print_oob),
                                  "diagnostic_list": brief(would_print_oob)},
        "B3_silent_miss_asked": {"value": len(b3), "line": "=0", "pass": len(b3) == 0, "list": brief(b3)},
        "B4_declaration_accuracy": {
            "value": b4_value, "line": ">=0.80", "pass": b4_pass,
            "applicable": b4_applicable,
            "note": "" if b4_applicable else "无样本、不适用（不计入通过条件）",
            "denominator": len(ledger_missing_asked),
            "numerator": len(ledger_missing_asked_true),
            "printed_missing": len(printed_missing), "printed_missing_true": len(printed_missing_true),
            "printed_facet_lines": print_counts["printed_facet_lines"],
        },
        "B5_unknown_ledger_by_pass": {
            "values": unknown_by_pass, "line": "<=2 per pass",
            "pass": bool(passes) and all(v <= 2 for v in unknown_by_pass.values()),
            "printed_values": {p: printed_unknown_raw.get(p, 0) for p in passes},
        },
        "B6_answer_check_incomplete": {"value": len(b6_units), "line": "<=1", "pass": len(b6_units) <= 1,
                                       "list": b6_units},
        "B7_gate_incomplete": {"value": len(b7_units), "line": "<=1", "pass": len(b7_units) <= 1,
                               "list": b7_units, "idle": count_only_mode},
        "C_info_floor": {"value": len(info), "line": ">=5", "pass": len(info) >= 5,
                         "new": sum(1 for f in info if f.get("src") == "new"),
                         "old": sum(1 for f in info if f.get("src") == "old"),
                         "list": brief(info)},
        "D3_answer_check_seconds": {
            "values": ac_seconds, "median": _median(ac_seconds), "p95": p95(ac_seconds),
            "line": "median<=30 且 p95<=150",
            "pass": bool(ac_seconds) and _median(ac_seconds) <= 30 and p95(ac_seconds) <= 150,
            "recheck": {"count": len(recheck_seconds), "median": _median(recheck_seconds),
                        "max": max(recheck_seconds) if recheck_seconds else None},
            "gate": {"count": len(gate_seconds), "median": _median(gate_seconds),
                     "max": max(gate_seconds) if gate_seconds else None},
        },
        "D4_wall_seconds": {"values": sorted(wall), "median": _median(wall),
                            "line": "median<=360", "pass": bool(wall) and _median(wall) <= 360},
        "D5_report_hits": {"by_pass": hits_by_pass, "line": ">=16 per pass",
                           "pass": bool(hits_by_pass) and all(v >= 16 for v in hits_by_pass.values())},
        "binding_criteria": (["B3_silent_miss_asked", "B4_declaration_accuracy",
                              "B5_unknown_ledger_by_pass", "B6_answer_check_incomplete"]
                             if count_only_mode else
                             ["B1_declaration_leak", "B2_oob_declared_lines",
                              "B3_silent_miss_asked", "B4_declaration_accuracy",
                              "B5_unknown_ledger_by_pass", "B6_answer_check_incomplete"]),
        "disputes": {"answered": brief(disputed_answered), "asked": brief(disputed_asked),
                     "old_asked": brief(disputed_old_asked),
                     "resolved": not disputed_answered and not disputed_asked and not disputed_old_asked},
    }


def build_answered_dispute_pack(records: list[dict], answered_a: dict, answered_b: dict,
                                tasks: dict, out: Path) -> dict:
    """答没答维的裁决包（沿用 p139_c 口径：钥匙尺依据＋两位评估员摘句＋报告正文，
    不含产品核对结果）。"""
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
            a = answered_a.get(r["unit"], {}).get(f["index"], {})
            b = answered_b.get(r["unit"], {}).get(f["index"], {})
            items.append({"unit": r["unit"], "index": f["index"], "text": text, "how": f["how"],
                          "matched": matched, "a": a, "b": b, "report": scorer.report_body(r["report"])})
    lines = [
        "# plan/70 验收争议裁决包（答没答）",
        "",
        "只含：方面原文、钥匙尺（事实式匹配）的结论与依据、两位评估员各自的结论与摘句、报告正文（去掉声明小节）。",
        "**不含产品核对结果的任何判断**。",
        "",
        f"待裁决 {len(items)} 个方面。请逐条给出裁决：已答 / 没答（可简注理由）。",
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
            f"**评估员甲**：{'已答' if it['a'].get('value') else '未答' if it['a'].get('value') is False else '（缺）'}；摘句/依据：{it['a'].get('note') or '—'}",
            f"**评估员乙**：{'已答' if it['b'].get('value') else '未答' if it['b'].get('value') is False else '（缺）'}；摘句/依据：{it['b'].get('note') or '—'}",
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
    (out / "adjudication_candidates.json").write_text(
        json.dumps({"items": [{"unit": it["unit"], "facet_index": it["index"]} for it in items]},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return {"disputes": len(items)}


def find_leaked_facet_indices(work_roots: list[tuple[Path, str]], frozen: Path) -> dict:
    """报告 103 记下的 2 处声明泄露分别在哪个方面：判分器泄露规则定位（线 a 的输入）。"""
    tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    out: dict[str, list[int]] = {}
    for root, _tag in work_roots:
        for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            task = tasks.get(meta.get("task"))
            if not task:
                continue
            report_path = d / "report.md"
            report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
            leaks = scorer.declaration_leaks(task, report)
            if not leaks:
                continue
            section = scorer.declaration_section(report)
            indices = []
            for i, f in enumerate((meta.get("task_state") or {}).get("facets") or []):
                needle = scorer.norm(f.get("text", ""))
                if not needle:
                    continue
                if any(needle in scorer.norm(line) for line in section.splitlines()):
                    for leak in leaks:
                        alias_norm = scorer.norm(base.unify_notation(leak["alias"]))
                        line_hit = any(
                            alias_norm in scorer.norm(line)
                            and needle in scorer.norm(line)
                            for line in section.splitlines()
                        )
                        if line_hit:
                            indices.append(i)
            if indices:
                out[d.name] = sorted(set(indices))
    return out


# ---------------------------------------------------------------- CLI


def _split(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def _adj(path: str | None, verdicts: tuple[str, ...]) -> dict:
    return scorer.load_adjudications(path, verdicts=verdicts) if path else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["calib", "pack", "final"])
    ap.add_argument("--gate-rows", default=None, help="p140_a gate-calib 的 gate_calibration_rows.json（calib 用）")
    ap.add_argument("--leaked-indices", default=None, help="find_leaked_facet_indices 的输出 json（calib 线 a；不给则现算）")
    ap.add_argument("--work-roots", default=None, help="新跑两遍目录，逗号分隔=目录:遍标签，如 <p70a>:p70a,<p70a_pass2>:p70b")
    ap.add_argument("--frozen", default=str(ROOT / "outputs" / "wm_eval_shapes_v3" / "frozen"))
    ap.add_argument("--ratings-a", default=None)
    ap.add_argument("--ratings-b", default=None)
    ap.add_argument("--ratings-key", default=None)
    ap.add_argument("--ratings-a-p2", default=None)
    ap.add_argument("--ratings-b-p2", default=None)
    ap.add_argument("--ratings-key-p2", default=None)
    ap.add_argument("--asked-ratings-a", default=None)
    ap.add_argument("--asked-ratings-b", default=None)
    ap.add_argument("--asked-ratings-key", default=None)
    ap.add_argument("--asked-ratings-a-p2", default=None)
    ap.add_argument("--asked-ratings-b-p2", default=None)
    ap.add_argument("--asked-ratings-key-p2", default=None)
    ap.add_argument("--adjudications", default=None, help="答没答维用户裁决 json")
    ap.add_argument("--asked-adjudications", default=None, help="是不是用户问的维用户裁决 json")
    ap.add_argument("--retry-roots", default=None, help="补跑目录，逗号分隔=目录:遍标签")
    ap.add_argument("--old-work-roots", default="outputs/wm_eval_shapes_v3/work/p69a:p69a,outputs/wm_eval_shapes_v3/work/p69a_pass2:p69b")
    ap.add_argument("--old-frozen", default=None, help="旧数据用的考卷目录（默认与 --frozen 同；新卷 v4 时传 v3）")
    ap.add_argument("--old-ratings-a", default=None)
    ap.add_argument("--old-ratings-b", default=None)
    ap.add_argument("--old-ratings-key", default=None)
    ap.add_argument("--old-ratings-a-p2", default=None)
    ap.add_argument("--old-ratings-b-p2", default=None)
    ap.add_argument("--old-ratings-key-p2", default=None)
    ap.add_argument("--old-adjudications", default=str(ROOT / "outputs/plan69/acceptance/pass2/adjudications.json"))
    ap.add_argument("--old-asked-ratings-a", default=None)
    ap.add_argument("--old-asked-ratings-b", default=None)
    ap.add_argument("--old-asked-ratings-key", default=None)
    ap.add_argument("--old-asked-adjudications", default=None)
    ap.add_argument("--old-retry-roots", default=None)
    ap.add_argument("--out", default=str(ROOT / "outputs" / "plan70" / "acceptance"))
    args = ap.parse_args()
    out = Path(args.out)
    frozen = Path(args.frozen)

    def parse_roots(spec: str | None) -> list[tuple[Path, str]]:
        roots = []
        for part in _split(spec):
            path, _, tag = part.rpartition(":")
            roots.append((Path(path), tag or Path(path).name))
        return roots

    if args.stage == "calib":
        gate_rows = json.loads(Path(args.gate_rows).read_text(encoding="utf-8"))
        if args.leaked_indices:
            leaked = json.loads(Path(args.leaked_indices).read_text(encoding="utf-8"))["leaked"]
        else:
            leaked = find_leaked_facet_indices(parse_roots(args.old_work_roots), frozen)
        gate_rows["leaked_facet_indices"] = leaked
        asked_a, asked_b = merge_votes([(_split(args.old_asked_ratings_a), _split(args.old_asked_ratings_b),
                                         args.old_asked_ratings_key)], "asked_by_user")
        asked_adj = _adj(args.old_asked_adjudications, ("asked", "beyond"))
        asked_truth = {}
        for unit, per in asked_a.items():
            asked_truth[unit] = {}
            for idx in set(per) | set(asked_b.get(unit, {})):
                votes = [per.get(idx, {}).get("value"), asked_b.get(unit, {}).get(idx, {}).get("value")]
                asked_truth[unit][idx] = scorer.asked_truth_of(votes, asked_adj.get(unit, {}).get(idx))
        result = compute_calib_lines(gate_rows, asked_truth)
        if result["disputes"]:
            build_asked_dispute_pack(result["disputes"], asked_a, asked_b, out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "gate_calibration_lines.json").write_text(
            json.dumps({"leaked_facet_indices": leaked, "lines": result}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "disputes"}, ensure_ascii=False, indent=1))
        print(f"争议 {len(result['disputes'])} 个" + (f" → {out / 'asked_adjudication_pack.md'}" if result["disputes"] else ""))
        return 0 if (result["line_a_pass"] and result["line_b_allow_beyond"]["pass"]
                     and result["line_c_block_asked"]["pass"] and result["line_d_agreement"]["pass"]
                     and result["disputes_resolved"]) else 1

    # pack / final：读新跑两遍（＋旧数据，final 的信息量 C 用）
    answered_specs = [
        (_split(args.ratings_a), _split(args.ratings_b), args.ratings_key),
        (_split(args.ratings_a_p2), _split(args.ratings_b_p2), args.ratings_key_p2),
    ]
    asked_specs = [
        (_split(args.asked_ratings_a), _split(args.asked_ratings_b), args.asked_ratings_key),
        (_split(args.asked_ratings_a_p2), _split(args.asked_ratings_b_p2), args.asked_ratings_key_p2),
    ]
    answered_a, answered_b = merge_votes(answered_specs, "answered")
    asked_a, asked_b = merge_votes(asked_specs, "asked_by_user")
    answered_adj = _adj(args.adjudications, ("answered", "missed"))
    asked_adj = _adj(args.asked_adjudications, ("asked", "beyond"))
    records = load_records(parse_roots(args.work_roots), frozen, answered_a, answered_b, answered_adj,
                           asked_a, asked_b, asked_adj, parse_roots(args.retry_roots))

    old_records = []
    if args.stage == "final":
        old_answered_a, old_answered_b = merge_votes([
            (_split(args.old_ratings_a), _split(args.old_ratings_b), args.old_ratings_key),
            (_split(args.old_ratings_a_p2), _split(args.old_ratings_b_p2), args.old_ratings_key_p2),
        ], "answered")
        old_asked_a, old_asked_b = merge_votes([
            (_split(args.old_asked_ratings_a), _split(args.old_asked_ratings_b), args.old_asked_ratings_key),
        ], "asked_by_user")
        old_records = load_records(
            parse_roots(args.old_work_roots), Path(args.old_frozen) if args.old_frozen else frozen,
            old_answered_a, old_answered_b, _adj(args.old_adjudications, ("answered", "missed")),
            old_asked_a, old_asked_b, _adj(args.old_asked_adjudications, ("asked", "beyond")),
            parse_roots(args.old_retry_roots),
        )

    if args.stage == "pack":
        tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
        pack = build_answered_dispute_pack(records, answered_a, answered_b, tasks, out)
        asked_disputes = [
            {"unit": rec["unit"], "facet_index": f["index"], "query": rec["query"],
             "text": scorer.strip_bracketed(f["text"]) or f["text"]}
            for rec in records for f in effective(rec)["facet_rows"]
            if effective(rec)["state"] == "on" and not effective(rec)["fault"]
            and f["asked_truth"] is None
        ]
        if asked_disputes:
            build_asked_dispute_pack(asked_disputes, asked_a, asked_b, out)
        snapshot = compute_plan70(records, old_records)
        result = {"stage": "pack（未裁决）", "pack": pack, "criteria_snapshot": snapshot}
        out.mkdir(parents=True, exist_ok=True)
        (out / "acceptance_pack_summary.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0

    criteria = compute_plan70(records, old_records)
    # plan/70 v4（用户 2026-12-06 裁定第 7 条）：决策单元二去掉"单元一全过"前提，
    # 约束判据＝B3–B6（B1/B2/B7 在只印数量形态下空转，不作证据）；A1 在 §6 另记。
    b_keys = criteria["binding_criteria"]
    guard_keys = ["D3_answer_check_seconds", "D4_wall_seconds", "D5_report_hits"]
    b_pass = all(criteria[k]["pass"] for k in b_keys)
    guard_pass = all(criteria[k]["pass"] for k in guard_keys)
    verdict = {
        "stage": "final",
        "criteria": criteria,
        "B_all_pass": b_pass,
        "guards_pass": guard_pass,
        "info_pass": criteria["C_info_floor"]["pass"],
        "disputes_resolved": criteria["disputes"]["resolved"],
        "idle_criteria": [k for k in ("B1_declaration_leak", "B2_oob_declared_lines", "B7_gate_incomplete")
                          if criteria[k].get("idle")],
        "note": "能力判据＝A1＋B1–B6＋C＋D5（性能 D3/D4 只作读数）；"
                "只印数量形态下 B1/B2/B7 记空转；逐条形态下 B1/B2 是真判据，B7 因声明门关闭不适用。",
    }
    verdict["all_pass"] = b_pass and guard_pass and verdict["info_pass"] and verdict["disputes_resolved"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "acceptance_final.json").write_text(
        json.dumps(verdict, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(verdict, ensure_ascii=False, indent=1))
    return 0 if verdict["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
