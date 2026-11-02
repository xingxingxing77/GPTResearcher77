"""上下文选择链（M3）：Dedupe → Relevance →(可选) Trust。"""

from .base import (
    DropRecord,
    ScoredDocument,
    SelectionResult,
    Selector,
    format_context_items,
    run_chain,
)
from .dedupe import DedupeSelector
from .relevance import DEFAULT_WEB_MAX_RESULTS, RelevanceSelector, resolve_similarity_threshold
from .trust import TrustSelector

__all__ = [
    "DropRecord",
    "ScoredDocument",
    "SelectionResult",
    "Selector",
    "format_context_items",
    "run_chain",
    "DedupeSelector",
    "RelevanceSelector",
    "TrustSelector",
    "DEFAULT_WEB_MAX_RESULTS",
    "resolve_similarity_threshold",
]
