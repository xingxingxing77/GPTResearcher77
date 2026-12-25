"""D4：BM25 手算、RRF 融合与重排客户端契约测试。"""

from __future__ import annotations

import json
import math

import httpx
import pytest

from gpt_researcher.memory.bm25_scorer import BM25Index, bm25_query_terms
from gpt_researcher.memory.rank_fusion import rrf_fuse
from gpt_researcher.memory.lexical_profile import LexicalData
from gpt_researcher.memory.rerank_client import RerankClient, RerankInvalidError


# ---------- BM25 手算（冻结公式） ----------


def _lex(freqs: dict[str, int], length: int) -> LexicalData:
    return LexicalData(
        profile_id="p1", term_frequencies=freqs, document_length=length
    )


def test_bm25_hand_computed_scores():
    """两文档小库手算：N=2、avgdl=2.5、k1=1.2、b=0.75、正值 IDF。"""
    docs = {
        "A": _lex({"电动车": 2, "销量": 1}, 3),
        "B": _lex({"电动车": 1, "天气": 1}, 2),
    }
    index = BM25Index(docs)
    scores = index.scores("电动车 销量")

    idf_ev = math.log(1.0 + (2 - 2 + 0.5) / (2 + 0.5))  # ln(1.2)
    idf_sales = math.log(1.0 + (2 - 1 + 0.5) / (1 + 0.5))  # ln(2)
    expected_a = (
        idf_ev * 2 * 2.2 / (2 + 1.2 * (1 - 0.75 + 0.75 * 3 / 2.5))
        + idf_sales * 1 * 2.2 / (1 + 1.2 * (1 - 0.75 + 0.75 * 3 / 2.5))
    )
    expected_b = idf_ev * 1 * 2.2 / (1 + 1.2 * (1 - 0.75 + 0.75 * 2 / 2.5))

    assert scores["A"] == pytest.approx(expected_a)
    assert scores["B"] == pytest.approx(expected_b)
    assert scores["A"] > scores["B"]


def test_bm25_zero_match_and_empty_vocab():
    index = BM25Index({"A": _lex({"电动车": 1}, 1)})
    assert index.scores("天气 预报") == {}
    assert BM25Index({}).scores("电动车") == {}
    # 空词项文档不参与统计
    empty_only = BM25Index({"A": _lex({}, 0)})
    assert empty_only.scores("电动车") == {}
    assert empty_only.doc_count == 0


def test_bm25_query_terms_dedupe():
    assert bm25_query_terms("电动车 电动车 销量") == ["电动车", "销量"]


# ---------- RRF ----------


def test_rrf_overlap_counts_both_paths():
    fused = rrf_fuse(["a", "b"], ["a", "c"], k=20)
    scores = {item.memory_id: item.rrf_score for item in fused}
    assert scores["a"] == pytest.approx(2.0 / 21)  # 两路各第 1 名
    assert scores["b"] == pytest.approx(1.0 / 22)  # 稠密第 2 名
    assert scores["c"] == pytest.approx(1.0 / 22)  # 关键词第 2 名
    # b 与 c 同分：稠密名次（2）优先于缺席（视为无穷大）
    assert [item.memory_id for item in fused] == ["a", "b", "c"]


def test_rrf_absent_path_contributes_zero():
    fused = rrf_fuse(["a"], [], k=20)
    assert len(fused) == 1
    assert fused[0].rrf_score == pytest.approx(1.0 / 21)
    assert fused[0].keyword_rank is None


def test_rrf_stable_tie_breaking():
    # 对称构成导致分数相同：稠密名次优先破并列
    fused = rrf_fuse(["a", "b"], ["b", "a"], k=20)
    assert [item.memory_id for item in fused] == ["a", "b"]

    # 稠密缺席者排在有稠密名次者之后
    fused = rrf_fuse(["a"], ["b"], k=20)
    assert [item.memory_id for item in fused] == ["a", "b"]

    # 同分且两路名次一致：稠密名次优先（规则第一位），创建时间与编号是后续兜底
    fused = rrf_fuse(["y", "x"], ["x", "y"], k=20)
    assert [item.memory_id for item in fused] == ["y", "x"]


# ---------- 重排客户端契约 ----------


def _client(handler) -> RerankClient:
    return RerankClient(
        base_url="http://rerank.test",
        transport=httpx.MockTransport(handler),
    )


def _valid_body(ids: list[str]) -> dict:
    return {
        "model_revision": "bge-reranker-v2-m3@test",
        "scores": [{"id": memory_id, "score": 0.5} for memory_id in ids],
    }


@pytest.mark.asyncio
async def test_rerank_returns_scores_for_same_ids():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["query"] == "q"
        return httpx.Response(200, json=_valid_body(["a", "b"]))

    outcome = await _client(handler).rerank("q", [("a", "文本a"), ("b", "文本b")])
    assert outcome.scores == {"a": 0.5, "b": 0.5}
    assert outcome.model_revision == "bge-reranker-v2-m3@test"


@pytest.mark.asyncio
async def test_rerank_missing_or_extra_ids_are_invalid():
    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_body(["a"]))

    def extra(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_valid_body(["a", "b", "c"]))

    with pytest.raises(RerankInvalidError):
        await _client(missing).rerank("q", [("a", "x"), ("b", "y")])
    with pytest.raises(RerankInvalidError):
        await _client(extra).rerank("q", [("a", "x"), ("b", "y")])


@pytest.mark.asyncio
async def test_rerank_duplicate_ids_in_response_are_invalid():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model_revision": "m",
                "scores": [
                    {"id": "a", "score": 0.1},
                    {"id": "a", "score": 0.2},
                ],
            },
        )

    with pytest.raises(RerankInvalidError):
        await _client(handler).rerank("q", [("a", "x")])


@pytest.mark.asyncio
async def test_rerank_non_finite_score_is_invalid():
    def handler(request: httpx.Request) -> httpx.Response:
        raw = json.dumps(
            {
                "model_revision": "m",
                "scores": [{"id": "a", "score": float("nan")}],
            }
        )
        return httpx.Response(200, content=raw, headers={"content-type": "application/json"})

    with pytest.raises(RerankInvalidError):
        await _client(handler).rerank("q", [("a", "x")])


@pytest.mark.asyncio
async def test_rerank_missing_revision_is_invalid():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"scores": [{"id": "a", "score": 0.5}]})

    with pytest.raises(RerankInvalidError):
        await _client(handler).rerank("q", [("a", "x")])


@pytest.mark.asyncio
async def test_rerank_http_error_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "not ready"})

    with pytest.raises(RerankInvalidError):
        await _client(handler).rerank("q", [("a", "x")])


@pytest.mark.asyncio
async def test_rerank_input_validation():
    client = _client(lambda request: httpx.Response(200, json=_valid_body(["a"])))
    with pytest.raises(RerankInvalidError):
        await client.rerank("q", [])
    with pytest.raises(RerankInvalidError):
        await client.rerank("q", [("a", "x"), ("a", "y")])
    with pytest.raises(RerankInvalidError):
        await client.rerank("q", [(f"m{i:02d}", "x") for i in range(21)])
    with pytest.raises(RerankInvalidError):
        await client.rerank("   ", [("a", "x")])
