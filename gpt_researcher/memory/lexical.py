# -*- coding: utf-8 -*-
"""BM25 词项规则（plan/17 §4.2）。

规则冻结：
1. Unicode NFKC 兼容归一化、英文小写、空白归一化；
2. Jieba 精确模式（固定默认词典、关闭 HMM 未登录词）；
3. 连字符与斜杠视为分隔符，英文与数字按词元保留；
4. 不删年份、不做同义词扩展、不维护停用词表；
5. 词项区分力由文档频率处理；纯标点/空白词元丢弃。

分词器或词典版本变化必须反映在 profile_id 中：词项数据与查询
词项只能在与写入时相同 profile 的条件下混算。
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass

import jieba

__all__ = ["LexicalData", "LEXICAL_PROFILE_VERSION", "lexical_profile_id", "tokenize", "build_lexical_data"]

LEXICAL_PROFILE_VERSION = "1"

# 规则指纹输入：版本号 + jieba 词典版本 + 规则关键字段
_RULES_FINGERPRINT = "|".join(
    [
        LEXICAL_PROFILE_VERSION,
        getattr(jieba, "__version__", "unknown"),
        "nfkc;lower;exact;hmm_off;dash_slash_split;no_stopwords",
    ]
)


def lexical_profile_id() -> str:
    """当前词项规则指纹（12 位）；词典或规则变更后值改变。"""
    return hashlib.sha256(_RULES_FINGERPRINT.encode("utf-8")).hexdigest()[:12]


def tokenize(text: str) -> list[str]:
    """按冻结规则产出词元序列（含重复，供词频统计）。"""
    if not text:
        return []
    normalized = unicodedata.normalize("NFKC", text).lower()
    normalized = " ".join(normalized.split())
    tokens: list[str] = []
    for raw in jieba.cut(normalized, HMM=False):
        token = raw.strip()
        if not token:
            continue
        # 连字符/斜杠独立成元（jieba 对 BGE-M3 产出 BGE/-/M3）：丢弃纯符号词元
        if not any(ch.isalnum() for ch in token):
            continue
        tokens.append(token)
    return tokens


@dataclass
class LexicalData:
    """一条记忆的词项数据；随 Qdrant payload 持久化。"""

    profile_id: str
    term_frequencies: dict[str, int]
    document_length: int


def build_lexical_data(*texts: str) -> LexicalData:
    """对索引文本（原查询 + 摘要）计算词频与文档长度。"""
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
