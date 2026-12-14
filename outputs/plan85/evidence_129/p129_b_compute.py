"""plan85 附1 探针：算读数。

读 work/<unit>/facts.json 与 statuses.json，和存档考卷标注对照，输出 metrics.json 与 summary.txt。
写法统一函数拷贝自产品 writer.py（提交 9f8d52b 时的 _normalize_quote_text / _coverage_residual_segments），
只读，不导入产品模块。
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
WORK = HERE / "work"

DECL_HEADINGS = ("## 未覆盖/未完成方面", "## 需要确认的信息")

_PUNCT_MAP = str.maketrans(
    {
        "，": ",", "。": ".", "？": "?", "！": "!", "：": ":", "；": ";",
        "“": '"', "”": '"', "‘": "'", "’": "'",
        "、": ",", "《": "<", "》": ">", "【": "[", "】": "]", "—": "-",
    }
)
_MARKDOWN_RE = re.compile(r"[#*`|]|\[\d+(?:\s*[-,]\s*\d+)*\]")
_CONNECTORS = ("以及", "并且", "同时", "还有", "或者", "分别", "各自", "和", "与", "及")
_QUESTION_TOKENS = (
    "是什么", "是多少", "如何", "怎样的", "有哪些", "是否", "有没有",
    "多少", "哪", "什么", "谁", "何时", "由谁", "怎样", "怎么", "吗", "呢",
)
_DECORATIVE_PUNCT_RE = re.compile(
    r"""(?:\.{2,})|["'`＂＇“”‘’「」『』()\[\]{}<>（）［］｛｝【】〔〕《》〈〉—–―‒−－﹣·・•‧∙⋅…⋯-]"""
)
_SEGMENT_SPLIT_RE = re.compile(r"[,，、:：;；.。?？!！\s]+")


