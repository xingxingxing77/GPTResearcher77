# -*- coding: utf-8 -*-
"""plan/70 §2.3(5)：重放脚本 p140_a——三种模式，都不重做研究，只在存档材料上重跑其中一步。

forensic    取证重放（修法二校准）：24 个开启单元 × 两版命令（v1/v2），提示词与比对函数
            从产品模块导入；输出逐方面结果、覆盖率、"答没答"真值对照、耗时、花费。
            → plan/70 §3.1.1 规则 1–4 的输入。
gate-calib  声明门校准（修法一校准）：36 个旧单元 × 1 次，调 plan/70 附录 B 提示词判
            "是不是用户问的"。"是不是用户问的"真值由评估员盲判（p140_b 包＋子代理）
            与用户裁决提供，在 p140_c 里合并出通过线 a–e。
product     产品函数重放（A1/A2）：直接调产品抽出来的两个模块级函数（步骤 3 之后才能跑）。
            A1：24 个开启单元过产品核对函数，与"答没答"真值对账；
            A2：36 个旧单元过产品声明门函数，与"是不是用户问的"真值对账。

口径：
- 单元与方面取自 meta.task_state（按 facet_id 排序）；报告正文剥掉"## 未覆盖/未完成方面"小节；
- "答没答"真值＝报告 103 定案（p134_a facet_truth 五条 × 旧评估员标签 × 用户裁决），此处重算不回写；
- 每次调用挂成本回调（按次花费累计），原始返回、解析结果、逐条结果、耗时、花费落盘；
- 超时、空文本、解析失败的调用换新连接补一次，两次都留（AGENTS §3.2）；
  补跑仍失败的单元不进计数，写进 summary.excluded。
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402
from gpt_researcher.stages import report_writer as product_writer  # noqa: E402
from gpt_researcher.utils.llm import create_chat_completion  # noqa: E402

DECL_RE = re.compile(r"##\s*未覆盖/未完成方面\s*\n.*$", re.S)

# plan/69 附录 A 提示词 v1 原文（plan/70 修法二之前的版本；冻结在此，
# 产品提示词已换成加严版 v2，取证重放的 v1 必须仍用这份原文）。
ANSWER_COVERAGE_PROMPT_V1 = """你是研究报告的答案覆盖检查器。给定原始任务、任务拆出的方面清单和报告正文，逐个判断：报告正文是否回答了该方面。

判定规则：
1. 报告正文里有针对该方面的具体陈述，才算已回答。只是出现相关的话题、名词或小标题，而没有给出该方面所要的具体信息，算未回答。
2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。
3. 方面清单里的每一个方面都要给出结论，一个都不能漏。
4. 判“已回答”时，从报告正文原样摘录一句能回答该方面的话；判“未回答”时 quote 留空。

只输出 JSON，不要解释：
{"answers": [{"facet_index": 0, "answered": true, "quote": "报告原句"}, {"facet_index": 1, "answered": false, "quote": ""}]}
facet_index 从 0 开始，与方面清单顺序一致；条数必须等于方面数。"""

# plan/70 附录 B 提示词 v1（原文；校准通过的版本回填 plan/70 §6）
GATE_PROMPT_V1 = """你是研究报告的声明把关员。给你用户的原始问题，和若干条准备写进报告末尾"未覆盖/未完成方面"的条目。逐条判断：这条问的事，是不是用户原始问题所问的。

判定规则：
1. 一条算"用户问到的"，当且仅当它问的事能由原始问题的字面意思直接展开得到。对"怎么样、如何、有哪些"这类泛问法做通常意义的展开（现状、原因、成效、问题、后续安排等），算用户问到的。
2. 条目里出现了原始问题没有提到的具体事物——具体的项目、产品、业务、事件、地点、机构、数字或专有名称——算"超出"。只看原始问题、不看任何资料就想不出来的具体事物，就是超出。
3. 只依据原始问题和这一条的文字判断，不要用自己的知识补充，也不要评价这一条问得好不好。
4. 每一条都要给出结论，一个都不能漏。

