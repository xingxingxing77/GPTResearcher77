# -*- coding: utf-8 -*-
"""plan/56 后续诊断：160 直接块 12 条双证据失分题的卡级漏斗（p124_a）。

对 12 题各跑一次真实产品召回（配置与 p102_a 完全一致：逐卡判定+半覆盖例外、
覆盖补选、组合核验、年门、fail-closed），采集：
1. rec.dropped 全量——逐卡精确丢弃原因（第二元素即记忆 ID，p102_a 当时只存了计数）；
2. 包裹 llm_gate_call 捕获每次判定调用：类型（逐卡/子问题/批量复查/分解/覆盖/组合）、
   命中的卡、原始响应、耗时；
3. trace 事件：memory.multifact_coverage(_blocked) / combination_rejected / judge_fail_closed；
4. 逐卡独立复核（不依赖召回内部）：按载荷 memory_id 在云端库找卡（不用点 ID）；
   稠密路复算（余弦×新鲜度，门槛 0.45 取前 10，预候选 50）；重排分（产品口径=
   查询+" "+摘要截 800，门槛 2.8）；年份冲突（_extract_years/_year_conflict）。

输出：frozen/work/dual160_funnel.json（逐题增量落盘）。
停止条件：只诊断不改产品；429 立即停；memory.error 自动补跑一次并保留两次结果。
"""
import asyncio
import io
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
# Qoder 环境代理变量会破坏 httpx（InvalidURL ':1]'）：先清空再设 NO_PROXY（不带方括号）
for _k in [k for k in os.environ if "PROXY" in k.upper()]:
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    _extract_years,
    _freshness,
    _looks_prior_reference,
    _one_line,
    _year_conflict,
)
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "dual160_funnel.json"
COLL = "gptr_memory_eval_v4_expanded2"
SCOPE = "mem-v3"
EMB_MODEL = "ollama:bge-m3"
EXPECTED_QIDS = {"Z081", "Z084", "Z089", "Z094", "Z095", "Z109",
                 "Z111", "Z134", "Z138", "Z140", "Z152", "Z155"}
RERANK_URL = "http://127.0.0.1:8081/rerank"
RERANK_MIN = 2.8
DENSE_MIN = 0.45

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

after5 = json.loads((W / "v8_direct_regression_expanded2_after5.json").read_text(encoding="utf-8"))
fail_rows = {rid: r for rid, r in after5.get("results", {}).items()
             if r.get("label") == "direct_double" and r.get("double_complete") is False}
QIDS = sorted(fail_rows)
if set(QIDS) != EXPECTED_QIDS:
    print(f"WARN: after5 失分清单与交接卡不一致：after5={QIDS}", flush=True)
v8 = {q["id"]: q for q in json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]}

# 可选：命令行传题号 → 补采模式（只跑指定题，结果合并进同一输出文件）
MERGE_QIDS = [a.strip().upper() for a in sys.argv[1:] if a.strip()]
if MERGE_QIDS:
    QIDS = [q for q in QIDS if q in MERGE_QIDS]
    print(f"补采模式：{QIDS}", flush=True)

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client import models as rest  # noqa: E402

qc = QdrantClient(url=os.environ["MEMORY_QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY"),
                  timeout=30, check_compatibility=False)
# 与产品召回同一过滤口径（scope + active + embedding_model），带向量做稠密复算
RECORDS: dict[str, dict] = {}
_n_total = 0
_offset = None
while True:
    points, _offset = qc.scroll(
        COLL, limit=100, offset=_offset, with_payload=True, with_vectors=True,
        scroll_filter=rest.Filter(must=[
            rest.FieldCondition(key="scope", match=rest.MatchValue(value=SCOPE)),
            rest.FieldCondition(key="status", match=rest.MatchValue(value="active")),
            rest.FieldCondition(key="embedding_model", match=rest.MatchValue(value=EMB_MODEL)),
        ]),
    )
    for pt in points:
        _n_total += 1
        pl = pt.payload or {}
        mid = str(pl.get("memory_id") or "")
        vec = pt.vector
        if isinstance(vec, dict):
            vec = next(iter(vec.values())) if vec else []
        if mid:
            RECORDS[mid] = {
                "summary": str(pl.get("summary") or ""),
                "query": str(pl.get("query") or ""),
                "created_at": pl.get("created_at"),
                "last_used_at": pl.get("last_used_at"),
                "vector": list(vec) if vec is not None else [],
            }
    if _offset is None:
        break
