"""上下文打包器（M2）：token 精确计数 + 预算 + 降载阶梯。

取代旧的 `trim_context_to_word_limit`（空格分词对中文失效——一段中文
在旧实现里被数成 1 个"词"，25000 词上限形同虚设）。

定位（决策 D1）：预算是**安全护栏**而非主动质量约束——默认 1M token
几乎不触发，真实窗口由模型端兜底；需要收紧时调低配置即可。

降载阶梯（文章所述"按顺序降载"）：
    L1 去重                —— 账本已做，此处兜底
    L2 丢弃低相关度条目     —— 依赖 M3 相关度分数（TODO(M3)）
    L3 结构化状态替代冗长过程 —— 依赖 M4 状态区（TODO(M4)）
    L4 压缩旧历史           —— 本阶段实现：从新到旧贪心装入，首个溢出即停，
                               更旧的条目全部记入 dropped（与旧 trim 逐分支对齐）

契约（plan/11 §4）：C8 tiktoken 为准；C9 total_input=0 直通；
C11 输入非空输出非空、单条超限截断保留；C12 只丢低优先级（更旧）端、dropped 全量记录。
"""

from __future__ import annotations

import logging
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace

import tiktoken

logger = logging.getLogger("research")

__all__ = ["Budget", "PackResult", "Packable", "count_tokens", "pack", "truncate_to_tokens"]

# 与 utils/costs.py 保持同一编码（o200k_base）；失败时估算并告警（契约 C8）
_encoding = None
_encoding_failed = False

# 估算系数：中文近 1 字/token，英文近 4 字符/token，混合取保守折中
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
    """统计文本 token 数（契约 C8：tiktoken 为准，失败才估算）。"""
    if not text:
        return 0
    encoding = _get_encoding()
    if encoding is not None:
        return len(encoding.encode(text))
    return max(1, int(len(text) / _FALLBACK_CHARS_PER_TOKEN))


@dataclass
class Budget:
    """一次装配的输入预算。

    Attributes:
        total_input: 输入 token 上限；0 = 不限制（契约 C9）。
        reserved_output: 为输出预留的 token 数（记账用，不参与裁剪）。
    """

    total_input: int = 0
    reserved_output: int = 0


@dataclass
class Packable:
    """参与打包的一个条目。

    Attributes:
        key: 稳定标识（citation_id 或 (url, 内容指纹)），用于 L1 去重兜底与 dropped 记录。
        text: 条目文本。

    保留偏好来自传入位置：越靠后越"新"，越优先保留（契约 C12 的低优先级端 = 更旧端）。
    相关度优先级待 M3 分数接入后再扩展（L2 TODO，届时在选择链层实现，不扩本类型）。
    """

    key: Hashable
    text: str


@dataclass
class PackResult:
    """打包结果。dropped 记录 (key, 原因)，供 trace 对账（契约 C12）。"""

    kept: list[Packable] = field(default_factory=list)
    dropped: list[tuple[Hashable, str]] = field(default_factory=list)
    tokens_used: int = 0

    def render(self, joiner: str = "\n\n") -> str:
        return joiner.join(item.text for item in self.kept)


def pack(items: Sequence[Packable], budget: Budget) -> PackResult:
    """按预算打包条目（纯函数）。

    规则：
        - total_input <= 0 → 直通不裁剪（契约 C9），但仍做 L1 去重兜底；
        - 从新到旧（传入序的逆序）贪心装入，保持原顺序输出；
        - 单条超预算：若尚无保留条目 → 按预算截断该条保留（契约 C11，
          对齐旧 trim "首个溢出条目截断"分支）；随后更旧的条目全部记入 dropped；
        - dropped 全量记录，永不静默丢弃（契约 C12）。
    """
    # L1：去重兜底（账本已按 (url, 内容指纹) 幂等，这里防调用方自组列表）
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
    if limit <= 0:  # 契约 C9：直通
        result.kept = list(deduped)
        result.tokens_used = sum(count_tokens(item.text) for item in deduped)
        return result

    kept_reversed: list[Packable] = []
    total = 0
    exhausted = False
    for item in reversed(deduped):  # 契约 C12：低优先级（更旧）端先丢
        if exhausted:
            dropped.append((item.key, "dropped_older_over_budget"))
            continue
        tokens = count_tokens(item.text)
        if total + tokens <= limit:
            kept_reversed.append(item)
            total += tokens
            continue
        if not kept_reversed:
            # 首个（最新）条目即超预算：截断保留（契约 C11），其后更旧的不再装入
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
    """公开的 token 边界截断，供渲染器按最终块预算使用。"""
    return _truncate_to_tokens(text, max_tokens)


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    """把文本截断到不超过 max_tokens（按 token 边界，而非字符）。"""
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