只输出 JSON，不要解释：
{"items": [{"item_index": 0, "asked_by_user": true}, {"item_index": 1, "asked_by_user": false}]}
item_index 从 0 开始，与条目清单顺序一致；条数必须等于条目数。"""

# plan/70 附录 B 提示词 v2（第 1 轮线 c 不过后的唯一一次修订；只改判定规则 2 的通用措辞，
# 无示例、无题面词。修订点：明确"具体事物"只指不看资料就想不出来的名称/数字，
# 问题维度词不算具体事物、条目问得细不影响判断）。
GATE_PROMPT_V2 = """你是研究报告的声明把关员。给你用户的原始问题，和若干条准备写进报告末尾"未覆盖/未完成方面"的条目。逐条判断：这条问的事，是不是用户原始问题所问的。

判定规则：
1. 一条算"用户问到的"，当且仅当它问的事能由原始问题的字面意思直接展开得到。对"怎么样、如何、有哪些"这类泛问法做通常意义的展开（现状、原因、成效、问题、后续安排等），算用户问到的。
2. 条目里出现了原始问题没有提到的具体事物——具体的项目、产品、业务、事件、地点、机构、数字或专有名称，也就是只看原始问题、不看任何资料就想不出来的东西——算"超出"。条目里表示问题维度或展开方向的常用词（现状、规模、进展、原因、影响、问题、反馈、风险、后续安排等）不算具体事物；条目问得细不细、展开到第几层，都不影响判断。
3. 只依据原始问题和这一条的文字判断，不要用自己的知识补充，也不要评价这一条问得好不好。
4. 每一条都要给出结论，一个都不能漏。