print(f"库卡数：过滤口径 {len(RECORDS)} / 全部点 {_n_total}（主库应为 243）", flush=True)
if len(RECORDS) < 200:
    print("WARN: 过滤口径卡数偏少，核对 scope/embedding_model 口径", flush=True)


def find_card(prefix: str) -> str | None:
    for mid in RECORDS:
        if mid.startswith(prefix):
            return mid
    return None


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


def rerank_smoke() -> bool:
    try:
        r = httpx.post(RERANK_URL, json={"query": "s", "candidates": [{"id": "a", "text": "x"}]}, timeout=10)
        return r.status_code == 200
    except Exception:
        return False


def rerank_scores(query: str, mids: list[str]) -> dict[str, float]:
    """产品口径独立打分：查询 + " " + 摘要，截 800 字。"""
    if not mids:
        return {}
    cands = [{"id": mid[:8], "text": (_one_line(query) + " " + _one_line(RECORDS[mid]["summary"]))[:800]}
             for mid in mids]
    r = httpx.post(RERANK_URL, json={"query": query, "candidates": cands}, timeout=120)
    r.raise_for_status()
    return {s["id"]: round(float(s["score"]), 3) for s in r.json()["scores"]}


def dense_replication(qv: list[float], now: datetime) -> dict[str, dict]:
    """复算产品稠密路：余弦×新鲜度 ≥0.45，按（分, 创建时间）降序取前 10；预候选=余弦前 50。"""
    rows = []
    for mid, info in RECORDS.items():
        vec = info["vector"]
        if not vec or len(vec) != len(qv):
            continue
        cos = sum(a * b for a, b in zip(qv, vec))  # 库内向量已归一化
        created = _parse_dt(info["created_at"]) or datetime(1970, 1, 1, tzinfo=timezone.utc)
        rec_like = SimpleNamespace(query=info["query"], summary=info["summary"],
                                   created_at=created, last_used_at=_parse_dt(info["last_used_at"]))
        fr = _freshness(rec_like, now)
        rows.append({"mid": mid, "cos": cos, "dense_score": cos * fr, "created_ts": created.timestamp()})
    rows.sort(key=lambda r: -r["cos"])
    cos_rank = {r["mid"]: i + 1 for i, r in enumerate(rows)}
    # 产品语义：只有预候选（余弦前 50）里的卡才参与稠密打分
    pre = [r for r in rows if cos_rank[r["mid"]] <= 50 and r["dense_score"] >= DENSE_MIN]
    pre.sort(key=lambda r: (-r["dense_score"], -r["created_ts"]))
    top10 = {r["mid"] for r in pre[:10]}
    return {
        r["mid"]: {
            "cos": round(r["cos"], 4),
            "cos_rank": cos_rank[r["mid"]],
            "dense_score": round(r["dense_score"], 4),
            "in_dense_top10": r["mid"] in top10,
        }
        for r in rows
    }


# ---------- 判定调用包裹 ----------

real_gate = make_anthropic_gate_call(model="glm-5.3-flash")
gate_log: list[dict] = []


def classify_gate_call(system: str, user: str) -> str:
    if "查询分解器" in system:
        return "decompose"
    if "记忆交付选择器" in system:
        return "multifact_coverage"
    if "组合核验员" in system:
        return "combination_check"
    if "两张候选记忆合起来" in system:
        return "pair_judge"
    if "指定的子问题" in system:
        return "subq_judge"
    if "记忆筛选器" in system:
        return "batch_judge" if "只输出 JSON 数组" in user else "single_judge"
    return "other"


def _match_card_by_text(cand: str) -> str | None:
    cand_n = _one_line(cand)
    if not cand_n:
        return None
    for mid, info in RECORDS.items():
        expect = _one_line(info["summary"])[:800]
        if expect == cand_n:
            return mid
        if len(cand_n) >= 40 and expect.startswith(cand_n[:60]):
            return mid
    return None


def match_card_from_user(user: str) -> str | None:
    """逐卡/子问题判定：取"候选记忆："段的文本映射回库卡。"""
    seg = user.split("候选记忆：\n", 1)
    if len(seg) < 2:
        return None
    cand = seg[1].split("\n\n判定规则", 1)[0].strip()
    return _match_card_by_text(cand)


