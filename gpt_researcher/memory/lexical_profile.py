# -*- coding: utf-8 -*-

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass

import jieba

__all__ = ["LexicalData", "LEXICAL_PROFILE_VERSION", "lexical_profile_id", "tokenize", "build_lexical_data"]

LEXICAL_PROFILE_VERSION = "1"

_RULES_FINGERPRINT = "|".join(
    [
        LEXICAL_PROFILE_VERSION,
        getattr(jieba, "__version__", "unknown"),
        "nfkc;lower;exact;hmm_off;dash_slash_split;no_stopwords",
    ]
)


def lexical_profile_id() -> str:
    return hashlib.sha256(_RULES_FINGERPRINT.encode("utf-8")).hexdigest()[:12]


def tokenize(text: str) -> list[str]:
    if not text:
        return []
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = " ".join(normalized.split())
    tokens: list[str] = []
    for raw in jieba.cut(normalized, HMM=False):
        token = raw.strip()
        if not token:
            continue
        if not any(ch.isalnum() for ch in token):
            continue
        tokens.append(token)
    return tokens


@dataclass
class LexicalData:

    profile_id: str
    term_frequencies: dict[str, int]
    document_length: int


def build_lexical_data(*texts: str) -> LexicalData:
    tokens: list[str] = []
    for text in texts:
        tokens.extend(tokenize(text))
    frequencies: dict[str, int] = {}
    for token in tokens:
        frequencies[token] = frequencies.get(token, 0) + 1
    return LexicalData(
        profile_id=lexical_profile_id(),
        term_frequencies=frequencies,
        document_length=len(tokens),
    )