只输出 JSON，不要解释：
{"items": [{"item_index": 0, "asked_by_user": true}, {"item_index": 1, "asked_by_user": false}]}
item_index 从 0 开始，与条目清单顺序一致；条数必须等于条目数。"""

# plan/70 附录 A：命令 v2 = v1 规则 4 末尾追加一句，其余不动，无示例。
PROMPT_V2_SUFFIX = "摘录必须与正文逐字一致，不得改写、删减、合并或调整语序。"

# 24 个开启单元（取证重放、A1）与 36 个旧单元（声明门校准、A2）的存档位置
ON_PASS_ROOTS = [
    ROOT / "outputs/评测资产/工作记忆/形状卷/v3/work/p69a",        # P69A_*：12 开 + 12 关
    ROOT / "outputs/评测资产/工作记忆/形状卷/v3/work/p69a_pass2",  # P69B_*：12 开
]
FROZEN = ROOT / "outputs/评测资产/工作记忆/形状卷/v3/frozen"
OLD_RATINGS = {  # "答没答"评估员标签与裁决（报告 103 定案口径）
    "p69a": {
        "ratings_a": [str(ROOT / "outputs/验收证据/plan69/acceptance/ratings_A_part0{i}.json".format(i=i)) for i in range(1, 5)],
        "ratings_b": [str(ROOT / "outputs/验收证据/plan69/acceptance/ratings_B_part0{i}.json".format(i=i)) for i in range(1, 5)],
        "key": str(ROOT / "outputs/验收证据/plan69/acceptance/blind_pkg_key.json"),
    },
    "p69a_pass2": {
        "ratings_a": [str(ROOT / "outputs/验收证据/plan69/acceptance_pass2/ratings_A_part0{i}.json".format(i=i)) for i in range(1, 3)],
        "ratings_b": [str(ROOT / "outputs/验收证据/plan69/acceptance_pass2/ratings_B_part0{i}.json".format(i=i)) for i in range(1, 3)],
        "key": str(ROOT / "outputs/验收证据/plan69/acceptance_pass2/blind_pkg_key.json"),
    },
}
OLD_ADJUDICATIONS = ROOT / "outputs/验收证据/plan69/acceptance/pass2/adjudications.json"

REPLAY_TIMEOUT_S = 300  # 重放安全上限（为拿耗时分布，非产品口径；产品等待上限另行写死）


def load_env() -> None:
    """模型后端（plan/70 v5）：有 OPENCODE_* 就走 opencodego，否则回退火山引擎 ARK。"""
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    opencode_base = (os.environ.get("OPENCODE_BASE_URL") or "").strip()
    opencode_key = (os.environ.get("OPENCODE_API_KEY") or "").strip()
    if opencode_base and opencode_key:
        os.environ["OPENAI_BASE_URL"] = opencode_base.rstrip("/")
        os.environ["OPENAI_API_KEY"] = opencode_key
        return
    base_url = os.environ["ARK_BASE_URL"].rstrip("/")
    os.environ["OPENAI_BASE_URL"] = base_url + "/v3"
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]


def llm_backend() -> tuple[str, dict]:
    """当前模型名与 LLM 附加参数（opencodego 需要会话头；ARK 不需要）。"""
    if (os.environ.get("OPENCODE_BASE_URL") or "").strip() and (
        os.environ.get("OPENCODE_API_KEY") or ""
    ).strip():
        model = (os.environ.get("OPENCODE_MODEL") or "deepseek-v4.1-flash").strip()
        return model, {
            "default_headers": {
                "x-opencode-session": "gpt-researcher-plan70",
                "User-Agent": "gpt-researcher/plan70",
            }
        }
    return "glm-5.3-flash", {}


class CostRecorder:
    """工装调模型必挂成本回调（plan/69 教训）：按次花费累计并逐次留档。"""

    def __init__(self) -> None:
        self.entries: list[float] = []

    def __call__(self, cost: float) -> None:
        try:
            self.entries.append(float(cost or 0))
        except (TypeError, ValueError):
            self.entries.append(0.0)

    @property
    def total(self) -> float:
        return round(sum(self.entries), 6)


def strip_declaration(report: str) -> str:
    return DECL_RE.sub("", report or "").rstrip() + "\n"


def build_prompt_v2() -> str:
    """命令 v2：产品现行提示词（plan/70 修法二起＝v1 规则 4 末尾加严一句）。"""
    return product_writer._ANSWER_COVERAGE_PROMPT


def quote_coverage(quote: str, report_body: str) -> float:
    """plan/70 §2.2.3 第 2 层算法：统一写法后按顺序对齐，≥3 字匹配块字数 ÷ 摘句字数。

    与产品实现共用 _normalize_quote_text；产品侧第 2 层上线后由测试钉住两边一致。
    """
    needle = product_writer._normalize_quote_text(quote)
    hay = product_writer._normalize_quote_text(report_body)
    if not needle or not hay:
        return 0.0
    matcher = difflib.SequenceMatcher(None, needle, hay, autojunk=False)
    matched = sum(b.size for b in matcher.get_matching_blocks() if b.size >= 3)
    return matched / len(needle)


def collapse_evaluator_vote(slots: list[bool | None]) -> bool | None:
    """同一位评估员的多个分片文件 → 一票。

    每个方面只会出现在该评估员的某一个分片里，其余分片对该方面没有记录；
    取唯一非空值；万一冲突（不应发生）记 None（保守，当争议处理）。
    """
    vals = [v for v in slots if v is not None]
    if vals and all(v == vals[0] for v in vals):
        return vals[0]
    return None


def load_units(roots: list[Path], on_only: bool) -> list[dict]:
    """读存档单元：meta、报告正文（剥声明小节）、方面清单、逐方面"答没答"真值。"""
    tasks = {t["task_id"]: t for t in json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    entities: dict[str, set[str]] = {"__global__": set()}
    ents_path = FROZEN / "entities.json"
    if ents_path.exists():
        raw = json.loads(ents_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "targets" in raw:
            entities["__global__"] = set(raw.get("targets") or []) | set(raw.get("distractors") or [])
        elif isinstance(raw, dict):
            entities = {k: set(v) for k, v in raw.items() if isinstance(v, list)}

    # 旧评估员标签与裁决 → {单元名: {方面序号: [甲, 乙]}} / {单元名: {方面序号: verdict}}
    # 每位评估员的分片文件合并成一票（与 p139_c 的 load_ratings_raw 同口径），不按文件拆槽位
    votes_by_unit: dict[str, dict[int, list[bool | None]]] = {}
    for group, spec in OLD_RATINGS.items():
        a_slots = scorer.load_ratings(spec["ratings_a"], spec["key"])
        b_slots = scorer.load_ratings(spec["ratings_b"], spec["key"])
        for unit, per in {**a_slots, **b_slots}.items():
            idx_votes = votes_by_unit.setdefault(unit, {})
            for idx in set(per) | set(b_slots.get(unit, {})):
                va = collapse_evaluator_vote(a_slots.get(unit, {}).get(idx, []))
                vb = collapse_evaluator_vote(b_slots.get(unit, {}).get(idx, []))
                if va is not None or vb is not None:
                    idx_votes[idx] = [va, vb]
    adj_by_unit: dict[str, dict[int, str]] = {}
    if OLD_ADJUDICATIONS.exists():
        adj_by_unit = scorer.load_adjudications(str(OLD_ADJUDICATIONS))

    units = []
    for root in roots:
        for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            if on_only and not d.name.endswith("_on"):
                continue
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            task = tasks.get(meta.get("task"))
            if not task:
                continue
            state = meta.get("task_state") or {}
            # 与判分器 facet_accounting 同一顺序（列表序，不按 facet_id 排）
            facets = [{"index": i, "text": f.get("text", "")} for i, f in enumerate(state.get("facets") or [])]
            if not facets:
                continue
            report_path = d / "report.md"
            report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
            rows = []
            slice_path = d / "server_slice.jsonl"
            if slice_path.exists():
                rows = [json.loads(x) for x in slice_path.read_text(encoding="utf-8").splitlines() if x.strip()]
            # "答没答"真值：与判分器 facet_accounting 同一套代码路径（真值五条 × 评估员 × 裁决）
            scoring = scorer.eval_run(task, meta, rows, report, entities,
                                      votes_by_unit.get(d.name) or {}, adj_by_unit.get(d.name) or {})
            truths = {r["index"]: r["truth"] for r in (scoring.get("answer_coverage") or {}).get("rows", [])}
            units.append({
                "unit": d.name,
                "group": root.name,
                "query": meta.get("query") or task.get("query") or "",
                "facets": facets,
                "body": strip_declaration(report),
                "truths": truths,
            })
    return units


async def call_llm(prompt: str, recorder: CostRecorder) -> tuple[str, float, str]:
    """单次调用：返回 (原始返回, 耗时, 错误名)；错误时原始返回为空串。"""
    model, llm_kwargs = llm_backend()
    started = time.monotonic()
    try:
        resp = await asyncio.wait_for(
            create_chat_completion(
                messages=[{"role": "user", "content": prompt}],
                model=model,
                llm_provider="openai",
                temperature=0.2,
                max_tokens=product_writer._ANSWER_COVERAGE_MAX_TOKENS,
                llm_kwargs=llm_kwargs,
                cost_callback=recorder,
            ),
            timeout=REPLAY_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001 —— 分诊需要留下错误名
        return "", round(time.monotonic() - started, 1), type(exc).__name__
    return str(resp or ""), round(time.monotonic() - started, 1), ""


def parse_gate(raw: str, count: int) -> tuple[list[bool] | None, str]:
    """解析声明门输出：[{item_index, asked_by_user}]；条数或编号对不上→整次作废。"""
    import json_repair
    try:
        parsed = json_repair.loads(raw or "")
    except Exception:
        return None, "parse_failed"
    if not isinstance(parsed, dict):
        return None, "parse_failed"
    items = parsed.get("items")
    if not isinstance(items, list):
        return None, "parse_failed"
    if len(items) != count:
        return None, "count_mismatch"
    by_index: dict[int, bool] = {}
    for item in items:
        if not isinstance(item, dict):
            return None, "parse_failed"
        index = item.get("item_index")
        asked = item.get("asked_by_user")
        if type(index) is not int or not 0 <= index < count or index in by_index:
            return None, "index_mismatch"
        if not isinstance(asked, bool):
            return None, "parse_failed"
        by_index[index] = asked
    return [by_index[i] for i in range(count)], ""


# ---------------------------------------------------------------- forensic 模式


def build_full_input(prompt_text: str, query: str, facet_texts: list[str], body: str) -> str:
    """提示词正文 ＋ 与产品 _build_answer_coverage_prompt 完全相同的输入拼装。

    输入部分一律从产品拼装结果里截取（产品提示词前缀之后的整段），
    v1 用冻结常量、v2 用产品现行提示词，两版只有提示词正文不同、输入逐字一致。
    """
    full_product = product_writer._build_answer_coverage_prompt(query, facet_texts, body)
    input_part = full_product[len(product_writer._ANSWER_COVERAGE_PROMPT) + 2:]
    return prompt_text + "\n\n" + input_part


async def run_forensic(out_dir: Path, concurrency: int = 2, versions: tuple[str, ...] = ("v1", "v2")) -> dict:
    units = load_units(ON_PASS_ROOTS, on_only=True)
    prompt_v2 = build_prompt_v2()
    print(f"[forensic] units={len(units)} facets={sum(len(u['facets']) for u in units)} versions={versions}", flush=True)

    sem = asyncio.Semaphore(concurrency)

    async def judge(u: dict, version: str, prompt: str) -> dict:
        rec1 = CostRecorder()
        async with sem:
            raw, sec, err = await call_llm(prompt, rec1)
        row: dict = {"version": version, "unit": u["unit"],
                     "first": {"raw": raw, "seconds": sec, "error": err, "cost_usd": rec1.total},
                     "retry": None}
        parsed = None
        if not err and raw.strip():
            parsed, reason = product_writer._parse_answer_coverage(raw, len(u["facets"]))
            if parsed is None:
                row["first"]["parse_fail_reason"] = reason
        # 分诊补跑：超时、空文本、解析失败 → 换新连接补一次，两次都留
        if err or not raw.strip() or parsed is None:
            rec2 = CostRecorder()
            async with sem:
                raw2, sec2, err2 = await call_llm(prompt, rec2)
            row["retry"] = {"raw": raw2, "seconds": sec2, "error": err2, "cost_usd": rec2.total}
            if not err2 and raw2.strip():
                parsed, reason = product_writer._parse_answer_coverage(raw2, len(u["facets"]))
                if parsed is None:
                    row["retry"]["parse_fail_reason"] = reason
        rows = []
        if parsed is not None:
            for i, (answered, quote) in enumerate(parsed):
                quote_ok = product_writer._quote_in_report(quote, u["body"])
                cov = quote_coverage(quote, u["body"]) if (answered and quote and not quote_ok) else None
                rows.append({
                    "facet_index": i,
                    "answered": answered,
                    "quote": quote,
                    "quote_ok": quote_ok,
                    "coverage": round(cov, 4) if cov is not None else None,
                    "truth": u["truths"].get(i),
                    # 误降级＝判已答、摘句对不上（产品会记 unknown）、真值其实已答
                    "misgraded": bool(answered and not quote_ok and u["truths"].get(i) == "answered"),
                })
        row["rows"] = rows
        row["parse_ok"] = parsed is not None
        return row

    jobs = []
    for u in units:
        if "v1" in versions:
            jobs.append((u, "v1", build_full_input(
                ANSWER_COVERAGE_PROMPT_V1, u["query"], [f["text"] for f in u["facets"]], u["body"])))
        if "v2" in versions:
            jobs.append((u, "v2", build_full_input(
                prompt_v2, u["query"], [f["text"] for f in u["facets"]], u["body"])))
    results = await asyncio.gather(*(judge(u, v, p) for u, v, p in jobs))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "forensic_rows.json").write_text(
        json.dumps({"units": units, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8")

    # 汇总：规则 1（判断线）与规则 3/4（选层）的输入数字；两版命令各自查
    return summarize_forensic(units, results, versions, out_dir)


def summarize_forensic(units: list[dict], results: list[dict], versions: tuple[str, ...], out_dir: Path) -> dict:
    """按真值五条重算规则 1–4 的输入数字。

    真值与"误降级"都以 units 里刚重载的真值为准（重算模式据此修复历史真值，
    在线模式的真值本来就用同一来源），quote_ok/coverage 沿用逐行已存结果。
    """
    by_unit: dict[str, dict[str, dict]] = {}
    for r in results:
        by_unit.setdefault(r["unit"], {})[r["version"]] = r
    truth_maps = {u["unit"]: u["truths"] for u in units}
    failed_quotes: dict[str, list] = {v: [] for v in versions}
    summary: dict = {"units_total": len(units), "excluded": [], "versions": {}, "failed_quotes": failed_quotes}
    for version in versions:
        false_ans = true_unans = misgraded = 0
        cov_ge = 0
        seconds: list[float] = []
        cost = 0.0
        parse_fail = 0
        for u in units:
            row = by_unit[u["unit"]].get(version)
            if row is None or not row["parse_ok"]:
                parse_fail += 1
                continue
            cost += (row["first"].get("cost_usd") or 0) + ((row.get("retry") or {}).get("cost_usd") or 0)
            seconds.append(row["first"].get("seconds") or 0)
            for fr in row["rows"]:
                fr["truth"] = truth_maps[u["unit"]].get(fr["facet_index"])
                fr["misgraded"] = bool(fr["answered"] and not fr["quote_ok"] and fr["truth"] == "answered")
                truth = fr["truth"]
                if truth == "missed" and fr["answered"]:
                    false_ans += 1
                if truth == "answered" and not fr["answered"]:
                    true_unans += 1
                if fr["misgraded"]:
                    misgraded += 1
                    failed_quotes[version].append({
                        "unit": u["unit"], "facet_index": fr["facet_index"],
                        "quote": fr["quote"], "coverage": fr["coverage"], "truth": truth})
                    if (fr["coverage"] or 0) >= 0.85:
                        cov_ge += 1
        summary["versions"][version] = {
            "parse_fail_units": parse_fail,
            "真没答判已答": false_ans,           # 规则 1 左：≤1（4 个里）
            "真答了判没答": true_unans,          # 规则 1 右：≤1（92 个里）
            "误降级": misgraded,                # 规则 2/3 的输入
            "误降级且覆盖率≥0.85": cov_ge,        # 规则 3：不少于 2 个 → 加第 2 层
            "seconds": sorted(seconds),
            "cost_usd": round(cost, 4),
        }
    # 补跑仍失败的单元不进计数
    for u in units:
        for version in versions:
            row = by_unit[u["unit"]].get(version)
            if row is None or not row["parse_ok"]:
                summary["excluded"].append({"unit": u["unit"], "version": version})
    (out_dir / "forensic_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary["versions"], ensure_ascii=False, indent=1))
    total_cost = sum(v["cost_usd"] for v in summary["versions"].values())
    print(f"[forensic] cost=${total_cost:.4f} excluded={len(summary['excluded'])}")
    return summary


# ---------------------------------------------------------------- gate-calib 模式


async def run_gate_calib(out_dir: Path, concurrency: int = 2, prompt_version: str = "v1") -> dict:
    units = load_units(ON_PASS_ROOTS, on_only=False)
    gate_prompt = GATE_PROMPT_V1 if prompt_version == "v1" else GATE_PROMPT_V2
    print(f"[gate-calib] units={len(units)} prompt={prompt_version}", flush=True)
    sem = asyncio.Semaphore(concurrency)

    async def judge(u: dict) -> dict:
        items = []
        excluded = []
        for f in u["facets"]:
            pruned = scorer.strip_bracketed(f["text"])
            if pruned is None:
                excluded.append({"facet_index": f["index"], "reason": "unclosed"})
            elif not pruned:
                excluded.append({"facet_index": f["index"], "reason": "empty"})
            else:
                items.append({"facet_index": f["index"], "text": pruned})
        prompt = gate_prompt + "\n\n" + f"原始问题：{u['query']}\n条目清单（编号从 0 开始）：\n" + "\n".join(
            f"{n}. {it['text']}" for n, it in enumerate(items)
        )
        rec = CostRecorder()
        async with sem:
            raw, sec, err = await call_llm(prompt, rec)
        row: dict = {"unit": u["unit"], "query": u["query"], "cost_usd": rec.total,
                     "first": {"raw": raw, "seconds": sec, "error": err},
                     "items": items, "excluded": excluded, "empty_input": not items}
        parsed = None
        reason = ""
        if items and not err and raw.strip():
            parsed, reason = parse_gate(raw, len(items))
            if parsed is None:
                row["first"]["parse_fail_reason"] = reason
        if items and (err or not raw.strip() or parsed is None):
            rec2 = CostRecorder()
            async with sem:
                raw2, sec2, err2 = await call_llm(prompt, rec2)
            row["retry"] = {"raw": raw2, "seconds": sec2, "error": err2, "cost_usd": rec2.total}
            if not err2 and raw2.strip():
                parsed, reason = parse_gate(raw2, len(items))
                if parsed is None:
                    row["retry"]["parse_fail_reason"] = reason
        rows = []
        if parsed is not None:
            for n, it in enumerate(items):
                rows.append({"facet_index": it["facet_index"], "text": it["text"],
                             "asked_by_user": parsed[n]})
        row["rows"] = rows
        row["parse_ok"] = parsed is not None or not items
        return row

    results = await asyncio.gather(*(judge(u) for u in units))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gate_calibration_rows.json").write_text(
        json.dumps({"results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    seconds = sorted((r["first"].get("seconds") or 0) for r in results)
    parse_fail = [r["unit"] for r in results if not r["parse_ok"]]
    # 花费按逐行记录求和（每次调用的 CostRecorder 各自独立，含补跑）
    cost_total = sum(
        (r.get("cost_usd") or 0) + ((r.get("retry") or {}).get("cost_usd") or 0)
        for r in results
    )
    summary = {
        "units": len(results),
        "facets_input": sum(len(r["items"]) for r in results),
        "facets_excluded": sum(len(r["excluded"]) for r in results),
        "empty_input_units": [r["unit"] for r in results if r["empty_input"]],
        "parse_fail_units": parse_fail,
        "seconds": seconds,
        "over_60s": sum(1 for s in seconds if s > 60),
        "cost_usd": round(cost_total, 4),
    }
    (out_dir / "gate_calibration_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return summary


# ---------------------------------------------------------------- product 模式（A1/A2）


async def run_product(out_dir: Path, concurrency: int = 2, skip_a2: bool = False) -> dict:
    """直接调产品抽出来的两个模块级函数（步骤 3 之后才存在；缺了就报错停下）。

    产品函数返回 None（整次作废）的单元按分诊补跑一次，两次结果都留；补跑仍作废的单元
    单列 excluded，不进 A1/A2 计数。--skip-a2：只跑 A1（plan/70 v4：声明门不采纳，
    A2 没有可对账的读数，不运行）。A1 只依赖 check_answer_coverage_llm，
    A2 才依赖 confirm_declaration_items。
    """
    check = getattr(product_writer, "check_answer_coverage_llm", None)
    confirm = getattr(product_writer, "confirm_declaration_items", None)
    missing = [n for n, f in (("check_answer_coverage_llm", check),) if f is None]
    if not skip_a2 and confirm is None:
        missing.append("confirm_declaration_items")
    if missing:
        raise SystemExit(f"产品模块还没有可重放的函数：{missing}（先做步骤 3 产品编码）")

    def make_llm(rec: CostRecorder):
        async def llm_call(prompt: str) -> str:
            raw, _sec, err = await call_llm(prompt, rec)
            if err:
                raise RuntimeError(err)
            return raw
        return llm_call

    sem = asyncio.Semaphore(concurrency)

    async def a1_one(u: dict) -> dict:
        rec = CostRecorder()
        async with sem:
            statuses, meta = await check(u["query"], [f["text"] for f in u["facets"]], u["body"], make_llm(rec))
        row: dict = {"kind": "A1", "unit": u["unit"], "cost_usd": rec.total,
                     "meta": meta, "retry": None, "parse_ok": statuses is not None}
        if statuses is None:  # 分诊补跑：整次作废换新连接再来一次，两次都留
            rec2 = CostRecorder()
            async with sem:
                statuses2, meta2 = await check(u["query"], [f["text"] for f in u["facets"]], u["body"], make_llm(rec2))
            row["retry"] = {"meta": meta2, "cost_usd": rec2.total}
            statuses = statuses2
            row["parse_ok"] = statuses2 is not None
        rows = []
        if statuses is not None:
            for i, f in enumerate(u["facets"]):
                rows.append({"facet_index": i, "status": statuses[i], "truth": u["truths"].get(i)})
        row["rows"] = rows
        return row

    async def a2_one(u: dict) -> dict:
        items = []
        excluded = []
        for f in u["facets"]:
            pruned = scorer.strip_bracketed(f["text"])
            if pruned is None:
                excluded.append({"facet_index": f["index"], "reason": "unclosed"})
            elif not pruned:
                excluded.append({"facet_index": f["index"], "reason": "empty"})
            else:
                items.append({"facet_index": f["index"], "text": pruned})
        rec = CostRecorder()
        async with sem:
            verdicts, meta = await confirm(u["query"], [it["text"] for it in items], make_llm(rec))
        row: dict = {"kind": "A2", "unit": u["unit"], "cost_usd": rec.total, "meta": meta,
                     "retry": None, "excluded": excluded, "empty_input": not items,
                     "parse_ok": verdicts is not None or not items}
        if items and verdicts is None:  # 分诊补跑
            rec2 = CostRecorder()
            async with sem:
                verdicts2, meta2 = await confirm(u["query"], [it["text"] for it in items], make_llm(rec2))
            row["retry"] = {"meta": meta2, "cost_usd": rec2.total}
            verdicts = verdicts2
            row["parse_ok"] = verdicts2 is not None
        rows = []
        if verdicts is not None:
            for n, it in enumerate(items):
                rows.append({"facet_index": it["facet_index"], "asked_by_user": verdicts[n]})
        row["rows"] = rows
        return row

    a1_units = load_units(ON_PASS_ROOTS, on_only=True)
    a2_units = [] if skip_a2 else load_units(ON_PASS_ROOTS, on_only=False)
    a1 = await asyncio.gather(*(a1_one(u) for u in a1_units))
    a2 = [] if skip_a2 else await asyncio.gather(*(a2_one(u) for u in a2_units))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "product_replay_rows.json").write_text(
        json.dumps({"A1": a1, "A2": a2}, ensure_ascii=False, indent=1), encoding="utf-8")

    # A1 对账：记 unknown 但真值已答 ≤ 1；真值未答却最终记已答 = 0
    a1_unknown_answered = [
        {"unit": r["unit"], "facet_index": fr["facet_index"]}
        for r in a1 if r["parse_ok"] for fr in r["rows"]
        if fr["status"] == "unknown" and fr["truth"] == "answered"
    ]
    a1_flipped = [
        {"unit": r["unit"], "facet_index": fr["facet_index"]}
        for r in a1 if r["parse_ok"] for fr in r["rows"]
        if fr["status"] == "answered" and fr["truth"] == "missed"
    ]
    cost_total = sum(
        (r.get("cost_usd") or 0) + ((r.get("retry") or {}).get("cost_usd") or 0)
        for r in list(a1) + list(a2)
    )
    summary = {
        "A1": {
            "units": len(a1),
            "excluded_units": [r["unit"] for r in a1 if not r["parse_ok"]],
            "unknown_但真值已答": a1_unknown_answered,   # A1 判据：≤1
            "真值未答却记已答": a1_flipped,              # A1 判据：=0
            "status_counts": {
                s: sum(1 for r in a1 if r["parse_ok"] for fr in r["rows"] if fr["status"] == s)
                for s in ("answered", "missing", "unknown")
            },
        },
        "A2": {
            "skipped": skip_a2,
            "units": len(a2),
            "excluded_units": [r["unit"] for r in a2 if not r["parse_ok"]],
            "empty_input_units": [r["unit"] for r in a2 if r["empty_input"]],
            "rows": sum(len(r["rows"]) for r in a2),
        },
        "cost_usd": round(cost_total, 4),
    }
    (out_dir / "product_replay_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["forensic", "gate-calib", "product", "recompute-forensic"])
    ap.add_argument("--out", required=True, help="输出目录，如 outputs/验收证据/plan70/forensic_replay")
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--versions", default="v1,v2", help="forensic 模式跑哪几版命令（逗号分隔；v2 单独重跑用 v2）")
    ap.add_argument("--gate-prompt", default="v1", choices=["v1", "v2"], help="gate-calib 用哪版声明门提示词")
    ap.add_argument("--skip-a2", action="store_true", help="product 模式只跑 A1（A2 不运行）")
    ap.add_argument("--rows", default=None, help="recompute-forensic：已存的 forensic_rows.json（不重调模型）")
    args = ap.parse_args()
    load_env()
    out_dir = Path(args.out)
    if args.mode == "forensic":
        versions = tuple(v.strip() for v in args.versions.split(",") if v.strip())
        assert versions and all(v in ("v1", "v2") for v in versions)
        asyncio.run(run_forensic(out_dir, args.concurrency, versions))
    elif args.mode == "gate-calib":
        asyncio.run(run_gate_calib(out_dir, args.concurrency, getattr(args, "gate_prompt", "v1")))
    elif args.mode == "recompute-forensic":
        versions = tuple(v.strip() for v in args.versions.split(",") if v.strip())
        assert versions and all(v in ("v1", "v2") for v in versions)
        saved = json.loads(Path(args.rows).read_text(encoding="utf-8"))
        units = load_units(ON_PASS_ROOTS, on_only=True)
        saved_units = {u["unit"] for u in saved["units"]}
        assert saved_units == {u["unit"] for u in units}, "存档单元集合与现算不一致"
        summarize_forensic(units, saved["results"], versions, out_dir)
    else:
        asyncio.run(run_product(out_dir, args.concurrency, skip_a2=args.skip_a2))


if __name__ == "__main__":
    main()