def match_batch_pool(user: str) -> dict[int, str]:
    """批量复查（编号池）：[i] 文本 → 记忆 ID。"""
    seg = user.split("候选记忆：\n", 1)
    if len(seg) < 2:
        return {}
    block = seg[1].split("\n\n判定规则", 1)[0]
    mapping: dict[int, str] = {}
    for line in block.splitlines():
        m = re.match(r"^\[(\d+)\] (.*)$", line.strip())
        if not m:
            continue
        mid = _match_card_by_text(m.group(2).strip())
        if mid:
            mapping[int(m.group(1))] = mid
    return mapping


def parse_verdict(call_type: str, response: str):
    if call_type in ("single_judge", "subq_judge"):
        m = re.search(r"\{[\s\S]*?\}", response or "")
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
            return d.get("answerable") if isinstance(d, dict) else None
        except Exception:
            return None
    if call_type in ("batch_judge", "decompose"):
        m = re.search(r"\[[\s\S]*?\]", response or "")
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return response[:200]


async def logged_gate(**kwargs):
    msgs = kwargs.get("messages") or []
    system = next((str(m.get("content", "")) for m in msgs if m.get("role") == "system"), "")
    user = next((str(m.get("content", "")) for m in msgs if m.get("role") == "user"), "")
    call_type = classify_gate_call(system, user)
    entry: dict = {"call_type": call_type, "latency_ms": None}
    resp_str = ""
    t0 = time.perf_counter()
    try:
        resp_str = str(await real_gate(**kwargs))
    except Exception as exc:
        entry["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        raise
    finally:
        entry["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        if call_type in ("single_judge", "subq_judge"):
            entry["card"] = (match_card_from_user(user) or "")[:8] or None
            entry["verdict"] = parse_verdict(call_type, resp_str)
        elif call_type == "batch_judge":
            pool = match_batch_pool(user)
            approved = parse_verdict(call_type, resp_str)
            entry["pool"] = {str(i): m[:8] for i, m in pool.items()}
            entry["approved_idx"] = approved if isinstance(approved, list) else None
            entry["approved_cards"] = [pool[i][:8] for i in (approved or [])
                                       if isinstance(i, int) and i in pool]
        elif call_type == "decompose":
            entry["subquestions"] = parse_verdict(call_type, resp_str)
        else:
            entry["response_head"] = resp_str[:300]
        gate_log.append(entry)
    return resp_str


async def ark_smoke() -> bool:
    try:
        t = await real_gate(messages=[{"role": "user", "content": "只回复两个字：正常"}],
                            model="glm-5.3-flash", llm_provider="ark-anthropic",
                            temperature=0.0, max_tokens=8)
        return bool(str(t).strip())
    except Exception as exc:
        print("ARK 冒烟失败：", type(exc).__name__, str(exc)[:200], flush=True)
        return False


# ---------- 断点归类 ----------

STAGE_RANK = {
    "below_threshold": 1, "dense_top10": 2, "keyword_top10": 2, "lexical_mismatch": 2,
    "below_rerank_threshold": 3, "year_gate": 4,
    "llm_gate": 5, "llm_gate_unjudged": 5,
    "top_k": 6, "over_budget": 6,
}


def classify_breakpoint(p8: str, dropped: list, ev: list, dense: dict) -> dict:
    """缺失证据卡的断点：取该卡最深阶段的丢弃原因；无记录时按事件/稠密复算归类。"""
    mid = find_card(p8) or ""
    reasons = [(STAGE_RANK.get(r, 0), r) for r, m in dropped if m == mid or (not mid and m[:8] == p8)]
    if reasons:
        rank, reason = max(reasons)
        return {"stage": reason, "detail": f"dropped 记录（深度 {rank}）"}
    ev_names = [e.get("event", "") for e in ev]
    if "memory.combination_rejected" in ev_names:
        return {"stage": "combination_rejected", "detail": "整题被组合核验拒绝，passing 清空"}
    if "memory.judge_fail_closed" in ev_names:
        return {"stage": "judge_fail_closed", "detail": "判定失败按关闭处理，passing 清空"}
    d = dense.get(mid) or dense.get(next((m for m in dense if m[:8] == p8), ""), {})
    if d.get("in_dense_top10"):
        return {"stage": "anomaly_in_fusion_no_record", "detail": "稠密复算在前10却无丢弃记录，需人工核对"}
    if d.get("cos_rank") is None:
        return {"stage": "not_fused", "detail": "稠密预候选50之外（关键词路读数以 dropped 为准，未见记录）"}
    if (d.get("dense_score") or 0) < DENSE_MIN:
        return {"stage": "not_fused", "detail": f"稠密分 {d.get('dense_score')} < 0.45，关键词路也无记录"}
    return {"stage": "not_fused", "detail": f"稠密余弦第 {d.get('cos_rank')} 名、未进前10，关键词路无记录"}


# ---------- 主流程 ----------

events: list[dict] = []

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})


