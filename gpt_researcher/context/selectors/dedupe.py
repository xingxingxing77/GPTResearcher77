"""装配级去重（M3）。

职责边界（契约 C19）：账本 observe() 的幂等 = **入账**去重（同 url+内容指纹）；
本 selector = **装配**去重（跨 url 同文、跨子查询重复内容），在每次 recall 时执行。
"""

from __future__ import annotations

import hashlib
from typing import Sequence

from ..context_model import Purpose
from .base import DropRecord, ScoredDocument, SelectionResult

__all__ = ["DedupeSelector"]


def _content_fingerprint(content: str) -> str:
    return hashlib.md5(content.encode("utf-8")).hexdigest() if content else ""


class DedupeSelector:
    """装配时去重：完全同键（账本已保证）兜底 + 跨来源同内容去重，保持首次出现序。"""

    name = "dedupe"

    def __init__(self, *, dedupe_same_content: bool = True) -> None:
        # 同内容去重默认开启；关闭时只做 (url, 指纹) 兜底
        self.dedupe_same_content = dedupe_same_content

    async def select(
        self, items: Sequence[ScoredDocument], *, query: str, purpose: Purpose
    ) -> SelectionResult:
        seen_keys: set[tuple[str, str]] = set()
        seen_content: set[str] = set()
        kept: list[ScoredDocument] = []
        dropped: list[DropRecord] = []
        for scored in items:
            doc = scored.document
            key = doc.dedup_key()
            if key in seen_keys:
                dropped.append(DropRecord(doc.citation_id, "duplicate_key"))
                continue
            fingerprint = _content_fingerprint(doc.content)
            if self.dedupe_same_content and fingerprint and fingerprint in seen_content:
                dropped.append(DropRecord(doc.citation_id, "duplicate_content"))
                continue
            seen_keys.add(key)
            if fingerprint:
                seen_content.add(fingerprint)
            kept.append(scored)
        return SelectionResult(items=kept, dropped=dropped)
