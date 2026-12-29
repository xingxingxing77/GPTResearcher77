
from __future__ import annotations

import hashlib
from typing import Sequence

from ..context_model import Purpose
from .base import DropRecord, ScoredDocument, SelectionResult

__all__ = ["DedupeSelector"]


def _content_fingerprint(content: str) -> str:
    return hashlib.md5(content.encode("utf-8")).hexdigest() if content else ""


class DedupeSelector:

    name = "dedupe"

    def __init__(self, *, dedupe_same_content: bool = True) -> None:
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