def build_manager() -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL,
                                  url=os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333"),
                                  vector_size=1024),
        embeddings=OllamaEmbeddings(), scope=SCOPE, embedding_model=EMB_MODEL,
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=RERANK_MIN,
        year_gate=True, llm_gate=True, llm_gate_call=logged_gate, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )


async def main():
    if MERGE_QIDS and OUT.exists():
        out = json.loads(OUT.read_text(encoding="utf-8"))
        out.setdefault("config", {})["ran_at"] = datetime.now().isoformat()
        out["config"]["rerun_qids"] = MERGE_QIDS
        out.setdefault("results", {})
        print(f"合并模式：保留 {len(out['results'])} 题旧结果，补采 {len(QIDS)} 题", flush=True)
    else:
        out = {"config": {
            "collection": COLL, "scope": SCOPE, "embedding_model": EMB_MODEL,
            "rerank_min_score": RERANK_MIN, "top_k": 3, "token_budget": 2000,
            "year_gate": True, "llm_gate": True, "judge_fail_closed": True,
            "multifact_coverage": True, "combination_check": True,
            "selector_enabled": False, "partial_fallback": False, "pair_judge": False,
            "library_cards": len(RECORDS), "head": "4711f49", "ran_at": datetime.now().isoformat(),
        }, "results": {}}

    # 服务自检：重排器、Ollama 嵌入、云端 Qdrant、ARK 判定
    for i in range(3):
        if rerank_smoke():
            break
        time.sleep(5)
    else:
        print("重排器冒烟 3 次失败，中止", flush=True)
        return
    try:
        OllamaEmbeddings().embed_query("服务自检")
        colls = qc.get_collections().collections
        n_exp2 = qc.count(COLL, exact=True).count
    except Exception as exc:
        print("Ollama/Qdrant 自检失败：", type(exc).__name__, str(exc)[:200], flush=True)
        return
    if not await ark_smoke():
        print("ARK 判定不可用，中止（不把故障假象当能力缺口）", flush=True)
        return
    out["config"]["service_check"] = {
        "rerank": True, "ollama_embed": True,
        "qdrant_collections": len(colls), "expanded2_points": n_exp2, "ark": True,
    }
    print(f"服务自检通过：Qdrant {len(colls)} 集合 / expanded2 {n_exp2} 点", flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    for qi, qid in enumerate(QIDS, 1):
        item = v8[qid]
        query = item["q"]
        ev8 = [e[:8] for e in (item.get("evidence") or [])]
        after5_row = fail_rows.get(qid, {})
        row: dict = {"id": qid, "q": query, "evidence": ev8,
                     "after5_delivered": after5_row.get("delivered")}

        # 重排冒烟（每题前），连续失败跳过该题
        ok = False
        for _ in range(3):
            if rerank_smoke():
                ok = True
                break
            time.sleep(5)
        if not ok:
            row["service_ok"] = False
            out["results"][qid] = row
            OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[{qi}/{len(QIDS)}] {qid} 重排器冒烟失败，跳过", flush=True)
            continue

        # 真实产品召回（memory.error / 异常自动补跑至多 3 次，保留全部结果）；
        # 每题新建 manager → 全新 Qdrant 连接，不复用被重置的连接池
        attempts = []
        for attempt in range(3):
            manager = build_manager()
            events.clear()
            gate_log.clear()
            err = ""
            try:
                rec = await manager.recall(query)
                ev_names = [e.get("event", "") for e in events]
            except Exception as exc:
                rec, ev_names = None, []
                err = f"{type(exc).__name__}: {str(exc)[:200]}"
            attempt_row = {
                "delivered": [m[:8] for m in (rec.memory_ids or [])] if rec else [],
                "delivered_full": list(rec.memory_ids or []) if rec else [],
                "delivered_scores": [round(float(s), 3) for s in (rec.scores or [])] if rec else [],
                "dropped": [[r, m] for r, m in (rec.dropped or [])] if rec else [],
                "gaps": list(rec.gaps or []) if rec else [],
                "events": [dict(e) for e in events],
                "gate_calls": [dict(g) for g in gate_log],
                "error": err,
            }
            attempts.append(attempt_row)
            has_error = err or "memory.error" in ev_names
            print(f"[{qi}/{len(QIDS)}] {qid} attempt{attempt + 1} "
                  f"delivered={attempt_row['delivered']} err={err[:60]} "
                  f"yg={sum(1 for r, _m in attempt_row['dropped'] if r == 'year_gate')}", flush=True)
            if "429" in err:
                print("429 限流，立即停止（保留现场）", flush=True)
                row["aborted_429"] = True
                row["attempts"] = attempts
                out["results"][qid] = row
                OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
                return
            if not has_error:
                break
        row["attempts"] = attempts
        final = attempts[-1]
        row["delivered"] = final["delivered"]
        row["dropped"] = final["dropped"]
        row["events"] = final["events"]
        row["matches_after5"] = set(final["delivered"]) == set(after5_row.get("delivered") or [])

        # ---- 逐卡独立复核（证据卡 + 交付卡）----
        now = datetime.now(timezone.utc)
        try:
            qv = OllamaEmbeddings().embed_query(query)
            dense = dense_replication(qv, now)
        except Exception as exc:
            dense = {}
            row["dense_replication_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        check_mids = []
        for p8 in ev8:
            mid = find_card(p8)
            if mid and mid not in check_mids:
                check_mids.append(mid)
        for m in final["delivered_full"]:
            if m not in check_mids:
                check_mids.append(m)
        try:
            rr = rerank_scores(query, check_mids)
        except Exception as exc:
            rr = {}
            row["rerank_check_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"

        cards: dict = {}
        for p8 in dict.fromkeys([*ev8, *final["delivered"]]):
            mid = find_card(p8)
            if not mid:
                cards[p8] = {"role": None, "found_in_library": False}
                continue
            d = dense.get(mid, {})
            r8 = mid[:8]
            verdicts = []
            for g in final["gate_calls"]:
                if g.get("card") == r8 and "verdict" in g:
                    verdicts.append({"type": g["call_type"], "verdict": g.get("verdict")})
                for c8 in g.get("approved_cards") or []:
                    if c8 == r8:
                        verdicts.append({"type": g["call_type"], "verdict": "batch_approved"})
            qy = _extract_years(query)
            rec_years = _extract_years(f"{RECORDS[mid]['query']} {RECORDS[mid]['summary']}")
            conflict = bool(_year_conflict(qy, SimpleNamespace(query=RECORDS[mid]["query"],
                                                               summary=RECORDS[mid]["summary"])))
            cards[p8] = {
                "role": "evidence" if p8 in ev8 else "delivered_extra",
                "delivered": p8 in final["delivered"],
                "drop_reasons": [r for r, m in final["dropped"] if m == mid],
                "dense": d,
                "rerank_score": rr.get(r8),
                "rerank_pass": (rr.get(r8) is not None and rr[r8] >= RERANK_MIN),
                "year": {"query_years": sorted(qy), "record_years": sorted(rec_years),
                         "conflict": conflict,
                         "prior_reference": _looks_prior_reference(query)},
                "judge_calls": verdicts,
            }
        row["cards"] = cards

        # ---- 断点归类：每张缺失证据卡 ----
        breakpoints = {}
        for p8 in ev8:
            if cards.get(p8, {}).get("delivered"):
                breakpoints[p8] = {"stage": "delivered", "detail": ""}
                continue
            breakpoints[p8] = classify_breakpoint(p8, final["dropped"], final["events"], dense)
        row["breakpoints"] = breakpoints
        out["results"][qid] = row
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        missing = [p8 for p8 in ev8 if p8 not in final["delivered"]]
        bp_text = ", ".join(f"{k}:{v['stage']}" for k, v in breakpoints.items() if v["stage"] != "delivered")
        print(f"    缺失={missing} 断点={{{bp_text}}}", flush=True)

    # ---- 汇总：机制归类计数 ----
    stage_counter: Counter = Counter()
    missing_total = 0
    for qid in out["results"]:
        row = out["results"][qid]
        for p8, bp in (row.get("breakpoints") or {}).items():
            if bp["stage"] != "delivered":
                stage_counter[bp["stage"]] += 1
                missing_total += 1
    out["summary"] = {
        "n_questions": len(out["results"]),
        "missing_evidence_cards": missing_total,
        "breakpoint_counts": dict(stage_counter),
        "matches_after5": {qid: out["results"][qid].get("matches_after5") for qid in out["results"]},
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("机制归类计数：", json.dumps(dict(stage_counter), ensure_ascii=False), flush=True)
    print("FUNNEL DONE", flush=True)


asyncio.run(main())
