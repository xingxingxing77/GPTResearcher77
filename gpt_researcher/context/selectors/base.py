
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol, Sequence

from ..context_model import Purpose, SourceDocument

logger = logging.getLogger("research")

__all__ = [
    "ScoredDocument",
    "DropRecord",
    "SelectionResult",
    "Selector",
    "run_chain",
    "format_context_items",
]


@dataclass
class ScoredDocument:

    document: SourceDocument
    relevance: float | None = None


@dataclass
class DropRecord:

    citation_id: int | None
    reason: str


@dataclass
class SelectionResult:

    items: list[ScoredDocument] = field(default_factory=list)
    dropped: list[DropRecord] = field(default_factory=list)


class Selector(Protocol):

    name: str

    async def select(
        self, items: Sequence[ScoredDocument], *, query: str, purpose: Purpose
    ) -> SelectionResult: ...


async def run_chain(
    selectors: Sequence[Selector],
    items: Sequence[ScoredDocument],
    *,
    query: str,
    purpose: Purpose,
) -> SelectionResult:
    current = list(items)
    all_dropped: list[DropRecord] = []
    for selector in selectors:
        try:
            result = await selector.select(current, query=query, purpose=purpose)
        except Exception as exc:
            logger.warning(
                "选择器 %s 执行异常，跳过该段继续（fail-open）：%s", selector.name, exc
            )
            continue
        current = result.items
        all_dropped.extend(result.dropped)
    return SelectionResult(items=current, dropped=all_dropped)


def format_context_items(
    items: Sequence["ScoredDocument | SourceDocument"], top_n: int | None = None
) -> str:
    blocks = []
    for i, item in enumerate(items):
        if top_n is not None and i >= top_n:
            break
        doc = item.document if isinstance(item, ScoredDocument) else item
        blocks.append(
            f"来源：{doc.url}\n标题：{doc.title}\n内容：{doc.content}\n"
        )
    return "\n".join(blocks)