def norm(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.translate(_PUNCT_MAP)
    normalized = _MARKDOWN_RE.sub("", normalized)
    return re.sub(r"\s+", "", normalized)


def content_grams(text: str, entities: list[str]) -> set[str]:
    """取文本里的内容片段，再切成 3 字片段（2 字片段保留整体），用于字面覆盖检查。"""
    s = unicodedata.normalize("NFKC", text or "")
    s = s.translate(_PUNCT_MAP)
    s = _MARKDOWN_RE.sub("", s)
    for entity in sorted(entities, key=len, reverse=True):
        s = s.replace(entity, "\n")
    for connector in sorted(_CONNECTORS, key=len, reverse=True):
        s = s.replace(connector, "\n")
    for token in sorted(_QUESTION_TOKENS, key=len, reverse=True):
        s = s.replace(token, "")
    grams: set[str] = set()
    for raw in _SEGMENT_SPLIT_RE.split(s):
        piece = raw.strip()
        if len(piece) < 2:
            continue
        if len(piece) == 2:
            grams.add(piece)
            continue
        for i in range(len(piece) - 2):
            grams.add(piece[i : i + 3])
    return grams


def residual_segments(facet_text: str, slots: list[dict]) -> list[str]:
    """拷贝自产品 writer.py 同名函数（只读对照用）。"""
    marked_chunks: list[str] = []
    for chunk in re.split(r"\s+", facet_text or ""):
        normalized = _DECORATIVE_PUNCT_RE.sub("", norm(chunk))
        for connector in sorted(_CONNECTORS, key=len, reverse=True):
            normalized = normalized.replace(connector, "\n")
        marked_chunks.append(normalized)
    segments: list[str] = []
    for raw_segment in _SEGMENT_SPLIT_RE.split("\n".join(marked_chunks)):
        segment = raw_segment
        for token in sorted(_QUESTION_TOKENS, key=len, reverse=True):
            segment = segment.replace(token, "")
        if len(segment) >= 2:
            segments.append(segment)
    normalized_slots: list[str] = []
    for slot in slots:
        normalized_slot = _DECORATIVE_PUNCT_RE.sub("", norm(str(slot.get("slot") or "")))
        for raw_slot_segment in _SEGMENT_SPLIT_RE.split(normalized_slot):
            slot_segment = raw_slot_segment
            for token in sorted(_QUESTION_TOKENS, key=len, reverse=True):
                slot_segment = slot_segment.replace(token, "")
            if slot_segment:
                normalized_slots.append(slot_segment)
    return [
        segment
        for segment in segments
        if not any(
            normalized_slot in segment or segment in normalized_slot
            for normalized_slot in normalized_slots
        )
    ]


def load_tasks(volume: str) -> dict:
    path = (
        ROOT / "outputs/wm_eval_partial_v5/frozen/tasks.json"
        if volume == "v5"
        else ROOT / "outputs/wm_eval_split_v6/frozen/tasks.json"
    )
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    tasks = {}
    for task in data["tasks"]:
        facts = task.get("facts") or []
        tasks[task["task_id"]] = {
            "subqs": {s["subq_id"]: s for s in task.get("sub_questions") or []},
            "facts": facts,
            "entities": data["meta"].get("entities") or [],
        }
    return tasks


def load_rows() -> dict:
    rows = {}
    for path in (
        ROOT / "outputs/plan84/evidence_128/acceptance_v5_plan84.json",
        ROOT / "outputs/plan81/evidence_125/acceptance_v6_plan81_glm.json",
    ):
        data = json.loads(path.read_text(encoding="utf-8"))
        for row in data.get("rows") or []:
            rows[(row["task_id"], row["subq_id"])] = row
    return rows


def item_text(item: dict) -> str:
    return " ".join(str(item.get(k) or "") for k in ("subject", "attribute", "expected"))


def match_item(text: str, item_norms: list[str]) -> tuple[int, int] | tuple[None, int]:
    """按 3 字片段重合度找最匹配的条目；重合为 0 视为没匹配上。"""
    best_index, best_hits = None, 0
    for index, item_norm in enumerate(item_norms):
        hits = sum(1 for gram in text if gram in item_norm)
        if hits > best_hits:
            best_index, best_hits = index, hits
    return (best_index if best_hits else None), best_hits


def main() -> int:
    run = json.loads((HERE / "run.json").read_text(encoding="utf-8"))
    rows = load_rows()
    tasks = {"v5": load_tasks("v5"), "v6": load_tasks("v6")}

    units = []
    fact_stats = {"v5": [0, 0], "v6": [0, 0]}  # [covered, total]
    subq_stats = {"v5": [0, 0], "v6": [0, 0]}
    residual_stats = [0, 0]
    stated = {"n": 0, "quote_hit": 0}
    fact_status = {"n": 0, "stated_with_answer": 0, "matched": 0}
    missed5 = []
    pe12 = None

    for record in run["units"]:
        unit_id = record["unit_id"]
        volume = record["volume"]
        task_id = record["task_id"]
        unit_dir = WORK / unit_id
        if not (record.get("ok") and (unit_dir / "facts.json").exists()):
            units.append({"unit_id": unit_id, "volume": volume, "task_id": task_id, "skipped": record.get("error")})
            continue
        facts = json.loads((unit_dir / "facts.json").read_text(encoding="utf-8"))
        statuses = json.loads((unit_dir / "statuses.json").read_text(encoding="utf-8"))
        meta = json.loads((ROOT / record["meta_path"]).read_text(encoding="utf-8"))
        report_text = (ROOT / record["report_path"]).read_text(encoding="utf-8")
        cut = min([i for i in (report_text.find(h) for h in DECL_HEADINGS) if i >= 0], default=-1)
        body = (report_text[:cut] if cut >= 0 else report_text)
        body_norm = norm(body)

        task = tasks[volume][task_id]
        entities = task["entities"]
        produced_text = " ".join(item_text(f) for f in facts)
        produced_norm = norm(produced_text)
        item_norms = [norm(item_text(f)) for f in facts]

        unit_detail = {
            "unit_id": unit_id,
            "volume": volume,
            "task_id": task_id,
            "facts_n": len(facts),
            "status_counts": {k: sum(1 for s in statuses if s["status"] == k) for k in ("stated", "denied", "absent")},
            "fact_coverage": [],
            "subq_coverage": [],
            "residual": [],
            "fact_status": [],
        }

        # 引句逐字校验
        for index, status in enumerate(statuses):
            if status["status"] != "stated":
                continue
            stated["n"] += 1
            quote = norm(status["quote"])
            hit = bool(quote) and quote in body_norm
            if hit:
                stated["quote_hit"] += 1
            unit_detail["fact_status"].append(
                {"index": index, "quote_hit": hit, "item": item_text(facts[index])[:80]}
            )

        # 可答事实覆盖 + 状态
        for fact in task["facts"]:
            grams = content_grams(fact.get("probe_query") or "", entities)
            covered = any(gram in produced_norm for gram in grams)
            fact_stats[volume][1] += 1
            if covered:
                fact_stats[volume][0] += 1
            matched_index, hits = match_item(grams, item_norms)
            entry = {
                "fact_id": fact["id"],
                "subq_id": fact["subq_id"],
                "covered": covered,
                "matched_index": matched_index,
                "grams": sorted(grams)[:6],
            }
            if matched_index is not None:
                fact_status["matched"] += 1
                status = statuses[matched_index]
                quote_norm = norm(status["quote"])
                aliases = [norm(a) for a in (fact.get("aliases") or [])]
                has_answer = any(alias and alias in quote_norm for alias in aliases) or (
                    norm(fact.get("answer") or "") in quote_norm
                )
                entry.update({"status": status["status"], "quote_has_answer": has_answer})
                fact_status["n"] += 1
                if status["status"] == "stated" and has_answer:
                    fact_status["stated_with_answer"] += 1
                unit_detail["fact_status"].append(
                    {"fact_id": fact["id"], "status": status["status"], "quote_has_answer": has_answer}
                )
            unit_detail["fact_coverage"].append(entry)

        # 不可答小问覆盖 + 状态
        for subq_id, subq in task["subqs"].items():
            if subq.get("expected_answerable"):
                continue
            grams = content_grams(subq.get("text") or "", entities)
            covered = any(gram in produced_norm for gram in grams)
            subq_stats[volume][1] += 1
            if covered:
                subq_stats[volume][0] += 1
            matched_index, hits = match_item(grams, item_norms)
            entry = {"subq_id": subq_id, "covered": covered, "matched_index": matched_index}
            if matched_index is not None:
                entry["status"] = statuses[matched_index]["status"]
            unit_detail["subq_coverage"].append(entry)
            if subq_id == "PE12-S2":
                pe12 = entry

        # 已知失败单元的残留片段（第六版 PG01/PG05/PG06/PG10）
        if volume == "v6" and task_id in ("PG01", "PG05", "PG06", "PG10"):
            for facet in (meta.get("task_state") or {}).get("facets") or []:
                slots = facet.get("slots") or []
                if not slots:
                    continue
                for segment in residual_segments(facet.get("text") or "", slots):
                    residual_stats[1] += 1
                    covered = norm(segment) in produced_norm or segment in produced_norm
                    if covered:
                        residual_stats[0] += 1
                    unit_detail["residual"].append({"segment": segment, "covered": covered})

        units.append(unit_detail)

    # 5 条记录：应可答、但盲评没答（答案本身是“无法确认”的那类）
    for (task_id, subq_id), row in rows.items():
        if row.get("expected_answerable") is not True or row.get("truth_answered") is not False:
            continue
        volume = "v5" if task_id.startswith("PE") else "v6"
        for unit in units:
            if unit.get("task_id") != task_id:
                continue
            for entry in unit.get("fact_coverage") or []:
                if entry.get("subq_id") == subq_id:
                    missed5.append({"task_id": task_id, "subq_id": subq_id, **entry})

    total_facts = fact_stats["v5"][1] + fact_stats["v6"][1]
    summary = {
        "model": run["model"],
        "calls_used": run["calls_used"],
        "units_total": len(run["units"]),
        "units_ok": sum(1 for r in run["units"] if r.get("ok")),
        "q1_fact_coverage": {v: {"covered": fact_stats[v][0], "total": fact_stats[v][1]} for v in fact_stats},
        "q1_subq_coverage": {v: {"covered": subq_stats[v][0], "total": subq_stats[v][1]} for v in subq_stats},
        "q1_residual_coverage": {"covered": residual_stats[0], "total": residual_stats[1]},
        "q2_quote_verbatim": {"stated": stated["n"], "hit": stated["quote_hit"]},
        "q2_fact_status": dict(fact_status),
        "q2_fact_status_over_all_facts": {
            "stated_with_answer": fact_status["stated_with_answer"],
            "total_facts": total_facts,
        },
        "missed5": missed5,
        "pe12_s2": pe12,
    }
    (HERE / "metrics.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    (HERE / "details.json").write_text(json.dumps(units, ensure_ascii=False, indent=1), encoding="utf-8")

    def pct(a, b):
        return f"{a}/{b} = {a / b:.0%}" if b else "0/0"

    lines = [
        f"模型 {run['model']}，调用 {run['calls_used']} 次，单元 {summary['units_ok']}/{summary['units_total']} 完成",
        "",
        "问题一：清单拆得全不全",
        f"- 可答事实被拆出（字面下限）：第五版 {pct(*fact_stats['v5'])}；第六版 {pct(*fact_stats['v6'])}",
        f"- 不可答小问的窄项被拆出（字面下限）：第五版 {pct(*subq_stats['v5'])}；第六版 {pct(*subq_stats['v6'])}",
        f"- 已知失败单元里被整条作废的片段被拆出：{pct(*residual_stats)}",
        "",
        "问题二：状态标得靠不靠得住",
        f"- 有陈述条目的引句逐字命中报告：{pct(stated['quote_hit'], stated['n'])}",
        f"- 可答事实：匹配上条目 {fact_status['matched']} 条；状态=有陈述且引句含答案 {pct(fact_status['stated_with_answer'], fact_status['n'])}（分母=匹配上的条目）；按全部可答事实算 {pct(fact_status['stated_with_answer'], total_facts)}",
        f"- PE12-S2：{json.dumps(pe12, ensure_ascii=False)}",
    ]
    (HERE / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
