
from __future__ import annotations

import logging
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace

import tiktoken

logger = logging.getLogger("research")

__all__ = ["Budget", "PackResult", "Packable", "count_tokens", "pack", "truncate_to_tokens"]

_encoding = None
_encoding_failed = False

_FALLBACK_CHARS_PER_TOKEN = 2.0


def _get_encoding():
    global _encoding, _encoding_failed
    if _encoding is None and not _encoding_failed:
        try:
            _encoding = tiktoken.get_encoding("o200k_base")
        except Exception as exc:
            _encoding_failed = True
            logger.warning("tiktoken 编码器加载失败，退化为字符估算：%s", exc)
    return _encoding


def count_tokens(text: str) -> int:
    if not text:
        return 0
    encoding = _get_encoding()
    if encoding is not None:
        return len(encoding.encode(text))
    return max(1, int(len(text) / _FALLBACK_CHARS_PER_TOKEN))


@dataclass
class Budget:

    total_input: int = 0
    reserved_output: int = 0


@dataclass
class Packable:

    key: Hashable
    text: str


@dataclass
class PackResult:

    kept: list[Packable] = field(default_factory=list)
    dropped: list[tuple[Hashable, str]] = field(default_factory=list)
    tokens_used: int = 0

    def render(self, joiner: str = "\n\n") -> str:
        return joiner.join(item.text for item in self.kept)


def pack(items: Sequence[Packable], budget: Budget) -> PackResult:
    seen: set[Hashable] = set()
    deduped: list[Packable] = []
    dropped: list[tuple[Hashable, str]] = []
    for item in items:
        if item.key in seen:
            dropped.append((item.key, "duplicate"))
            continue
        seen.add(item.key)
        deduped.append(item)

    result = PackResult(dropped=dropped)
    limit = budget.total_input
    if limit <= 0:
        result.kept = list(deduped)
        result.tokens_used = sum(count_tokens(item.text) for item in deduped)
        return result

    kept_reversed: list[Packable] = []
    total = 0
    exhausted = False
    for item in reversed(deduped):
        if exhausted:
            dropped.append((item.key, "dropped_older_over_budget"))
            continue
        tokens = count_tokens(item.text)
        if total + tokens <= limit:
            kept_reversed.append(item)
            total += tokens
            continue
        if not kept_reversed:
            truncated = _truncate_to_tokens(item.text, limit)
            kept_reversed.append(replace(item, text=truncated, key=item.key))
            dropped.append((item.key, "truncated_head"))
            total = count_tokens(truncated)
        else:
            dropped.append((item.key, "dropped_older_over_budget"))
        exhausted = True

    result.kept = list(reversed(kept_reversed))
    result.tokens_used = total
    return result


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    return _truncate_to_tokens(text, max_tokens)


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    if max_tokens <= 0:
        return ""
    encoding = _get_encoding()
    if encoding is None:
        keep = int(max_tokens * _FALLBACK_CHARS_PER_TOKEN)
        return text[:keep]
    tokens = encoding.encode(text)
    if len(tokens) <= max_tokens:
        return text
    return encoding.decode(tokens[:max_tokens])
