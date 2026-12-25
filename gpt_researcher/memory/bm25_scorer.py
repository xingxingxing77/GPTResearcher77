# -*- coding: utf-8 -*-
"""BM25 关键词评分（plan/17 §4.3 冻结口径）。

- k1=1.2、b=0.75；
- 逆文档频率取正值形式：ln(1 + (N - df + 0.5) / (df + 0.5))；
- 词频贡献：tf × (k1+1) / (tf + k1 × (1 - b + b × dl / avgdl))；
- 查询词项去重；未匹配词项贡献为零；零匹配记录不成为候选；
- N、df、avgdl 来自同一作用域、有效状态、编码版本匹配的候选快照；
- 空词库（无任何有效词项）返回空结果，避免平均长度为零。

比较只在本实现内进行，不承诺与其他 BM25 库逐分同值。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .lexical_profile import LexicalData, tokenize

__all__ = ["BM25_DOCUMENT_LIMIT", "BM25Index", "bm25_query_terms"]

BM25_K1 = 1.2
BM25_B = 0.75
# 首版作用域规模上限；超出后在召回层明确提示，不宣称大库性能
BM25_DOCUMENT_LIMIT = 1000


def bm25_query_terms(query: str) -> list[str]:
    """查询侧词元：分词后去重（保持首现顺序），避免重复措辞抬分。"""
    seen: dict[str, None] = {}
    for token in tokenize(query):
        seen.setdefault(token, None)
    return list(seen)


@dataclass
class BM25Index:
    """基于一次词项快照的 BM25 评分器。"""

    documents: dict[str, LexicalData]  # memory_id -> 词项数据
    k1: float = BM25_K1
    b: float = BM25_B
    _df: dict[str, int] = field(default_factory=dict, init=False)
    _total_length: int = field(default=0, init=False)
    _doc_count: int = field(default=0, init=False)
    _avgdl: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        for lexical in self.documents.values():
            if lexical.document_length <= 0 or not lexical.term_frequencies:
                continue  # 空词项记录不参与统计与候选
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
        """返回 memory_id -> BM25 分；零匹配记录不出现。"""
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
