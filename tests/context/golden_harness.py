"""对拍夹具装置（P0）：以确定性 mock 驱动真实上下文代码路径，录制/比对 golden 输出。

用法：
    录制：GPT_RECORD_GOLDEN=1 python -m pytest tests/context/test_golden_parity.py
    比对：python -m pytest tests/context/test_golden_parity.py   （常态）

确定性保证：
- 所有 LLM 调用（子查询规划 / curator）patch 为固定返回；
- 检索器 / 抓取器 / 向量库 / 嵌入均为确定性假实现；
- random.seed 固定（researcher._search_relevant_source_urls 会 shuffle URL）。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
from dataclasses import asdict, is_dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.documents import Document

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "context_golden"
RANDOM_SEED = 20261101

ORIGINAL_QUERY = "上下文管理重构的验收方法有哪些？"
SUB_QUERIES = ["子查询A：对拍夹具设计", "子查询B：契约测试实践"]
# 计划 111：两个子查询搜到同一个链接（shared_url 场景）
SHARED_URL = "https://docs.example.com/shared-1"

# 与 FakeRetriever.results_per_query 键保持一致
RETRIEVER_RESULTS_PER_QUERY: dict[str, list[dict[str, str]]] = {
    SUB_QUERIES[0]: [
        {"href": "https://docs.example.com/golden-1", "title": "对拍夹具设计指南"},
        {"href": "https://docs.example.com/golden-2", "title": "确定性测试要点"},
    ],
    SUB_QUERIES[1]: [
        {"href": "https://docs.example.com/golden-3", "title": "契约测试实践"},
    ],
    ORIGINAL_QUERY: [
        {"href": "https://docs.example.com/golden-4", "title": "总览：上下文重构"},
    ],
}

# 每个 URL 对应的确定性正文（慢路径总长 > 8000 字符以触发嵌入过滤）
_CHINESE_SENTENCE = "上下文装配的每一步都必须可回放、可对账、可回滚，这是重构期间的唯一纪律。"
_ENGLISH_SENTENCE = "Context assembly must be replayable, auditable and reversible at every step."


def _doc_text(url: str, length: int) -> str:
    parts: list[str] = [f"正文来源 {url}。"]
    i = 0
    while sum(len(p) for p in parts) < length:
        sentence = _CHINESE_SENTENCE if i % 2 == 0 else _ENGLISH_SENTENCE
        parts.append(f"第{i:04d}段：{sentence}")
        i += 1
    return "".join(parts)[:length]


SCRAPED_CONTENT_PER_URL: dict[str, dict[str, str]] = {
    url: {
        "url": url,
        "title": title,
        "raw_content": _doc_text(url, 3000),
    }
    for url, title in {
        "https://docs.example.com/golden-1": "对拍夹具设计指南",
        "https://docs.example.com/golden-2": "确定性测试要点",
        "https://docs.example.com/golden-3": "契约测试实践",
        "https://docs.example.com/golden-4": "总览：上下文重构",
        SHARED_URL: "共用资料：对拍夹具与契约测试",
    }.items()
}

SHORT_SCRAPED_CONTENT_PER_URL: dict[str, dict[str, str]] = {
    url: {**entry, "raw_content": _doc_text(url, 600)}
    for url, entry in SCRAPED_CONTENT_PER_URL.items()
}

WRITTEN_SECTIONS = [
    {
        "section_title": "第一章 对拍夹具",
        "written_content": _doc_text("written://section-1", 2500),
    },
    {
        "section_title": "第二章 契约测试",
        "written_content": _doc_text("written://section-2", 2500),
    },
]

CURATED_LLM_RESPONSE = json.dumps(
    [
        {
            "Title": "精选：对拍夹具设计指南",
            "Content": SCRAPED_CONTENT_PER_URL["https://docs.example.com/golden-1"]["raw_content"][:500],
            "Source": "https://docs.example.com/golden-1",
        },
        {
            "Title": "精选：契约测试实践",
            "Content": SCRAPED_CONTENT_PER_URL["https://docs.example.com/golden-3"]["raw_content"][:500],
            "Source": "https://docs.example.com/golden-3",
        },
    ],
    ensure_ascii=False,
)


from langchain_core.embeddings import Embeddings as _LangChainEmbeddings


class FakeEmbeddings(_LangChainEmbeddings):
    """确定性假嵌入：偶数哈希 → 基向量 e1（与查询同向，必过阈值），奇数 → e2（必被过滤）。

    继承 LangChain Embeddings 基类以满足 EmbeddingsFilter 的 pydantic 实例校验。
    loop 场景可用类属性 overrides 按文本片段指定向量（默认空，不影响旧对拍）。
    """

    _DIM = 8
    overrides: dict[str, list[float]] = {}

    def _vec(self, text: str) -> list[float]:
        for key, vec in type(self).overrides.items():
            if key and key in text:
                return list(vec)
        digest = hashlib.md5(text.encode("utf-8")).digest()
        base = digest[0] % 2  # 0 → 与查询同向；1 → 正交
        v = [0.0] * self._DIM
        v[base * 3] = 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_query(self, text: str) -> list[float]:
        return self._vec("query-anchor")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self.embed_query(text)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_documents(texts)


class FakeMemory:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def get_embeddings(self) -> FakeEmbeddings:
        return FakeEmbeddings()


class FakeRetriever:
    """确定性检索器：按查询返回固定结果（仅 href/title，强制走 browse_urls 抓取分支）。

    loop 场景可设置 outcome_for_query：值为 ok / empty / failed，或按调用次序的列表；
    failed 时设置 last_error（并带 error_signal=True，模拟能报失败的自定义检索器）。
    """

    results_per_query: dict[str, list[dict[str, str]]] = RETRIEVER_RESULTS_PER_QUERY
    scraped: dict[str, dict[str, str]] = SCRAPED_CONTENT_PER_URL
    outcome_for_query: dict[str, Any] = {}
    calls_per_query: dict[str, int] = {}
    error_signal = False

    def __init__(self, query: str, query_domains: list[str] | None = None, **kwargs: Any) -> None:
        self.query = query
        self.query_domains = query_domains or []
        self.last_error: dict[str, Any] | None = None
        self.last_outcome: str | None = None

    def search(self, max_results: int | None = None) -> list[dict[str, str]]:
        cls = type(self)
        count = cls.calls_per_query.get(self.query, 0) + 1
        cls.calls_per_query[self.query] = count
        outcome = cls.outcome_for_query.get(self.query, "ok")
        if isinstance(outcome, (list, tuple)):
            outcome = outcome[min(count - 1, len(outcome) - 1)] if outcome else "ok"
        if outcome == "failed":
            self.last_error = {"type": "RuntimeError", "message": "模拟检索失败", "status": 500}
            self.last_outcome = "failed"
            return []
        self.last_error = None
        if outcome == "empty":
            self.last_outcome = "empty"
            return []
        hits = [dict(item) for item in cls.results_per_query.get(self.query, [])]
        # 旧 context_golden 的 FakeRetriever 不声明结局信号；对夹具外查询显式给
        # not_configured，保持旧 golden（不触发补查）。loop 场景的 LoopFakeRetriever
        # error_signal=True，按“确实没有”给 empty。
        if hits:
            self.last_outcome = "ok"
        else:
            self.last_outcome = "empty" if cls.error_signal else "not_configured"
        return hits



class LoopFakeRetriever(FakeRetriever):
    """loop 场景用：声明能报失败信号（error_signal=True），不改变旧对拍里 FakeRetriever 的行为。"""

    error_signal = True


class FakeVectorStore:
    def __init__(self, docs: list[Document]) -> None:
        self.docs = docs

    async def asimilarity_search(self, query: str, k: int, filter: dict | None = None) -> list[Document]:
        return list(self.docs[:k])


VECTORSTORE_DOCS = [
    Document(
        page_content=_doc_text("vectorstore://chunk-1", 1200),
        metadata={"source": "https://kb.example.com/doc-1", "title": "知识库文档一"},
    ),
    Document(
        page_content=_doc_text("vectorstore://chunk-2", 1200),
        metadata={"source": "https://kb.example.com/doc-2", "title": "知识库文档二"},
    ),
]


def build_web_researcher(
    monkeypatch: pytest.MonkeyPatch,
    *,
    short_content: bool = False,
    websocket: Any = None,
    verbose: bool = False,
    session_reuse: dict | None = None,
    agent: str | None = "研究员",
    role: str | None = "上下文重构评审员",
):
    """构造走完整 web 研究路径的 GPTResearcher，所有外部交互均为确定性假实现。"""
    from gpt_researcher import GPTResearcher

    scraped = SHORT_SCRAPED_CONTENT_PER_URL if short_content else SCRAPED_CONTENT_PER_URL

    async def fake_plan_research_outline(*args: Any, **kwargs: Any) -> list[str]:
        return list(SUB_QUERIES)

    async def fake_browse_urls(urls: list[str]) -> list[dict[str, str]]:
        return [dict(scraped[url]) for url in urls if url in scraped]

    monkeypatch.setattr("gpt_researcher.agent.Memory", FakeMemory)
    monkeypatch.setattr(
        "gpt_researcher.stages.research_conductor.plan_research_outline", fake_plan_research_outline
    )
    researcher = GPTResearcher(
        query=ORIGINAL_QUERY,
        report_type="research_report",
        report_source="web",
        agent=agent,
        role=role,
        websocket=websocket,
        verbose=verbose,
        session_reuse=session_reuse,
    )
    researcher.retrievers = [FakeRetriever]
    monkeypatch.setattr(researcher.scraper_manager, "browse_urls", fake_browse_urls)
    # 2026-12-27：对拍夹具不连本机重排服务；证据相关度排行回退原序（不改变上下文）。
    # 重排排序与剔除行为由 tests/context/test_evidence_relevance.py 单独测试。
    monkeypatch.setenv("EVIDENCE_RELEVANCE", "off")
    return researcher


def build_vectorstore_researcher(monkeypatch: pytest.MonkeyPatch):
    from gpt_researcher import GPTResearcher
    from gpt_researcher.vector_store import VectorStoreWrapper

    async def fake_plan_research_outline(*args: Any, **kwargs: Any) -> list[str]:
        return list(SUB_QUERIES)

    monkeypatch.setattr("gpt_researcher.agent.Memory", FakeMemory)
    monkeypatch.setattr(
        "gpt_researcher.stages.research_conductor.plan_research_outline", fake_plan_research_outline
    )
    researcher = GPTResearcher(
        query=ORIGINAL_QUERY,
        report_type="research_report",
        report_source="langchain_vector_store",
        agent="研究员",
        role="上下文重构评审员",
        websocket=None,
        verbose=False,
        vector_store=FakeVectorStore(VECTORSTORE_DOCS),
    )
    researcher.vector_store = VectorStoreWrapper(FakeVectorStore(VECTORSTORE_DOCS))
    monkeypatch.setenv("EVIDENCE_RELEVANCE", "off")
    return researcher


def record_or_compare(
    name: str,
    value: Any,
    *,
    mode: str = "parity",
    fixtures_dir: Path = FIXTURE_DIR,
) -> None:
    """录制或比对 golden。mode="doc" 的夹具仅作旧行为存档（见计划 §0/M2）。

    loop 场景传 fixtures_dir=LOOP_FIXTURE_DIR，避免覆盖已有 context_golden。
    """
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    path = fixtures_dir / f"{name}.json"
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False)
    if os.environ.get("GPT_RECORD_GOLDEN") == "1":
        path.write_text(payload + "\n", encoding="utf-8")
        if fixtures_dir == FIXTURE_DIR:
            pytest.skip(f"已录制 golden：{name}")
        return
    if mode == "doc":
        pytest.skip(f"存档型 golden（{name}）不参与常态比对")
    if not path.exists():
        pytest.fail(f"缺少 golden 夹具：{path}（请用 GPT_RECORD_GOLDEN=1 录制）")
    expected = path.read_text(encoding="utf-8")
    assert payload + "\n" == expected, f"golden 不一致：{name}"


# ============================================================================
# 计划 106：循环对拍（loop_golden）用的夹具与快照
# ============================================================================

LOOP_FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "loop_golden"

# 假模型返回的固定方面与固定报告（与真实考卷无关，只用于让流程走通、可逐字节比对）
LOOP_FACETS = ["对拍夹具设计", "契约测试实践"]
LOOP_REPORT_QUOTE = "对拍夹具设计与契约测试实践都已在固定报告正文中说明。"
LOOP_REPORT_TEXT = LOOP_REPORT_QUOTE + "\n\n补充说明：无。"
LOOP_REWRITE_RESPONSE = '["改写查询甲"]'
LOOP_ACTIVE_SCENARIO = ""
LOOP_ANSWER_CHECK_CALLS: dict[str, int] = {}


class FakeWebSocket:
    """捕获前端消息的假套接字。"""

    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.payloads.append(payload)


class FakeEpisodicMemoryManager:
    """情景记忆管理器替身：recall 返回固定文档，write_run 记录入参。"""

    def __init__(self, documents: list[Any] | None = None, gaps: list[str] | None = None) -> None:
        self.documents = list(documents or [])
        self.gaps = list(gaps or [])
        self.writes: list[Any] = []
        self.queries: list[str] = []

    async def recall(self, query: str):
        self.queries.append(query)
        return SimpleNamespace(documents=list(self.documents), gaps=list(self.gaps))

    async def write_run(self, snapshot: Any) -> None:
        self.writes.append(snapshot)


def _extract_facets_from_prompt(text: str) -> list[str]:
    """从答案覆盖 / 资料缺口提示词里取出方面清单。"""
    marker = "方面清单（编号从 0 开始）："
    if marker not in text:
        return []
    tail = text.split(marker, 1)[1]
    for stop in ("\n报告正文：", "\n补充清单"):
        if stop in tail:
            tail = tail.split(stop, 1)[0]
            break
    facets: list[str] = []
    for line in tail.splitlines():
        line = line.strip()
        if not line:
            continue
        if len(line) > 2 and line[0].isdigit() and line[1:3] == ". ":
            facets.append(line[3:].strip())
    return facets


async def fake_get_chat_response(self, messages, stream, websocket=None, **kwargs):
    """替换 GenericLLMProvider.get_chat_response：按提示词开头返回固定文本。

    所有模型调用（规划覆盖、写报告、答案覆盖、资料缺口、信息位补齐、改写、选角色、
    子查询生成）都经过这里，不访问网络、不依赖密钥。
    """
    text = "\n".join(str(m.get("content", "")) for m in (messages or []))
    if "你是研究计划的覆盖检查器" in text:
        return json.dumps(
            {
                "facets": [{"text": text_item, "keywords": []} for text_item in LOOP_FACETS],
                "coverage": [
                    {"facet_index": i, "covered_by": [i + 1]} for i in range(len(LOOP_FACETS))
                ],
                "supplements": [],
            },
            ensure_ascii=False,
        )
    if "你是研究规划员" in text:
        return json.dumps(
            {
                "facets": [{"text": item, "keywords": []} for item in LOOP_FACETS],
                "sub_queries": list(SUB_QUERIES),
                "coverage": [
                    {"facet_index": i, "covered_by": [i + 1]}
                    for i in range(len(LOOP_FACETS))
                ],
            },
            ensure_ascii=False,
        )
    if "你是研究报告的答案覆盖检查器" in text:
        facets = _extract_facets_from_prompt(text)
        call_no = LOOP_ANSWER_CHECK_CALLS.get(LOOP_ACTIVE_SCENARIO, 0) + 1
        LOOP_ANSWER_CHECK_CALLS[LOOP_ACTIVE_SCENARIO] = call_no
        unanswered: set[int] = set()
        if call_no == 1:
            if LOOP_ACTIVE_SCENARIO == "answer_gap_rewrite":
                unanswered = {1}
            elif LOOP_ACTIVE_SCENARIO == "answer_gap_search":
                unanswered = {0}
        answers = []
        for i, facet in enumerate(facets):
            if i in unanswered:
                slots = [
                    {
                        "slot": facet,
                        "state": "unmet",
                        "quote": "",
                        "kind": "direct",
                        "confirmation_required": False,
                        "confirmation_quote": "",
                    }
                ]
            else:
                slots = [
                    {
                        "slot": facet,
                        "state": "met",
                        "quote": LOOP_REPORT_QUOTE,
                        "kind": "direct",
                        "confirmation_required": False,
                        "confirmation_quote": "",
                    }
                ]
            answers.append({"facet_index": i, "slots": slots})
        return json.dumps({"answers": answers}, ensure_ascii=False)
    if "你是研究报告的信息位补齐员" in text:
        return json.dumps({"answers": []}, ensure_ascii=False)
    if "你是研究报告的“资料缺口”抽取员" in text:
        facets = _extract_facets_from_prompt(text)
        return json.dumps(
            {"items": [{"facet_index": i, "report_absences": []} for i in range(len(facets))]},
            ensure_ascii=False,
        )
    if "请把下面这个问题改写成" in text:
        return LOOP_REWRITE_RESPONSE
    if "本任务涉及研究给定主题" in text or ("task:" in text and "agent_role_prompt" in text):
        return json.dumps(
            {"server": "研究员", "agent_role_prompt": "固定角色提示词。"},
            ensure_ascii=False,
        )
    if "为以下任务撰写" in text:
        return json.dumps(SUB_QUERIES, ensure_ascii=False)
    return LOOP_REPORT_TEXT


def install_fake_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """把模型提供商层换成确定性假实现（所有模型调用都经过 get_chat_response）。"""
    from gpt_researcher.llm_provider.generic.base import GenericLLMProvider

    monkeypatch.setattr(GenericLLMProvider, "get_chat_response", fake_get_chat_response)

    def _from_provider(cls, provider, chat_log=None, verbose=True, **kwargs):
        return cls(llm=None, chat_log=None, verbose=False)

    monkeypatch.setattr(GenericLLMProvider, "from_provider", classmethod(_from_provider))


def reset_loop_fakes() -> None:
    """每个 loop 场景开始前把假实现的类级状态清干净。"""
    global LOOP_ACTIVE_SCENARIO
    LOOP_ACTIVE_SCENARIO = ""
    LOOP_ANSWER_CHECK_CALLS.clear()
    FakeEmbeddings.overrides = {}
    FakeRetriever.results_per_query = {
        key: [dict(item) for item in value] for key, value in RETRIEVER_RESULTS_PER_QUERY.items()
    }
    FakeRetriever.outcome_for_query = {}
    FakeRetriever.calls_per_query = {}
    FakeRetriever.scraped = SCRAPED_CONTENT_PER_URL


def make_memory_documents() -> list[Any]:
    from gpt_researcher.context.context_model import Origin, SourceDocument

    return [
        SourceDocument(
            url="https://memory.example.test/m1",
            title="记忆来源一：对拍夹具设计",
            content="长期记忆：对拍夹具设计要用固定输入逐字节对拍；契约测试实践按契约核对。",
            origin=Origin.MEMORY,
        ),
        SourceDocument(
            url="https://memory.example.test/m2",
            title="记忆来源二：历史研究",
            content="长期记忆：上一次研究留下的结论摘要，供本次参考。",
            origin=Origin.MEMORY,
        ),
    ]


def context_snapshot(researcher) -> Any:
    return researcher.context


def report_snapshot(report: Any) -> str:
    return str(report or "")


def websocket_snapshot(fake_websocket: FakeWebSocket) -> list[dict]:
    return list(fake_websocket.payloads)


def json_log_snapshot(handler: Any) -> dict:
    return dict(getattr(handler, "research_data", {}) or {})


def _plain(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    if isinstance(obj, dict):
        return {str(k): _plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_plain(v) for v in obj]
    if hasattr(obj, "__dict__"):
        return {str(k): _plain(v) for k, v in vars(obj).items() if not str(k).startswith("_")}
    return obj


def ledger_snapshot(researcher) -> dict:
    rc = researcher.research_context
    state = rc.state
    data: dict[str, Any] = {
        "task_memory": rc.export_task_memory(),
        "sub_queries": [_plain(q) for q in state.sub_queries],
        "facets": [_plain(f) for f in state.facets],
        "reuse_meta": _plain(rc.reuse_meta),
        "semantic_reuse_meta": _plain(rc.semantic_reuse_meta),
        "weak_evidence_meta": _plain(rc.weak_evidence_meta),
        "llm_rewrite_meta": _plain(rc.llm_rewrite_meta),
        "plan_coverage": rc.plan_coverage,
        "answer_coverage": rc.answer_coverage,
    }
    manager = getattr(researcher, "episodic_memory", None)
    writes = getattr(manager, "writes", None)
    if writes is not None:
        data["memory_writes"] = [_plain(w) for w in writes]
    return data


_VOLATILE_KEYS = {
    "timestamp",
    "ts",
    "mono",
    "saved_at",
    "fetched_at",
    "run_id",
    "research_id",
    "seconds",
}


_NEW_EVENT_KINDS = {
    "step.start",
    "step.end",
    "model.call",
    "model.result",
    "tool.call",
    "tool.result",
    "gap.detected",
    "gap.action",
}


def normalize_snapshot(value: Any) -> Any:
    """剔除比对前不该影响结果的字段：时间戳、耗时、随机标识符、新增种类的事件。"""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            name = str(key)
            if name in _VOLATILE_KEYS or name.endswith("_seconds"):
                continue
            if name == "events" and isinstance(item, list):
                out[name] = normalize_snapshot(
                    [
                        e
                        for e in item
                        if not (
                            isinstance(e, dict)
                            and str(e.get("type", "")) in _NEW_EVENT_KINDS
                        )
                    ]
                )
                continue
            out[name] = normalize_snapshot(item)
        return out
    if isinstance(value, (list, tuple)):
        return [normalize_snapshot(item) for item in value]
    return value
