
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpt_researcher.context.context_model import Origin, Purpose, SourceDocument
from gpt_researcher.context.research_context import ContextDeps, ResearchContext


class _FakeMemory:
    def get_embeddings(self):
        return None


def _ledger_with_sink(sink):
    return ResearchContext(
        core_query="查询",
        deps=ContextDeps(
            cfg=None,
            memory=_FakeMemory(),
            prompt_family=None,
            trace_sink=sink,
        ),
    )


def test_observe_and_recall_emit_schema_stable_events():
    events: list[tuple[str, dict]] = []
    ledger = _ledger_with_sink(lambda name, data: events.append((name, data)))

    ledger.observe([
        {"url": "u1", "raw_content": "c1"},
        {"url": "u1", "raw_content": "c1"},
        {"url": "u2", "raw_content": "c2"},
    ])
    import asyncio

    assembly = asyncio.run(ledger.recall("查询", purpose=Purpose.REPORT))

    names = [name for name, _ in events]
    assert "context.observe" in names
    assert "context.recall" in names

    observe_payload = dict(events)["context.observe"]
    assert set(observe_payload) == {"added", "duplicates", "total_sources"}
    assert observe_payload["added"] == 2
    assert observe_payload["duplicates"] == 1

    recall_payload = dict(events)["context.recall"]
    assert set(recall_payload) == {"query", "purpose", "items_in", "items_out", "dropped", "selectors"}
    assert recall_payload["items_in"] == 2
    assert recall_payload["items_out"] == len(assembly.items)


def test_trace_sink_failure_never_breaks_ledger():

    def bad_sink(name, data):
        raise RuntimeError("sink 挂了")

    ledger = _ledger_with_sink(bad_sink)
    added = ledger.observe([{"url": "u1", "raw_content": "c1"}])
    assert len(added) == 1
    assert ledger.sources[0].url == "u1"


def test_task_json_handler_is_context_local():
    import asyncio

    from gpt_researcher.utils.logging_config import (
        get_task_json_handler,
        reset_task_json_handler,
        set_task_json_handler,
    )

    first, second = object(), object()
    seen = {}

    async def worker(name, handler, delay):
        token = set_task_json_handler(handler)
        try:
            await asyncio.sleep(delay)
            seen[name] = get_task_json_handler()
        finally:
            reset_task_json_handler(token)

    async def main():
        await asyncio.gather(
            worker("first", first, 0.02),
            worker("second", second, 0.0),
        )

    asyncio.run(main())
    assert seen["first"] is first
    assert seen["second"] is second


def test_ledger_accounting_matches_packer_tokens():
    import asyncio

    from gpt_researcher.context.packer import count_tokens

    events: list[tuple[str, dict]] = []
    ledger = _ledger_with_sink(lambda name, data: events.append((name, data)))
    ledger.observe([
        {"url": f"u{i}", "raw_content": f"内容{i}" * 100} for i in range(5)
    ])
    assembly = asyncio.run(ledger.recall("查询", purpose=Purpose.REPORT))

    tokens_in = sum(count_tokens(d.content) for d in ledger.sources)
    tokens_out = sum(count_tokens(d.content) for d in assembly.items)
    assert tokens_out <= tokens_in
    recall_payload = dict(events)["context.recall"]
    assert recall_payload["items_out"] <= recall_payload["items_in"]
