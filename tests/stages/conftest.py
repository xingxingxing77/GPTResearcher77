
from __future__ import annotations

from types import SimpleNamespace

import pytest

from gpt_researcher.context.context_model import SubQueryStatus
from gpt_researcher.events import new_event_bus
from gpt_researcher.stages.recovery import RecoveryContext, WorkingMemorySettings


class FakeConductor:

    def __init__(self, entries=()):
        self.bus = new_event_bus(task_id="test")
        self.researcher = SimpleNamespace(
            research_context=SimpleNamespace(
                state=SimpleNamespace(
                    sub_queries=list(entries),
                    core_query="",
                ),
                sources=[],
            ),
            cfg=SimpleNamespace(),
        )

    def _events(self):
        return self.bus

    def _span_parent(self):
        return ""


def _entry(query_id: int, text: str, reason: str) -> SubQueryStatus:
    return SubQueryStatus(
        query_id=query_id,
        text=text,
        status="done",
        zero_reason=reason,
    )


@pytest.fixture
def fake_conductor():
    def _make(entries=()):
        return FakeConductor(entries)

    return _make


@pytest.fixture
def fake_conductor_with_gaps():
    def _make(pairs):
        entries = [
            _entry(index + 1, text, reason)
            for index, (text, reason) in enumerate(pairs)
        ]
        return FakeConductor(entries)

    return _make


@pytest.fixture
def make_rcx():
    def _make(
        sub_queries: list[str] | None = None,
        context: list[str] | None = None,
        settings: WorkingMemorySettings | None = None,
    ) -> RecoveryContext:
        sub_queries = list(sub_queries or ["甲"])
        return RecoveryContext(
            sub_queries=sub_queries,
            scraped_data=[],
            query_domains=[],
            context=list(context if context is not None else [""] * len(sub_queries)),
            settings=settings or WorkingMemorySettings.from_cfg(SimpleNamespace()),
            core_query="",
        )

    return _make
