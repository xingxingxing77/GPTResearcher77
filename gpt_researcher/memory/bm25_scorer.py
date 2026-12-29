# -*- coding: utf-8 -*-

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .lexical_profile import LexicalData, tokenize

__all__ = ["BM25_DOCUMENT_LIMIT", "BM25Index", "bm25_query_terms"]

BM25_K1 = 1.2
BM25_B = 0.75
BM25_DOCUMENT_LIMIT = 1000


def bm25_query_terms(query: str) -> list[str]:
    seen: dict[str, None] = {}
    for token in tokenize(query):
        seen.setdefault(token, None)
    return list(seen)


@dataclass
class BM25Index:

    documents: dict[str, LexicalData]
    k1: float = BM25_K1
    b: float = BM25_B
    _df: dict[str, int] = field(default_factory=dict, init=False)
    _total_length: int = field(default=0, init=False)
    _doc_count: int = field(default=0, init=False)
    _avgdl: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        for lexical in self.documents.values():
            if lexical.document_length <= 0 or not lexical.term_frequencies:
                continue
            self._doc_count += 1
            self._total_length += lexical.document_length
            for term in lexical.term_frequencies:
                self._df[term] = self._df.get(term, 0) + 1
        self._avgdl = (
            self._total_length / self._doc_count if self._doc_count else 0.0
        )

    @property
    def doc_count(self) -> int:
        return self._doc_count

    def scores(self, query: str) -> dict[str, float]:
        terms = bm25_query_terms(query)
        if not terms or self._doc_count == 0 or self._avgdl <= 0.0:
            return {}
        results: dict[str, float] = {}
        for memory_id, lexical in self.documents.items():
            if lexical.document_length <= 0 or not lexical.term_frequencies:
                continue
            score = 0.0
            for term in terms:
                tf = lexical.term_frequencies.get(term)
                if not tf:
                    continue
                df = self._df.get(term, 0)
                idf = math.log(1.0 + (self._doc_count - df + 0.5) / (df + 0.5))
                denominator = tf + self.k1 * (
                    1.0 - self.b + self.b * lexical.document_length / self._avgdl
                )
                score += idf * tf * (self.k1 + 1.0) / denominator
            if score > 0.0:
                results[memory_id] = score
        return results
