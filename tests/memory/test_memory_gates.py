"""D6 补强：门控级年份规则与 LLM 可答性判定测试。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager, _looks_prior_reference
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.memory_models import EpisodicMemoryRecord
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

NOW = datetime.now(timezone.utc)

GATE_CFG = SimpleNamespace(
    fast_llm_model="fake-model",
    fast_llm_provider="fake-provider",
    llm_kwargs={},
)


class FakeRerank:
    def __init__(self, default_score=1.0):
        self.default_score = default_score
        self.calls = 0

    async def rerank(self, query, candidates):
        self.calls += 1
        return SimpleNamespace(
            scores={mid: self.default_score for mid, _ in candidates},
            model_revision="fake@test",
        )


class FakeEmbeddings:
    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


@pytest.fixture()
def store() -> QdrantEpisodicStore:
    return QdrantEpisodicStore(
        collection_name="test_gates", vector_size=3, client=QdrantClient(":memory:")
    )


def make_record(memory_id: str, query: str, summary: str) -> EpisodicMemoryRecord:
    return EpisodicMemoryRecord(
        id=memory_id, scope="default", query=query, summary=summary,
        source_urls=[f"https://example.com/{memory_id}"], embedding=[1.0, 0.0, 0.0],
        embedding_model="ollama:bge-m3", embedding_dim=3, run_id=f"r-{memory_id}",
        summary_hash=f"h-{memory_id}", created_at=NOW,
    )


def seed(store: QdrantEpisodicStore, *records: EpisodicMemoryRecord) -> None:
    for r in records:
        store.upsert(r, build_lexical_data(r.query, r.summary))


def make_manager(
    store,
    year_gate=False,
    llm_gate=False,
    judge=None,
    multifact_coverage=False,
    combination_check=False,
    judge_fail_closed=False,
) -> EpisodicMemoryManager:
    return EpisodicMemoryManager(
        store=store,
        embeddings=FakeEmbeddings(),
        scope="default",
        embedding_model="ollama:bge-m3",
        rerank=FakeRerank(),
        rerank_min_score=0.0,
        year_gate=year_gate,
        llm_gate=llm_gate,
        llm_gate_call=judge,
        gate_cfg=GATE_CFG,
        multifact_coverage=multifact_coverage,
        combination_check=combination_check,
        judge_fail_closed=judge_fail_closed,
        gate_mode="batch",
    )


@pytest.mark.asyncio
async def test_year_gate_drops_disjoint_year(store):
    seed(
        store,
        make_record("m1", "2025年诺贝尔物理学奖得主", "2025年诺奖授予宏观量子隧穿研究"),
        make_record("m2", "2024年机器学习诺奖", "2024年诺奖授予机器学习基础研究"),
    )

    result = await make_manager(store, year_gate=True).recall("2026年诺贝尔物理学奖热门人选")

    assert result.documents == []
    assert ("year_gate", "m1") in result.dropped
    assert ("year_gate", "m2") in result.dropped


@pytest.mark.asyncio
async def test_year_gate_keeps_matching_and_unyeared_queries(store):
    seed(store, make_record("m1", "2025年诺奖", "2025年诺奖授予宏观量子隧穿研究"))

    result = await make_manager(store, year_gate=True).recall("2025年诺奖成果是什么")
    assert result.memory_ids == ["m1"]

    # 查询无年份 → 不启用年份门控
    result = await make_manager(store, year_gate=True).recall("量子隧穿研究是什么")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_year_gate_cross_year_query_passes_if_any_year_matches(store):
    seed(store, make_record("m1", "2025年销量", "2025年销量2000万辆"))

    result = await make_manager(store, year_gate=True).recall("2024年与2025年销量对比")
    assert result.memory_ids == ["m1"]


def test_looks_prior_reference_only_for_explicit_past_reference():
    assert _looks_prior_reference("上次报告里白银价格是多少")
    assert _looks_prior_reference("沿用上次的假设，给 2027 年做建议")
    assert not _looks_prior_reference("2026年诺贝尔物理学奖热门人选")


@pytest.mark.asyncio
async def test_year_gate_bypasses_explicit_prior_reference(store):
    seed(
        store,
        make_record("m1", "2025年诺贝尔物理学奖得主", "2025年诺奖授予宏观量子隧穿研究"),
        make_record("m2", "2024年机器学习诺奖", "2024年诺奖授予机器学习基础研究"),
    )

    result = await make_manager(store, year_gate=True).recall(
        "上次报告里 2026 年诺贝尔物理学奖热门人选是什么"
    )

    assert ("year_gate", "m1") not in result.dropped
    assert ("year_gate", "m2") not in result.dropped


@pytest.mark.asyncio
async def test_year_gate_disabled_by_default(store):
    seed(store, make_record("m1", "2025年诺奖", "2025年诺奖授予宏观量子隧穿研究"))

    result = await make_manager(store).recall("2026年诺贝尔物理学奖热门人选")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_llm_gate_drops_rejected_candidates(store):
    seed(
        store,
        make_record("m1", "新型储能装机", "新型储能累计装机规模与锂电占比"),
        make_record("m2", "可再生能源装机", "可再生能源装机容量与发电占比统计"),
    )

    async def judge(**kwargs):
        # 按内容判定：拒绝含"储能"的候选（与送入顺序无关）
        import re

        text = kwargs["messages"][1]["content"]
        total = len(re.findall(r"^\[\d+\]", text, re.M))
        approved = []
        for i in range(total):
            block = re.search(rf"^\[{i}\] (.+)$", text, re.M).group(1)
            if "储能" not in block:
                approved.append(i)
        return "[" + ",".join(str(i) for i in approved) + "]"

    result = await make_manager(store, llm_gate=True, judge=judge).recall("可再生能源装机容量")

    assert result.memory_ids == ["m2"]
    assert ("llm_gate", "m1") in result.dropped


@pytest.mark.asyncio
async def test_llm_gate_fail_open_on_error_and_bad_json(store):
    seed(store, make_record("m1", "储能", "新型储能装机规模"))

    async def boom(**kwargs):
        raise RuntimeError("llm down")

    result = await make_manager(store, llm_gate=True, judge=boom).recall("储能")
    assert result.memory_ids == ["m1"]

    async def bad_json(**kwargs):
        return "not json"

    result = await make_manager(store, llm_gate=True, judge=bad_json).recall("储能")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_llm_gate_fail_closed_on_timeout(store, monkeypatch):
    """plan/31：判定超时（非解析失败）→ fail-closed 空返回。"""
    import asyncio

    from gpt_researcher.memory import episodic_memory as episodic

    seed(store, make_record("m1", "储能", "新型储能装机规模"))

    async def slow(**kwargs):
        await asyncio.sleep(0.2)
        return "[0]"

    monkeypatch.setattr(episodic, "LLM_GATE_TIMEOUT_SECONDS", 0.01)
    result = await make_manager(
        store, llm_gate=True, judge=slow, judge_fail_closed=True
    ).recall("储能")
    assert result.memory_ids == []


@pytest.mark.asyncio
async def test_llm_gate_fail_closed_on_exception_keeps_parse_fail_open(store):
    """plan/31：接口异常/超时 → 空返回；解析失败仍 fail-open。"""
    seed(store, make_record("m1", "储能", "新型储能装机规模"))

    async def boom(**kwargs):
        raise RuntimeError("llm down")

    result = await make_manager(
        store, llm_gate=True, judge=boom, judge_fail_closed=True
    ).recall("储能")
    assert result.memory_ids == []

    async def bad_json(**kwargs):
        return "not json"

    result = await make_manager(
        store, llm_gate=True, judge=bad_json, judge_fail_closed=True
    ).recall("储能")
    assert result.memory_ids == ["m1"]

    async def out_of_range(**kwargs):
        return "[5]"

    result = await make_manager(store, llm_gate=True, judge=out_of_range).recall("储能")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_llm_gate_disabled_by_default(store):
    seed(store, make_record("m1", "储能", "新型储能装机规模"))

    async def reject_all(**kwargs):
        return "[]"

    result = await make_manager(store, judge=reject_all).recall("储能")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_gates_run_before_top_k(store):
    for i in range(1, 7):
        seed(store, make_record(f"m{i}", f"储能{i}", f"新型储能装机规模{i}"))

    async def judge(**kwargs):
        # 全部通过（按送入数量原样批准）
        import re

        text = kwargs["messages"][1]["content"]
        total = len(re.findall(r"^\[\d+\]", text, re.M))
        return "[" + ",".join(str(i) for i in range(total)) + "]"

    result = await make_manager(store, llm_gate=True, judge=judge).recall("储能")
    assert len(result.documents) == 5
    top_k_drops = [mid for reason, mid in result.dropped if reason == "top_k"]
    assert len(top_k_drops) == 1


@pytest.mark.asyncio
async def test_multifact_coverage_adds_second_evidence(store):
    seed(
        store,
        make_record("m1", "日本核电占比", "2040 年核电占比约两成"),
        make_record("m2", "中国风光装机", "2025 年风光合计并网 18.4 亿千瓦、占比 47.3%"),
    )

    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if "选出最多 3 条" in text:
            return '{"selected": ["m1", "m2"]}'
        return "[0, 1]"

    result = await make_manager(
        store, llm_gate=True, judge=gate, multifact_coverage=True
    ).recall("日本 2040 年核电占比多少？中国 2025 年风光合计并网多少、占比多少？")
    assert set(result.memory_ids) == {"m1", "m2"}


@pytest.mark.asyncio
async def test_multifact_coverage_cannot_override_judge_rejection(store):
    """plan/42：判定明确拒绝的卡不许被覆盖加回（80 无关题误召回根因）。"""
    seed(
        store,
        make_record("m1", "日本核电占比", "2040 年核电占比约两成"),
        make_record("m2", "中国风光装机", "2025 年风光合计并网 18.4 亿千瓦、占比 47.3%"),
    )

    async def gate(**kwargs):
        import re

        text = kwargs["messages"][1]["content"]
        if "选出最多 3 条" in text:
            return '{"selected": ["m1", "m2"]}'
        idx = 0
        for line in str(text).splitlines():
            m = re.match(r"\[(\d+)\] (.*)", line)
            if m and "2040 年核电占比" in m.group(2):
                idx = int(m.group(1))
        return f"[{idx}]"  # 只放行 m1；m2 被判定拒绝

    result = await make_manager(
        store, llm_gate=True, judge=gate, multifact_coverage=True
    ).recall("日本 2040 年核电占比多少？中国 2025 年风光合计并网多少、占比多少？")
    assert result.memory_ids == ["m1"]


@pytest.mark.asyncio
async def test_combination_check_rejects_one_leg(store):
    seed(
        store,
        make_record("m1", "全国碳市场", "钢铁水泥铝冶炼纳入碳市场"),
        make_record("m2", "核电", "核电机组装机与发电量统计"),
    )

    async def gate(**kwargs):
        text = kwargs["messages"][1]["content"]
        if "交叉结论" in text:
            return '{"relationship": true, "coverage": "none"}'
        return "[0]"

    result = await make_manager(
        store, llm_gate=True, judge=gate, combination_check=True
    ).recall("核电站需不需要像燃煤电厂那样购买碳配额？")
    assert result.memory_ids == []
