"""选择链基础设施（M3）：协议、fail-open 链执行器、格式化助手。

选择链 = Dedupe → Relevance →(可选) Trust，把"先选再拼"的每一环
做成可独立测试的 adapter。链级 fail-open 语义（契约 C14）：
任一 selector 异常 → 该段返回输入 + warning，研究不中断。
（trust 的 LLM 失败退回原输入是原有语义，见 selectors/trust.py。）
"""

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
    """选择链中的条目：来源 + 可选相关度。

    嵌入过滤路径会以"片段"形式通过：document.content 被替换为幸存片段文本，
    url/title/citation_id 保持父来源不变（同一来源的多个片段共享 citation_id，
    渲染层据此合并引用编号，契约 C22）。
    """

    document: SourceDocument
    relevance: float | None = None


@dataclass
class DropRecord:
    """一条被选择链丢弃的记录（trace 对账用，契约 C12/C26）。"""

    citation_id: int | None
    reason: str


@dataclass
class SelectionResult:
    """单个 selector 的输出。"""

    items: list[ScoredDocument] = field(default_factory=list)
    dropped: list[DropRecord] = field(default_factory=list)


class Selector(Protocol):
    """选择链单环协议。实现必须为 async；select 永不抛（内部自行 fail-open）。"""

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
    """按序执行选择链；任何 selector 异常 → 跳过该段（契约 C14）。"""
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
    """把装配结果格式化为既有上下文文本（与 PromptFamily.pretty_print_docs 逐字节一致）。

    接受 ScoredDocument 或裸 SourceDocument（recall 返回的 Assembly.items 是后者）。
    M3 的行为等价桥：researcher.context 的文本由此产生；M4 分区渲染器上线后
    本函数退役为渲染器的证据区片段格式器。
    """
    blocks = []
    for i, item in enumerate(items):
        if top_n is not None and i >= top_n:
            break
        doc = item.document if isinstance(item, ScoredDocument) else item
        blocks.append(
            f"来源：{doc.url}\n标题：{doc.title}\n内容：{doc.content}\n"
        )
    return "\n".join(blocks)
