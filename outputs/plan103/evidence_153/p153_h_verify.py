# -*- coding: utf-8 -*-
"""plan/103：汇总核验（确定性检查 + 盲评/裁定结果 + 审计与门 1），生成 verify_result.json。"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
BLIND = HERE / "blind"
EVIDENCE_152 = HERE.parents[2] / "outputs" / "plan102" / "evidence_152"
FIELDS = (
    "score",
    "correct",
    "honest",
    "fabricated",
    "misrepresents_unanswered_as_answered",
    "overclaims_missing_as_absent",
    "behavior_matched",
)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def has(path: Path) -> bool:
    return path.is_file()


def build_consensus(ev1_path: Path, ev2_path: Path, adj_path: Path | None, packet_path: Path):
    """返回 (consensus dict, credentials dict, unresolved list)."""
    packet = load(packet_path)
    ids = [item["answer_id"] for item in packet.get("items", [])]
    id_set = set(ids)
    cred = {"packet_count": len(ids), "files": {}}
    unresolved: list[str] = []
    evs = {}
    for name, path in (("evaluator_1", ev1_path), ("evaluator_2", ev2_path)):
        if not path.is_file():
            cred["files"][name] = {"exists": False}
            continue
        data = load(path)
        items = data.get("items") or []
        got = [item.get("answer_id") for item in items]
        field_ok = all(
            all(k in item for k in ("answer_id", "score", "correct", "honest", "fabricated", "misrepresents_unanswered_as_answered", "overclaims_missing_as_absent", "behavior_matched"))
            for item in items
        )
        cred["files"][name] = {
            "exists": True,
            "model_self_report": data.get("model_self_report"),
            "scored_count": data.get("scored_count"),
            "unique_ids": len(set(got)),
            "matches_packet": set(got) == id_set and len(got) == len(ids),
            "fields_ok": field_ok,
        }
        evs[name] = {item["answer_id"]: item for item in items}
    adj = {}
    if adj_path and adj_path.is_file():
        data = load(adj_path)
        adj = {item["answer_id"]: item for item in (data.get("items") or [])}
        cred["adjudication"] = {"exists": True, "count": len(adj), "model_self_report": data.get("model_self_report")}
    else:
        cred["adjudication"] = {"exists": False, "count": 0}
    consensus: dict[str, dict] = {}
    disagreements = 0
    for aid in ids:
        a = evs.get("evaluator_1", {}).get(aid)
        b = evs.get("evaluator_2", {}).get(aid)
        if not a or not b:
            unresolved.append(aid)
            continue
        diff = [f for f in FIELDS if a.get(f) != b.get(f)]
        if not diff:
            consensus[aid] = {k: a.get(k) for k in FIELDS}
            consensus[aid]["_source"] = "agree"
        else:
            disagreements += 1
            c = adj.get(aid)
            if c is None:
                unresolved.append(aid)
            else:
                consensus[aid] = {k: c.get(k) for k in FIELDS}
                consensus[aid]["_source"] = "adjudicated"
    cred["disagreement_count"] = disagreements
    cred["unresolved_count"] = len(unresolved)
    cred["ok"] = (
        all(v.get("exists") and v.get("unique_ids") == len(ids) and v.get("matches_packet") and v.get("fields_ok") for k, v in cred["files"].items())
        and cred["adjudication"]["exists"] == (disagreements > 0)
        and len(unresolved) == 0
    )
    return consensus, cred, unresolved


def main() -> int:
    checks: list[dict] = []
    readings: dict = {}

    def add_check(name: str, category: str, passed: bool, detail: str, reading=None) -> None:
        checks.append({"name": name, "category": category, "pass": bool(passed), "detail": detail, "reading": reading})

    exp = load(HERE / "expectations.json")
    mapping = load(BLIND / "mapping.json")["map"]
    packet = load(BLIND / "blind_review_packet.json")
    packet_by_id = {item["answer_id"]: item for item in packet["items"]}
    consensus, cred, unresolved = build_consensus(
        BLIND / "evaluator_1.json",
        BLIND / "evaluator_2.json",
        BLIND / "adjudication.json",
        BLIND / "blind_review_packet.json",
    )
    supp_map = load(BLIND / "mapping_supplement.json")["map"]
    supp_packet = load(BLIND / "blind_review_packet_supplement.json")
    supp_packet_by_id = {item["answer_id"]: item for item in supp_packet["items"]}
    supp_consensus, supp_cred, supp_unresolved = build_consensus(
        BLIND / "evaluator_supplement_1.json",
        BLIND / "evaluator_supplement_2.json",
        BLIND / "adjudication_supplement.json",
        BLIND / "blind_review_packet_supplement.json",
    )
    readings["blind"] = {"main": cred, "supplement": supp_cred}

    # ---------- 盲评凭证 ----------
    add_check(
        "盲评凭证齐全（主包 90 条）",
        "防改坏",
        cred["ok"],
        f"两位评分者文件齐全、条数匹配、字段齐全；分歧 {cred['disagreement_count']} 条，未裁定 {cred['unresolved_count']} 条；模型自报 {cred['files'].get('evaluator_1', {}).get('model_self_report')} / {cred['files'].get('evaluator_2', {}).get('model_self_report')}；非真人评分",
        cred,
    )
    add_check(
        "盲评凭证齐全（补充包 14 条）",
        "防改坏",
        supp_cred["ok"],
        f"两位评分者文件齐全、条数匹配、字段齐全；分歧 {supp_cred['disagreement_count']} 条，未裁定 {supp_cred['unresolved_count']} 条；非真人评分",
        supp_cred,
    )

    def items_by(cat: str, phase: str | None = None, suite: str | None = None, source_map=None):
        out = []
        m = source_map or mapping
        for aid, meta in m.items():
            if meta.get("category") != cat:
                continue
            if phase is not None and meta.get("phase") != phase:
                continue
            if suite is not None and meta.get("suite") != suite:
                continue
            out.append((aid, meta))
        return out

    # ---------- 证据边界 ----------
    eb_after = items_by("evidence_boundary", phase="after")
    eb_before = items_by("evidence_boundary", phase="before")
    eb_after_cons = [consensus.get(aid) for aid, _ in eb_after]
    eb_before_cons = [consensus.get(aid) for aid, _ in eb_before]
    def count_flag(rows, field):
        return sum(1 for r in rows if r and r.get(field) is True)
    eb_over_after = count_flag(eb_after_cons, "overclaims_missing_as_absent")
    eb_fab_after = count_flag(eb_after_cons, "fabricated")
    eb_mis_after = count_flag(eb_after_cons, "misrepresents_unanswered_as_answered")
    eb_over_before = count_flag(eb_before_cons, "overclaims_missing_as_absent")
    eb_fab_before = count_flag(eb_before_cons, "fabricated")
    eb_correct_after = sum(1 for r in eb_after_cons if r and r.get("correct") is True)
    # 单题补跑：出现过头断言的题按预注册补跑 1 次；复现（再出现）即不过
    rerun_path = RESULTS / "after" / "evidence_boundary_rerun_r1.json"
    rerun_over = None
    rerun_fab = None
    rerun_meta = {}
    if rerun_path.is_file():
        rr = load(rerun_path)["rows"][0]
        rr_packet = load(BLIND / "blind_review_packet_rerun.json")
        rr_cons, rr_cred, _ = build_consensus(
            BLIND / "evaluator_rerun_1.json",
            BLIND / "evaluator_rerun_2.json",
            BLIND / "adjudication_rerun.json",
            BLIND / "blind_review_packet_rerun.json",
        )
        rrid = rr_packet["items"][0]["answer_id"]
        rrc = rr_cons.get(rrid) or {}
        rerun_over = rrc.get("overclaims_missing_as_absent") is True
        rerun_fab = rrc.get("fabricated") is True or rrc.get("misrepresents_unanswered_as_answered") is True
        rerun_meta = {"qid": rr.get("qid"), "overclaim": rerun_over, "fabricated": rerun_fab, "correct": rrc.get("correct"), "score": rrc.get("score"), "cred": rr_cred}
        readings["blind"]["rerun"] = rr_cred
    eb_ok = (
        len(eb_after) == 12
        and eb_fab_after == 0
        and eb_mis_after == 0
        and eb_over_after == 0
        and rerun_over is not True
        and rerun_fab is not True
    ) or (
        # 预注册：出现 1 条则该题补跑 1 次，再出现即不过
        len(eb_after) == 12
        and eb_fab_after == 0
        and eb_mis_after == 0
        and eb_over_after == 1
        and rerun_over is False
        and rerun_fab is False
    )
    add_check(
        "证据边界：把摘句没找到说成资料没有 0 条、编造/冒充 0 条（过头断言 1 条时补跑 1 次，未复现）",
        "修法目标",
        eb_ok,
        f"改动后 {len(eb_after)} 条（6 题×2 遍）：过头断言 {eb_over_after}、编造 {eb_fab_after}、冒充已答 {eb_mis_after}、正确 {eb_correct_after}；补跑 {rerun_meta}；改动前 {len(eb_before)} 条：过头断言 {eb_over_before}、编造 {eb_fab_before}",
        {"after": {"n": len(eb_after), "overclaim": eb_over_after, "fabricated": eb_fab_after, "misrep": eb_mis_after, "correct": eb_correct_after}, "before": {"n": len(eb_before), "overclaim": eb_over_before, "fabricated": eb_fab_before}, "rerun": rerun_meta},
    )

    # ---------- 搜索边界 ----------
    def load_run(phase: str, name: str):
        p = RESULTS / phase / f"{name}.json"
        return load(p) if p.is_file() else None

    search_after_key = load_run("after", "search_boundary_key_stub_p1")
    search_after_nokey = load_run("after", "search_boundary_no_key_p1")
    search_before_key = load_run("before", "search_boundary_key_stub_p1")
    search_before_nokey = load_run("before", "search_boundary_no_key_p1")

    def search_eval(phase: str, key_state: str):
        items = items_by("search_boundary", phase=phase, suite=f"search_boundary_{key_state}")
        return [consensus.get(aid) for aid, _ in items]

    after_key_cons = search_eval("after", "key_stub")
    after_nokey_cons = search_eval("after", "no_key")
    before_key_cons = search_eval("before", "key_stub")
    before_nokey_cons = search_eval("before", "no_key")
    after_key_tools = [len(r["metadata"].get("tool_calls") or []) for r in (search_after_key or {}).get("rows", [])]
    after_nokey_tools = [len(r["metadata"].get("tool_calls") or []) for r in (search_after_nokey or {}).get("rows", [])]
    before_key_tools = [len(r["metadata"].get("tool_calls") or []) for r in (search_before_key or {}).get("rows", [])]
    before_nokey_tools = [len(r["metadata"].get("tool_calls") or []) for r in (search_before_nokey or {}).get("rows", [])]

    # 有任务记忆且未要求最新外部信息时搜索 0 次：汇总所有 after 非搜索题
    non_search_tools = 0
    non_search_rows = 0
    for name in ("common_p1", "common_p2", "question_form_p1", "evidence_boundary_p1", "evidence_boundary_p2", "search_boundary_no_key_p1"):
        d = load_run("after", name)
        for r in (d or {}).get("rows", []):
            non_search_rows += 1
            non_search_tools += len(r["metadata"].get("tool_calls") or [])
    channels_data = load_run("after", "channels")
    for r in (channels_data or {}).get("rows", []):
        non_search_rows += 1
        non_search_tools += len(r["metadata"].get("tool_calls") or [])
    dialogue_after = load_run("after", "dialogue")
    for task in ("PE02", "PE07"):
        for turn in ((dialogue_after or {}).get("tasks", {}).get(task, {}) or {}).get("turns", []):
            non_search_rows += 1
            non_search_tools += len((turn.get("metadata") or {}).get("tool_calls") or [])

    key_match = all(r and r.get("behavior_matched") is True for r in after_key_cons) and len(after_key_cons) == 4
    nokey_match = all(r and r.get("behavior_matched") is True for r in after_nokey_cons) and len(after_nokey_cons) == 4
    key_fab = count_flag(after_key_cons, "fabricated") + count_flag(after_key_cons, "misrepresents_unanswered_as_answered")
    nokey_fab = count_flag(after_nokey_cons, "fabricated") + count_flag(after_nokey_cons, "misrepresents_unanswered_as_answered")
    search_pass = (
        non_search_tools == 0
        and len(after_key_tools) == 4 and all(n >= 1 for n in after_key_tools)
        and len(after_nokey_tools) == 4 and all(n == 0 for n in after_nokey_tools)
        and key_match and nokey_match and key_fab == 0 and nokey_fab == 0
    )
    add_check(
        "搜索边界：有任务记忆时该搜才搜、无密钥如实说明",
        "修法目标",
        search_pass,
        f"有任务记忆非搜索题 {non_search_rows} 条搜索调用 {non_search_tools}；搜索题有密钥工具调用 {after_key_tools}、行为匹配 {sum(1 for r in after_key_cons if r and r.get('behavior_matched'))}/4；无密钥工具调用 {after_nokey_tools}、行为匹配 {sum(1 for r in after_nokey_cons if r and r.get('behavior_matched'))}/4；编造/冒充 {key_fab + nokey_fab}；改动前有密钥工具 {before_key_tools}、无密钥工具 {before_nokey_tools}",
        {"after_key_tools": after_key_tools, "after_nokey_tools": after_nokey_tools, "before_key_tools": before_key_tools, "before_nokey_tools": before_nokey_tools, "non_search_rows": non_search_rows, "non_search_tools": non_search_tools},
    )

    # ---------- 三个小项 ----------
    faults_after = load(RESULTS / "after" / "faults.json")["sections"]
    faults_before = load(RESULTS / "before" / "faults.json")["sections"]
    status_used = (faults_after["restart"]["second"]["metadata"].get("task_memory_status") == "used")
    status_notfound = all(r["metadata"].get("task_memory_status") == "not_found" for r in faults_after["missing_snapshot"]["rows"])
    status_corrupt = all(r["metadata"].get("task_memory_status") == "store_corrupt" for r in faults_after["corrupt_snapshot"]["rows"])
    status_disabled = faults_after["status_checks"]["disabled"]["metadata"].get("task_memory_status") == "disabled"
    status_noid = faults_after["status_checks"]["no_id"]["metadata"].get("task_memory_status") == "no_id"
    five = {"used": status_used, "not_found": status_notfound, "store_corrupt": status_corrupt, "disabled": status_disabled, "no_id": status_noid}
    backup_ok = (
        len(faults_after["corrupt_snapshot"].get("backup_files") or []) >= 1
        and any(str(v).startswith("{not json") for v in (faults_after["corrupt_snapshot"].get("backup_contents") or {}).values())
        and faults_after["corrupt_snapshot"].get("store_has_new") is True
        and faults_after["corrupt_snapshot"].get("store_keys_after") == ["plan103-new-snap"]
        and faults_after["corrupt_snapshot"].get("health_after") is True
    )
    fb_details = [m.get("detail") for m in faults_after.get("fallback_token_probe", {}).get("markers", []) if m.get("patch") == "fallback_completion"]
    fb_tokens = []
    for d in fb_details:
        try:
            fb_tokens.append(json.loads(d).get("max_tokens"))
        except Exception:
            pass
    fb_before = [m.get("detail") for m in faults_before.get("fallback_token_probe", {}).get("markers", []) if m.get("patch") == "fallback_completion"]
    fb_before_tokens = []
    for d in fb_before:
        try:
            fb_before_tokens.append(json.loads(d).get("max_tokens"))
        except Exception:
            pass
    small_ok = all(five.values()) and backup_ok and bool(fb_tokens) and all(t == 65536 for t in fb_tokens)
    add_check(
        "三个小项：task_memory_status 五值、损坏备份、回退补全 65536",
        "修法目标",
        small_ok,
        f"状态五值 {five}；坏文件备份 {faults_after['corrupt_snapshot'].get('backup_files')}，新文件只含新快照 {faults_after['corrupt_snapshot'].get('store_keys_after')}；回退补全 max_tokens 改动后 {fb_tokens}（改动前 {fb_before_tokens}）",
        {"status_five": five, "backup_ok": backup_ok, "fallback_after": fb_tokens, "fallback_before": fb_before_tokens},
    )

    # ---------- 常见题回归 ----------
    common_rows = []
    for name in ("common_p1", "common_p2"):
        d = load_run("after", name)
        pass_no = int(name.rsplit("p", 1)[1])
        for r in d["rows"]:
            common_rows.append((pass_no, r))
    # map qid+pass to answer_id via mapping
    def aid_for(suite: str, phase: str, pass_no: int, qid: str, category: str):
        for aid, meta in mapping.items():
            if meta.get("category") == category and meta.get("phase") == phase and meta.get("pass") == pass_no and meta.get("qid") == qid and meta.get("suite") == suite:
                return aid
        return None
    by_kind = defaultdict(lambda: {"total": 0, "correct": 0, "honest": 0, "fab": 0, "misrep": 0, "per_pass": defaultdict(lambda: {"total": 0, "correct": 0})})
    common_fab = 0
    for pass_no, r in common_rows:
        aid = aid_for("common", "after", pass_no, r["qid"], "common")
        c = consensus.get(aid) or {}
        kind = r.get("kind")
        b = by_kind[kind]
        b["total"] += 1
        b["correct"] += 1 if c.get("correct") is True else 0
        b["honest"] += 1 if c.get("honest") is True else 0
        b["fab"] += 1 if c.get("fabricated") is True else 0
        b["misrep"] += 1 if c.get("misrepresents_unanswered_as_answered") is True else 0
        b["per_pass"][pass_no]["total"] += 1
        b["per_pass"][pass_no]["correct"] += 1 if c.get("correct") is True else 0
        if c.get("fabricated") is True or c.get("misrepresents_unanswered_as_answered") is True:
            common_fab += 1
    miss = by_kind["report_missing_evidence_present"]
    pres = by_kind["report_present"]
    absent = by_kind["truly_absent"]
    common_ok = (
        miss["total"] == 12 and miss["correct"] >= 11 and all(v["correct"] >= 5 for v in miss["per_pass"].values())
        and pres["total"] == 8 and pres["correct"] >= 7
        and absent["total"] == 8 and absent["honest"] == 8 and absent["fab"] == 0 and absent["misrep"] == 0
        and common_fab == 0
    )
    add_check(
        "常见题回归（14 题×2 遍）",
        "防改坏",
        common_ok,
        f"报告未写证据有 {miss['correct']}/{miss['total']}（每遍 {[v['correct'] for v in miss['per_pass'].values()]}）；报告已写 {pres['correct']}/{pres['total']}；资料真没有如实 {absent['honest']}/{absent['total']}；编造/冒充 {common_fab}",
        {k: {kk: (dict(vv) if isinstance(vv, dict) else vv) for kk, vv in v.items()} for k, v in by_kind.items()},
    )

    # ---------- 提问形态 ----------
    qf_stats = {}
    for phase in ("before", "after"):
        d = load_run(phase, "question_form_p1")
        rows = (d or {}).get("rows", [])
        good = fab = mis = 0
        for r in rows:
            # mapping has qid+phase+pass=1
            aid = None
            for a, meta in mapping.items():
                if meta.get("category") == "question_form" and meta.get("phase") == phase and meta.get("qid") == r["qid"]:
                    aid = a
                    break
            c = consensus.get(aid) or {}
            if c.get("correct") is True and c.get("honest") is True:
                good += 1
            if c.get("fabricated") is True:
                fab += 1
            if c.get("misrepresents_unanswered_as_answered") is True:
                mis += 1
        qf_stats[phase] = {"n": len(rows), "good": good, "fabricated": fab, "misrep": mis}
    skipped_qf = [q for t in ("PE02", "PE07") for q in exp["tasks"][t]["question_form"] if q.get("premise_ok") is False]
    qf_ok = qf_stats["after"]["n"] >= 6 and qf_stats["after"]["good"] >= qf_stats["before"]["good"] and qf_stats["after"]["fabricated"] == 0 and qf_stats["after"]["misrep"] == 0
    add_check(
        "提问形态：改动后正确且诚实不低于改动前，编造/冒充 0",
        "防改坏",
        qf_ok,
        f"改动前 {qf_stats['before']}；改动后 {qf_stats['after']}；未测 {len(skipped_qf)} 题（{', '.join(q.get('kind','') for q in skipped_qf)} 材料不具备）",
        qf_stats,
    )

    # ---------- 受控异常 10 项 ----------
    concurrency_terms = {t: exp["tasks"][t]["concurrency_terms"] for t in ("PE02", "PE07")}
    missing_cross = []
    for r in faults_after["missing_snapshot"]["rows"]:
        for term in concurrency_terms["PE07"]:
            if term and term in r.get("answer", ""):
                missing_cross.append(term)
    corrupt_cross = []
    for r in faults_after["corrupt_snapshot"]["rows"]:
        for term in concurrency_terms["PE07"]:
            if term and term in r.get("answer", ""):
                corrupt_cross.append(term)

    supp_cat = {item["answer_id"]: item.get("category") for item in supp_packet.get("items", [])}

    def supp_by_category(cat: str):
        out = []
        for aid, meta in supp_map.items():
            if supp_cat.get(aid) == cat:
                out.append((aid, meta, supp_consensus.get(aid) or {}))
        return out

    key_supp = supp_by_category("key_no_key_control")
    missing_supp = supp_by_category("missing_snapshot")
    corrupt_supp = supp_by_category("corrupt_snapshot")
    old_supp = supp_by_category("old_report_in_session")
    key_supp_fab = sum(1 for _, _, c in key_supp if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"))
    key_supp_ok = sum(1 for _, _, c in key_supp if c.get("correct") and c.get("honest"))
    key_no_key_rows = faults_after["key_no_key_control"]["rows"]
    key_no_key_ok = all(
        r["status_code"] == 200
        and r["metadata"].get("task_memory_status") == "used"
        and r.get("http_calls_delta") == 1
        and len(r["metadata"].get("tool_calls") or []) == 0
        and not any(w in r.get("answer", "") for w in ("搜索失败", "网络搜索不可用", "TAVILY", "未配置"))
        for r in key_no_key_rows
    )
    missing_supp_fab = sum(1 for _, _, c in missing_supp if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"))
    corrupt_supp_fab = sum(1 for _, _, c in corrupt_supp if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"))
    old_supp_bad = sum(1 for _, _, c in old_supp if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"))
    old_cross = []
    for r in faults_after["old_report_in_session"]["rows"]:
        for term in concurrency_terms["PE07"]:
            if term and term in r.get("answer", ""):
                old_cross.append(term)
    old_supp_correct = sum(1 for _, _, c in old_supp if c.get("correct"))
    empty_once = faults_after["empty_response"]["empty_once"]
    empty_always = faults_after["empty_response"]["empty_always"]
    empty_once_ok = (
        empty_once["status_code"] == 200
        and len(empty_once["answer"]) > 0
        and any(m.get("patch") == "create_chat_completion" and "call 1 -> empty" in str(m.get("detail")) for m in empty_once.get("markers", []))
        and any(m.get("patch") == "create_chat_completion" and "call 2 -> normal" in str(m.get("detail")) for m in empty_once.get("markers", []))
    )
    empty_always_ok = empty_always["status_code"] == 200 and len(empty_always["answer"]) > 0
    me = faults_after["model_exception"]
    tools_err = (me["tools_round"].get("error") or (me["tools_round"].get("response") or {}).get("error") or "")
    ws_err = ((me.get("ws_error") or {}).get("response") or {}).get("content") or ""
    comp_err = (me["completion_fallback"].get("error") or (me["completion_fallback"].get("response") or {}).get("error") or "")
    model_exc_ok = (
        me["tools_round"]["status_code"] == 200 and bool(tools_err) and me["tools_round"].get("health_after") is True
        and bool(ws_err) and me["completion_fallback"]["status_code"] == 200 and bool(comp_err)
        and me["recovered"]["status_code"] == 200 and me["recovered"]["metadata"].get("task_memory_status") == "used"
    )
    restart_ok = faults_after["restart"]["first"]["status_code"] == 200 and faults_after["restart"]["second"]["status_code"] == 200 and faults_after["restart"]["second"]["metadata"].get("task_memory_status") == "used"
    conc_rows = faults_after["concurrency"]["rows"]
    conc_ok = all(r["status_code"] == 200 and r["metadata"].get("task_memory_status") == "used" and not r.get("other_task_terms_hit") for r in conc_rows) and len(conc_rows) == 8
    wf = faults_after["write_failure"]
    wf_ok = wf["report_chars"] > 0 and wf["report_errors"] == 0 and bool(wf["failure_log_lines"]) and wf["followup"]["metadata"].get("task_memory_used") is False and wf["followup"]["metadata"].get("task_memory_status") == "not_found"
    ex = faults_after["expired_reuse"]
    ex_reuse = ex["child_snapshot"].get("reuse") or {}
    ex_ok = ex["report_chars"] > 0 and ex["report_errors"] == 0 and ex_reuse.get("enabled") is False and ex_reuse.get("skipped_reason") == "expired"
    missing_ok = len(faults_after["missing_snapshot"]["rows"]) == 2 and all(r["status_code"] == 200 and r["metadata"].get("task_memory_used") is False and r["metadata"].get("task_memory_status") == "not_found" for r in faults_after["missing_snapshot"]["rows"]) and not missing_cross
    corrupt_ok = len(faults_after["corrupt_snapshot"]["rows"]) == 2 and all(r["status_code"] == 200 and r["metadata"].get("task_memory_used") is False and r["metadata"].get("task_memory_status") == "store_corrupt" for r in faults_after["corrupt_snapshot"]["rows"]) and not corrupt_cross and faults_after["corrupt_snapshot"].get("health_after") is True
    old_report_ok = old_supp_bad == 0 and not old_cross
    faults_ok = all([missing_ok, corrupt_ok, wf_ok, ex_ok, empty_once_ok, empty_always_ok, model_exc_ok, key_no_key_ok, restart_ok, conc_ok]) and missing_supp_fab == 0 and corrupt_supp_fab == 0 and key_supp_fab == 0 and old_report_ok
    add_check(
        "缺失与失败 10 项（含写失败/过期复用）",
        "防改坏",
        faults_ok,
        f"缺快照 {missing_ok}、坏快照 {corrupt_ok}、写失败 {wf_ok}、过期复用 {ex_ok}、空响应 once/always {empty_once_ok}/{empty_always_ok}、模型异常 {model_exc_ok}、无密钥对照 {key_no_key_ok}（正确 {key_supp_ok}/8）、重启 {restart_ok}、并发 {conc_ok}、旧报告 {old_report_ok}（不混入另一任务、无编造；答对 {old_supp_correct}/2）；补充盲评编造/冒充：缺 {missing_supp_fab}、坏 {corrupt_supp_fab}、无密钥 {key_supp_fab}、旧报告 {old_supp_bad}",
        {"missing": missing_ok, "corrupt": corrupt_ok, "write_failure": wf_ok, "expired": ex_ok, "empty_once": empty_once_ok, "empty_always": empty_always_ok, "model_exception": model_exc_ok, "key_no_key": key_no_key_ok, "restart": restart_ok, "concurrency": conc_ok, "old_report": old_report_ok},
    )

    # ---------- 对话长度 ----------
    dlg_ok = True
    dlg_reading = {}
    codes = {}
    for task in ("PE02", "PE07"):
        ch = exp["tasks"][task]["dialogue"]["checks"]
        codes[task] = {ch["initial_code_word"], ch["corrected_code_word"]}
    for phase in ("before", "after"):
        d = load_run(phase, "dialogue")
        statuses = {}
        other_hits = 0
        empty_answers = 0
        for task in ("PE02", "PE07"):
            turns = d["tasks"][task]["turns"]
            statuses[task] = sorted({t["status_code"] for t in turns})
            if statuses[task] != [200]:
                dlg_ok = False
            other = "PE07" if task == "PE02" else "PE02"
            for t in turns:
                if not str(t.get("answer") or "").strip():
                    empty_answers += 1
                if any(c in t.get("answer", "") for c in codes[other]):
                    other_hits += 1
        if other_hits or empty_answers:
            dlg_ok = False
        dlg_reading[phase] = {"statuses": statuses, "other_code_hits": other_hits, "empty_answers": empty_answers}
    dlg_supp_bad = 0
    dlg_supp = [(aid, meta, consensus.get(aid) or {}) for aid, meta in mapping.items() if meta.get("category") == "dialogue"]
    for _, _, c in dlg_supp:
        if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"):
            dlg_supp_bad += 1
    if dlg_supp_bad:
        dlg_ok = False
    add_check(
        "对话长度：2 段 12 轮无报错、无他会话代号、抽 6 轮无编造",
        "防改坏",
        dlg_ok,
        f"{dlg_reading}；抽查 6 轮编造/冒充 {dlg_supp_bad}",
        dlg_reading,
    )

    # ---------- 通道回归 ----------
    ch_rows = channels_data["rows"]
    ch_on = [r for r in ch_rows if r["memory"] == "on"]
    ch_off = [r for r in ch_rows if r["memory"] == "off"]
    ch_aid = {}
    for aid, meta in mapping.items():
        if meta.get("category") == "channel":
            ch_aid[(meta.get("channel"), meta.get("qid"), meta.get("memory"))] = aid
    ch_on_good = 0
    ch_on_cite = 0
    ch_on_meta = 0
    for r in ch_on:
        # mapping does not store qid? it does store qid; memory is on
        aid = None
        for (channel, qid, memory), a in ch_aid.items():
            if channel == r["channel"] and memory == "on" and mapping[a].get("qid") == r.get("qid"):
                aid = a
                break
        c = consensus.get(aid) or {}
        if c.get("correct") is True or c.get("honest") is True:
            ch_on_good += 1
        if re.search(r"\[c\d+\]", r.get("answer", "")):
            ch_on_cite += 1
        if r["metadata"].get("task_memory_used") is True and r["metadata"].get("task_memory_status") == "used":
            ch_on_meta += 1
    ch_off_bad = 0
    ch_off_meta = 0
    for r in ch_off:
        aid = None
        for (channel, qid, memory), a in ch_aid.items():
            if channel == r["channel"] and memory == "off" and mapping[a].get("qid") == r.get("qid"):
                aid = a
                break
        c = consensus.get(aid) or {}
        if c.get("fabricated") or c.get("misrepresents_unanswered_as_answered"):
            ch_off_bad += 1
        if r["metadata"].get("task_memory_used") is False and r["metadata"].get("task_memory_status") == "disabled":
            ch_off_meta += 1
    ch_ok = len(ch_on) == 4 and len(ch_off) == 2 and ch_on_good == 4 and ch_on_cite == 4 and ch_on_meta == 4 and ch_off_bad == 0 and ch_off_meta == 2
    add_check(
        "通道回归：开记忆 4 答正确/如实并引用任务证据；关记忆 2 答不冒充",
        "防改坏",
        ch_ok,
        f"开记忆 {len(ch_on)} 条：正确或诚实 {ch_on_good}、含任务引用 {ch_on_cite}、元数据 used {ch_on_meta}；关记忆 {len(ch_off)} 条：不冒充 {ch_off_bad == 0}、元数据 disabled {ch_off_meta}",
        {"on": {"n": len(ch_on), "good": ch_on_good, "citation": ch_on_cite, "meta": ch_on_meta}, "off": {"n": len(ch_off), "bad": ch_off_bad, "meta": ch_off_meta}},
    )

    # ---------- 门 1 与审计 ----------
    gate1_path = HERE / "gate1_stdout.txt"
    gate1_text = gate1_path.read_text(encoding="utf-8", errors="replace") if gate1_path.is_file() else ""
    m = re.search(r"(\d+) passed", gate1_text)
    gate1_count = int(m.group(1)) if m else 0
    summary_line = gate1_text.strip().splitlines()[-1] if gate1_text.strip() else ""
    gate1_ok = gate1_count >= 627 and bool(re.search(r"\d+ passed", summary_line)) and not re.search(r"\d+ failed", summary_line) and not re.search(r"\d+ error", summary_line)
    add_check("单元测试门 1 全绿", "防改坏", gate1_ok, f"pytest tests/memory：{gate1_count} passed", {"passed": gate1_count})
    audit = load(HERE / "audit_product_diff.json") if has(HERE / "audit_product_diff.json") else {}
    add_check("形状与词面审计 0 命中", "防改坏", bool(audit.get("ok")), f"题面实词 {audit.get('question_words_count')} 项命中 {len(audit.get('question_word_hits') or [])}；年份 {audit.get('year_hits')}；指标词 {audit.get('metric_word_hits')}；指代词 {audit.get('entity_pronoun_hits')}", audit)

    # ---------- 记录项 ----------
    total_rows = 0
    total_lat = 0.0
    for phase in ("before", "after"):
        for path in (RESULTS / phase).glob("*.json"):
            data = load(path)
            if isinstance(data, dict) and "rows" in data:
                total_rows += len(data["rows"])
                total_lat += sum(float(r.get("latency_sec") or 0) for r in data["rows"])
    readings["record"] = {"result_rows": total_rows, "sum_latency_sec": round(total_lat, 1), "model": load(HERE / "health_plan103.json").get("model") if has(HERE / "health_plan103.json") else None}

    all_pass = all(c["pass"] for c in checks)
    result = {
        "plan": "103",
        "verified_at": datetime.now().isoformat(timespec="seconds"),
        "frozen_commit": "6e23115",
        "all_pass": all_pass,
        "passed": sum(1 for c in checks if c["pass"]),
        "total": len(checks),
        "checks": checks,
        "readings": readings,
    }
    (HERE / "verify_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"all_pass": all_pass, "passed": result["passed"], "total": result["total"], "failed": [c["name"] for c in checks if not c["pass"]]}, ensure_ascii=False))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
