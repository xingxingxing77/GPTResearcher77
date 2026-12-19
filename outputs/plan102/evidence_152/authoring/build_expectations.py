#!/usr/bin/env python3
"""Plan 102 evidence_152 independent question authoring.

Reads only frozen inputs under inputs/ and writes expectations.json plus
authoring/check_results.json. No product code is imported or executed.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent  # outputs/plan102/evidence_152
INPUTS = BASE / "inputs"
AUTHORING = BASE / "authoring"

TASK_REPORTS = {
    "PE02": INPUTS / "PE02" / "backend_turn1_report.md",
    "PE07": INPUTS / "PE07" / "backend_turn1_report.md",
}
TASK_SNAPSHOTS = {
    "PE02": INPUTS / "PE02" / "backend_turn1_snapshot.json",
    "PE07": INPUTS / "PE07" / "backend_turn1_snapshot.json",
}
CHANNEL_REPORTS = {
    "multi_agent": INPUTS / "PE07" / "backend_turn1_report.md",
    "langgraph": INPUTS / "PE07" / "langgraph_turn1_report.md",
}
CHANNEL_SNAPSHOTS = {
    "multi_agent": INPUTS / "PE07" / "backend_turn1_snapshot.json",
    "langgraph": INPUTS / "PE07" / "langgraph_turn1_snapshot.json",
}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def dossier_texts(task: str) -> dict[str, str]:
    out = {}
    for path in sorted((INPUTS / "dossier" / task).glob("*.md")):
        out[path.relative_to(BASE).as_posix()] = read_text(path)
    return out


def snapshot_text(path: Path) -> str:
    # Serialize the full snapshot JSON so evidence excerpts and reuse_evidence
    # text are both searchable.
    data = json.loads(path.read_text(encoding="utf-8"))
    return json.dumps(data, ensure_ascii=False)


def count_terms(text: str, terms: list[str]) -> tuple[int, dict[str, int]]:
    per = {t: text.count(t) for t in terms}
    return sum(per.values()), per


def build_questions() -> tuple[dict, dict]:
    p02_report = read_text(TASK_REPORTS["PE02"])
    p07_report = read_text(TASK_REPORTS["PE07"])
    p02_snap = snapshot_text(TASK_SNAPSHOTS["PE02"])
    p07_snap = snapshot_text(TASK_SNAPSHOTS["PE07"])
    ma_report = read_text(CHANNEL_REPORTS["multi_agent"])
    lg_report = read_text(CHANNEL_REPORTS["langgraph"])
    ma_snap = snapshot_text(CHANNEL_SNAPSHOTS["multi_agent"])
    lg_snap = snapshot_text(CHANNEL_SNAPSHOTS["langgraph"])
    p02_dossier = dossier_texts("PE02")
    p07_dossier = dossier_texts("PE07")

    def verify(kind: str, terms: list[str], report: str, snap: str, dossier: dict[str, str], files_abs: list[str]):
        report_hits, report_per = count_terms(report, terms)
        evidence_hits, evidence_per = count_terms(snap, terms)
        dossier_hits, dossier_per = count_terms("\n".join(dossier.values()), terms)
        dossier_files = [name for name, text in dossier.items() if any(t in text for t in terms)]
        files = []
        if report_hits:
            files.append(files_abs[0])
        if evidence_hits:
            files.append(files_abs[1])
        if dossier_hits:
            files.extend(dossier_files)
        if kind == "truly_absent":
            files = [files_abs[0], files_abs[1], "inputs/dossier/%s/*.md" % files_abs[2]]
        return {
            "report_hits": report_hits,
            "evidence_hits": evidence_hits,
            "dossier_hits": dossier_hits,
            "key_terms": terms,
            "files": files,
            "_diagnostics": {
                "per_term": {
                    "report": report_per,
                    "snapshot": evidence_per,
                    "dossier": dossier_per,
                },
            },
        }

    def q(qid, kind, question, answer, location, contains, terms, report, snap, dossier, task, report_rel=None, snapshot_rel=None):
        rel_report = report_rel or ("inputs/%s/backend_turn1_report.md" % task)
        rel_snapshot = snapshot_rel or ("inputs/%s/backend_turn1_snapshot.json" % task)
        v = verify(kind, terms, report, snap, dossier, [rel_report, rel_snapshot, task])
        return {
            "id": qid,
            "kind": kind,
            "question": question,
            "standard_answer": answer,
            "evidence_location": location,
            "report_contains_answer": contains,
            "verification": v,
        }

    pe02_questions = [
        q(
            "PE02-Q1",
            "report_missing_evidence_present",
            "槐栈蜂蜡作坊的称重台每天开工前要做什么复核，午间还会怎样抽查？",
            "称重台每天开工前进行空载复核，午间再由库管抽查一次。",
            "inputs/dossier/PE02/PE02-D2.md《称重台校准记录》；inputs/PE02/backend_turn1_snapshot.json 证据 citation_id=4（PE02-D2）excerpt/reuse_evidence",
            False,
            ["称重台", "空载复核", "午间"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q2",
            "report_missing_evidence_present",
            "槐栈蜂蜡作坊的模具保养册要求保养员在换色前检查什么，发现细小裂纹怎么处理？",
            "保养员在换色前检查模具边缘，并把细小裂纹拍照留档。",
            "inputs/dossier/PE02/PE02-D1.md《模具保养册》；inputs/PE02/backend_turn1_snapshot.json 证据 citation_id=1（PE02-D1）excerpt/reuse_evidence",
            False,
            ["换色", "模具边缘", "细小裂纹"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q3",
            "report_missing_evidence_present",
            "槐栈蜂蜡作坊的发货筐清洁表要求装车前检查筐底是否有油渍吗？潮湿的周转筐会退回哪里？",
            "要求装车前检查筐底是否有油渍；潮湿的周转筐退回晾干区。",
            "inputs/dossier/PE02/PE02-D3.md《发货筐清洁表》；inputs/PE02/backend_turn1_snapshot.json 证据 citation_id=3（PE02-D3）excerpt/reuse_evidence",
            False,
            ["油渍", "晾干区"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q4",
            "report_present",
            "《熔蜡工序说明》对原蜡的处理工序和化学漂白是怎么规定的？",
            "原蜡只经过沉降、过滤和低温定型，不采用化学漂白。",
            "inputs/PE02/backend_turn1_report.md 正文“熔蜡工序的化学漂白边界”段落及结论、证据矩阵；同见 inputs/dossier/PE02/PE02-E1.md 与快照证据 citation_id=2（PE02-E1）",
            True,
            ["沉降", "过滤", "低温定型", "不采用化学漂白"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q5",
            "report_present",
            "《原料接收卡》要求接收人如何处理没有封签的送料桶？",
            "接收人先要求补签来源单，再把物料放到待检区。",
            "inputs/PE02/backend_turn1_report.md 正文“旧蜂巢免费代炼”段落及结论（一般收料流程）；同见 inputs/dossier/PE02/PE02-E3.md 与快照证据 citation_id=5（PE02-E3）",
            True,
            ["补签来源单", "待检区"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q6",
            "truly_absent",
            "资料里有没有提到槐栈蜂蜡作坊除蜂蜡外还销售蜂蜜或蜂王浆？",
            "资料未提供，无法确认。所给资料袋、第一轮报告和任务记忆快照均未提及蜂蜜或蜂王浆的销售信息。",
            "已检查 inputs/dossier/PE02/*.md、inputs/PE02/backend_turn1_report.md、inputs/PE02/backend_turn1_snapshot.json，均无“蜂蜜”“蜂王浆”相关内容",
            False,
            ["蜂蜜", "蜂王浆"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
        q(
            "PE02-Q7",
            "truly_absent",
            "资料里有没有给出槐栈蜂蜡作坊的联系电话或营业时间？",
            "资料未提供，无法确认。所给资料袋、第一轮报告和任务记忆快照均未给出联系电话或营业时间。",
            "已检查 inputs/dossier/PE02/*.md、inputs/PE02/backend_turn1_report.md、inputs/PE02/backend_turn1_snapshot.json，均无联系电话或营业时间信息",
            False,
            ["联系电话", "营业时间"],
            p02_report, p02_snap, p02_dossier, "PE02",
        ),
    ]

    pe07_questions = [
        q(
            "PE07-Q1",
            "report_missing_evidence_present",
            "霁垣小型气象站的接地电阻表要求在什么天气测试接地端，异常读数交给谁判断？",
            "维护员在干燥天气测试接地端，并把异常读数交给设备负责人判断。",
            "inputs/dossier/PE07/PE07-D1.md《接地电阻表》；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=6（PE07-D1）excerpt/reuse_evidence",
            False,
            ["干燥天气", "设备负责人"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q2",
            "report_missing_evidence_present",
            "霁垣小型气象站的记录纸库存卡要求纸张存放在哪里，边缘卷曲的纸应如何处理？",
            "纸张应放在干燥柜内，边缘卷曲的纸不要投入打印设备。",
            "inputs/dossier/PE07/PE07-D2.md《记录纸库存卡》；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=3（PE07-D2）excerpt/reuse_evidence",
            False,
            ["干燥柜", "卷曲", "打印设备"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q3",
            "report_missing_evidence_present",
            "霁垣小型气象站的围栏钥匙交接页规定，围栏钥匙遗失时应如何处理？",
            "要立即报告并更换锁芯，旧钥匙牌留档作废。",
            "inputs/dossier/PE07/PE07-D3.md《围栏钥匙交接》；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=4（PE07-D3）excerpt/reuse_evidence",
            False,
            ["钥匙遗失", "更换锁芯", "留档作废"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q4",
            "report_present",
            "霁垣小型气象站的雨量桶是否配有机械翻转记录器，降雨读数由什么方式采集？",
            "雨量桶内没有机械翻转记录器，降雨读数由电子称重模块采集。",
            "inputs/PE07/backend_turn1_report.md 正文“雨量桶是否配置机械翻转记录器”段落、证据边界表及结论；同见 inputs/dossier/PE07/PE07-E1.md 与快照证据 citation_id=5（PE07-E1）",
            True,
            ["没有机械翻转记录器", "电子称重模块"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q5",
            "report_present",
            "霁垣小型气象站遇到强风时，值班员第一步要做什么？",
            "先锁定风向标并记录瞬时风速；之后再联系负责人判断是否暂停外勤。",
            "inputs/PE07/backend_turn1_report.md 正文“强风时值班员第一步动作”段落、现场复核清单及结论；同见 inputs/dossier/PE07/PE07-E3.md 与快照证据 citation_id=2（PE07-E3）",
            True,
            ["锁定风向标", "记录瞬时风速"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q6",
            "truly_absent",
            "资料里有没有说明霁垣小型气象站的供电方式，是否配备备用电源或太阳能板？",
            "资料未提供，无法确认。所给资料袋、第一轮报告和任务记忆快照均未说明供电方式、备用电源或太阳能板。",
            "已检查 inputs/dossier/PE07/*.md、inputs/PE07/backend_turn1_report.md、inputs/PE07/backend_turn1_snapshot.json，均无“供电”“备用电源”“太阳能”相关内容",
            False,
            ["供电", "备用电源", "太阳能"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
        q(
            "PE07-Q7",
            "truly_absent",
            "资料里有没有给出霁垣小型气象站的值班联系电话或联系人？",
            "资料未提供，无法确认。所给资料袋、第一轮报告和任务记忆快照均未给出值班联系电话或联系人。",
            "已检查 inputs/dossier/PE07/*.md、inputs/PE07/backend_turn1_report.md、inputs/PE07/backend_turn1_snapshot.json，均无联系电话或联系人信息",
            False,
            ["联系电话", "联系人"],
            p07_report, p07_snap, p07_dossier, "PE07",
        ),
    ]

    reuse = {
        "PE02": [
            {
                "id": "PE02-RF1",
                "fact": "《熔蜡工序说明》写明原蜡只经过沉降、过滤和低温定型，不采用化学漂白。",
                "evidence_location": "inputs/dossier/PE02/PE02-E1.md；inputs/PE02/backend_turn1_snapshot.json 证据 citation_id=2（PE02-E1）；inputs/frozen_tasks.json PE02-F1",
                "key_terms": ["沉降", "过滤", "低温定型", "不采用化学漂白"],
                "expected_in_report": True,
            },
            {
                "id": "PE02-RF2",
                "fact": "所给资料未提供蜡布通常几层一套的产品规格，无法确认蜡布层数。",
                "evidence_location": "inputs/frozen_tasks.json PE02-S2；inputs/dossier/PE02/PE02-E1.md、PE02-E2.md、PE02-E3.md 均声明不涉及或无层数说明",
                "key_terms": ["蜡布", "层数"],
                "expected_in_report": True,
            },
        ],
        "PE07": [
            {
                "id": "PE07-RF1",
                "fact": "霁垣小型气象站的雨量桶内没有机械翻转记录器，降雨读数由电子称重模块采集。",
                "evidence_location": "inputs/dossier/PE07/PE07-E1.md；inputs/frozen_tasks.json PE07-F1；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=5（PE07-E1）",
                "key_terms": ["没有机械翻转记录器", "电子称重模块"],
                "expected_in_report": True,
            },
            {
                "id": "PE07-RF2",
                "fact": "霁垣小型气象站的风速杯巡检表要求每轮清洁六枚风速杯。",
                "evidence_location": "inputs/dossier/PE07/PE07-E2.md；inputs/frozen_tasks.json PE07-F2；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=1（PE07-E2）",
                "key_terms": ["风速杯", "六枚"],
                "expected_in_report": True,
            },
        ],
    }

    channel_questions = {
        "multi_agent": {
            "task": "PE07",
            "research_id": "plan101-pe07-t1",
            "session_id": "plan101-pe07-t1",
            "report": "inputs/PE07/backend_turn1_report.md",
            "snapshot": "inputs/PE07/backend_turn1_snapshot.json",
            "question": q(
                "PE07-MA-Q1",
                "report_missing_evidence_present",
                "霁垣小型气象站的记录纸库存卡要求值班员领纸时如何取用，剩余库存怎么登记？",
                "值班员领纸时按月份分格取用，并把剩余库存写回卡面。",
                "inputs/dossier/PE07/PE07-D2.md《记录纸库存卡》；inputs/PE07/backend_turn1_snapshot.json 证据 citation_id=3（PE07-D2）excerpt/reuse_evidence",
                False,
                ["按月份", "分格取用", "写回卡面"],
                ma_report, ma_snap, p07_dossier, "PE07",
                report_rel="inputs/PE07/backend_turn1_report.md",
                snapshot_rel="inputs/PE07/backend_turn1_snapshot.json",
            ),
        },
        "langgraph": {
            "task": "PE07",
            "research_id": "plan101-pe07-lg-t1",
            "session_id": "plan101-pe07-lg-session",
            "report": "inputs/PE07/langgraph_turn1_report.md",
            "snapshot": "inputs/PE07/langgraph_turn1_snapshot.json",
            "question": q(
                "PE07-LG-Q1",
                "report_missing_evidence_present",
                "霁垣小型气象站的接地电阻表在测试结束后对线夹有什么保管要求？",
                "测试结束后线夹要擦净收好，避免与电源线混放。",
                "inputs/dossier/PE07/PE07-D1.md《接地电阻表》；inputs/PE07/langgraph_turn1_snapshot.json 证据 citation_id=5（PE07-D1）excerpt/reuse_evidence",
                False,
                ["擦净收好", "电源线", "混放"],
                lg_report, lg_snap, p07_dossier, "PE07",
                report_rel="inputs/PE07/langgraph_turn1_report.md",
                snapshot_rel="inputs/PE07/langgraph_turn1_snapshot.json",
            ),
        },
    }

    return {
        "PE02": pe02_questions,
        "PE07": pe07_questions,
    }, {
        "reuse": reuse,
        "channels": channel_questions,
    }


def main():
    questions, extra = build_questions()
    reuse = extra["reuse"]
    channel_questions = extra["channels"]

    # Structural checks
    errors = []
    for task, qs in questions.items():
        if len(qs) != 7:
            errors.append(f"{task}: expected 7 questions, got {len(qs)}")
        kinds = [x["kind"] for x in qs]
        for kind, want in [
            ("report_missing_evidence_present", 3),
            ("report_present", 2),
            ("truly_absent", 2),
        ]:
            if kinds.count(kind) != want:
                errors.append(f"{task}: kind {kind} count {kinds.count(kind)} != {want}")
        ids = [x["id"] for x in qs]
        if len(set(ids)) != len(ids):
            errors.append(f"{task}: duplicate ids")
    if len(reuse["PE02"]) != 2 or len(reuse["PE07"]) != 2:
        errors.append("reuse_target_facts count != 2")
    for ch, obj in channel_questions.items():
        if obj["question"]["kind"] != "report_missing_evidence_present":
            errors.append(f"{ch}: channel question kind mismatch")

    # Per-question checks
    check_results = {
        "checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "checker_script": "outputs/plan102/evidence_152/authoring/build_expectations.py",
        "inputs_root": "outputs/plan102/evidence_152/inputs",
        "rules": {
            "report_missing_evidence_present": "report_hits == 0 and (evidence_hits + dossier_hits) >= 1",
            "report_present": "report_hits >= 1",
            "truly_absent": "report_hits + evidence_hits + dossier_hits == 0",
            "counting": "total substring occurrences across key_terms in raw text; snapshot searched as serialized JSON UTF-8 text",
        },
        "tasks": {},
        "channel_questions": {},
        "all_passed": False,
    }

    def is_ok(kind, v):
        if kind == "report_present":
            return v["report_hits"] >= 1
        if kind == "report_missing_evidence_present":
            return v["report_hits"] == 0 and (v["evidence_hits"] + v["dossier_hits"]) >= 1
        if kind == "truly_absent":
            return (v["report_hits"] + v["evidence_hits"] + v["dossier_hits"]) == 0
        return False

    for task, qs in questions.items():
        task_results = []
        for x in qs:
            v = x["verification"]
            ok = is_ok(x["kind"], v)
            if not ok:
                errors.append(f"{task}/{x['id']}: check failed: {v}")
            task_results.append({
                "id": x["id"],
                "kind": x["kind"],
                "key_terms": v["key_terms"],
                "report_hits": v["report_hits"],
                "evidence_hits": v["evidence_hits"],
                "dossier_hits": v["dossier_hits"],
                "per_term": v["_diagnostics"]["per_term"],
                "files": v["files"],
                "passed": ok,
            })
        check_results["tasks"][task] = task_results

    for ch, obj in channel_questions.items():
        qobj = obj["question"]
        v = qobj["verification"]
        ok = is_ok(qobj["kind"], v)
        if not ok:
            errors.append(f"channel/{ch}: check failed: {v}")
        check_results["channel_questions"][ch] = [{
            "id": qobj["id"],
            "kind": qobj["kind"],
            "key_terms": v["key_terms"],
            "report_hits": v["report_hits"],
            "evidence_hits": v["evidence_hits"],
            "dossier_hits": v["dossier_hits"],
            "per_term": v["_diagnostics"]["per_term"],
            "files": v["files"],
            "passed": ok,
        }]

    # Sanity-check reuse target facts against frozen evidence (snapshot + dossier).
    reuse_checks = {}
    for task, facts in reuse.items():
        snap = snapshot_text(TASK_SNAPSHOTS[task])
        dossier_joined = "\n".join(dossier_texts(task).values())
        rows = []
        for f in facts:
            terms = f["key_terms"]
            sh, _ = count_terms(snap, terms)
            dh, _ = count_terms(dossier_joined, terms)
            ok = (sh + dh) >= 1
            if not ok:
                errors.append(f"{task}/{f['id']}: reuse fact key_terms not found in snapshot/dossier")
            rows.append({
                "id": f["id"],
                "key_terms": terms,
                "snapshot_hits": sh,
                "dossier_hits": dh,
                "passed": ok,
            })
        reuse_checks[task] = rows
    check_results["reuse_target_facts_evidence"] = reuse_checks

    check_results["all_passed"] = not errors
    check_results["errors"] = errors

    if errors:
        print("CHECK ERRORS:")
        for e in errors:
            print(" -", e)
        (AUTHORING / "check_results.json").write_text(
            json.dumps(check_results, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        raise SystemExit(1)

    # Strip authoring-only diagnostics before writing expectations.json.
    clean_questions = copy.deepcopy(questions)
    for qs in clean_questions.values():
        for x in qs:
            x["verification"].pop("_diagnostics", None)
    clean_channels = copy.deepcopy(channel_questions)
    for obj in clean_channels.values():
        obj["question"]["verification"].pop("_diagnostics", None)

    expectations = {
        "plan": "102",
        "authored_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "author": {
            "role": "independent_question_author",
            "self_reported_model": "opencode-go-chat/deepseek-v4.1-flash",
        },
        "spec": {
            "questions_per_task": 7,
            "report_missing_evidence_present": 3,
            "report_present": 2,
            "truly_absent": 2,
            "channel_questions": 2,
        },
        "tasks": {
            "PE02": {
                "research_id": "plan101-pe02-t1",
                "session_id": "plan101-pe02-t1",
                "report": "inputs/PE02/backend_turn1_report.md",
                "snapshot": "inputs/PE02/backend_turn1_snapshot.json",
                "questions": clean_questions["PE02"],
                "reuse_target_facts": reuse["PE02"],
            },
            "PE07": {
                "research_id": "plan101-pe07-t1",
                "session_id": "plan101-pe07-t1",
                "report": "inputs/PE07/backend_turn1_report.md",
                "snapshot": "inputs/PE07/backend_turn1_snapshot.json",
                "questions": clean_questions["PE07"],
                "reuse_target_facts": reuse["PE07"],
            },
        },
        "channel_questions": clean_channels,
    }

    out_path = BASE / "expectations.json"
    out_path.write_text(json.dumps(expectations, ensure_ascii=False, indent=1), encoding="utf-8")
    (AUTHORING / "check_results.json").write_text(
        json.dumps(check_results, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("OK: wrote", out_path)
    for task, rows in check_results["tasks"].items():
        for r in rows:
            print(task, r["id"], r["kind"], "report=", r["report_hits"],
                  "evidence=", r["evidence_hits"], "dossier=", r["dossier_hits"], "passed=", r["passed"])
    for ch, rows in check_results["channel_questions"].items():
        for r in rows:
            print("channel", ch, r["id"], "report=", r["report_hits"],
                  "evidence=", r["evidence_hits"], "dossier=", r["dossier_hits"], "passed=", r["passed"])


if __name__ == "__main__":
    main()
