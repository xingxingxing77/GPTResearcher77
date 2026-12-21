"""plan/105：服务端内存里的短期对话状态（会话级，不持久化）。

只保存用户在一段连续对话里说过的固定要求、口述事实、代号别名、纠正和最近摘要；
用户口述不是研究证据。为空或状态缺失时不向提示词追加内容，保持旧行为。
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

import json_repair

from gpt_researcher.tools.model_gateway import ModelGateway, ModelTier

logger = logging.getLogger(__name__)

SHORT_TERM_ENV = "WORKING_MEMORY_SHORT_TERM"
DEFAULT_TTL_SECONDS = 30 * 60
MAX_SESSIONS = 256
MAX_SESSION_BYTES = 4096
MAX_ITEMS = 8
MAX_SUMMARY_CHARS = 300
MAX_ITEM_CHARS = 160
MAX_MESSAGE_CHARS = 1600
EXTRACT_TIMEOUT_SECONDS = 25.0

STATE_FIELDS = ("constraints", "user_facts", "aliases", "corrections", "summary")

EXTRACTION_SYSTEM_PROMPT = """你是对话状态整理器。根据“已有状态”和“最新用户消息”，输出更新后的会话状态 JSON。不要回答用户问题，不要调用工具，不要输出 JSON 以外的文字。

JSON 字段：
- constraints: 字符串数组。用户要求之后每轮回答都要持续遵守的固定约束（格式、长度、语气、禁止项、必须包含项等），最多 8 条。只收录明确长期有效的要求（例如说“以后每次”“之后都”“始终”“记住”，或首轮设定的持续规则）；只针对当前这一轮或当前问题的临时作答要求不要收录进 constraints。完整保留仍然有效的要求，尽量原样保留用户措辞，不概括、不改写，括号、引号、格式符号和数字原样保留；用户修改或替换时以最新说法为准。
- user_facts: 字符串数组。用户口述的临时事实、偏好或背景，最多 8 条；这些只是用户口述，不是研究证据。
- aliases: 对象数组 {"alias": "...", "target": "..."}，用户指定的代号、别名、简称、称呼及其指向，最多 8 条。用户给某个对象起的代号或称呼，即使没有说“指”，也尽量归入 aliases，target 写它指向的对象、全名或原称呼。
- corrections: 对象数组 {"old": "...", "new": "..."}，用户对之前说法的纠正，后说覆盖先说，最多 8 条。
- summary: 字符串，最近几轮的简短摘要，不超过 300 字。
- clear_previous: 布尔值。只有用户明确要求忽略、忘记或清空此前所有要求、设定、事实、代号时才设为 true；否则为 false。

规则：
1. 输出更新后的完整状态，不是增量；已有状态中仍然有效的内容必须全部保留，不能因为最新消息没有再次提到就删除；只有用户明确修改、取消、纠正或要求忽略时才改变。
2. 只记录用户说过的话，不要写入报告、任务记忆或助手自己的回答。
3. 不要把用户口述事实改写成证据或来源。
4. 不要编造用户未说过的信息。
5. 只输出一个 JSON 对象。"""


_LITERAL_TOKEN_RE = re.compile(
    r"（[^（）\n]{1,12}）|\([^()\n]{1,12}\)|【[^【】\n]{1,12}】|「[^「」\n]{1,12}」|『[^『』\n]{1,12}』"
)


def _literal_tokens(constraints: list[str]) -> list[str]:
    tokens: list[str] = []
    for item in constraints:
        for match in _LITERAL_TOKEN_RE.findall(item):
            token = match.strip()
            if token and token not in tokens:
                tokens.append(token)
            if len(tokens) >= 8:
                return tokens
    return tokens


def _has_character_limit(constraints: list[str]) -> bool:
    return any(re.search(r"\d+\s*字", item) for item in constraints)


def empty_state() -> dict[str, Any]:
    return {
        "constraints": [],
        "user_facts": [],
        "aliases": [],
        "corrections": [],
        "summary": "",
    }


def _clean_text(value: Any, limit: int = MAX_ITEM_CHARS) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    return text[:limit]


def _normalize_text_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("text") or item.get("value") or item.get("content") or ""
        text = _clean_text(item)
        if text and text not in out:
            out.append(text)
        if len(out) >= MAX_ITEMS:
            break
    return out


def _normalize_aliases(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        alias = _clean_text(item.get("alias") or item.get("name") or item.get("term"))
        target = _clean_text(
            item.get("target")
            or item.get("meaning")
            or item.get("refers_to")
            or item.get("value")
        )
        if not alias or not target or (alias, target) in seen:
            continue
        seen.add((alias, target))
        out.append({"alias": alias, "target": target})
        if len(out) >= MAX_ITEMS:
            break
    return out


def _normalize_corrections(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        old = _clean_text(item.get("old") or item.get("from") or item.get("before"))
        new = _clean_text(
            item.get("new")
            or item.get("to")
            or item.get("after")
            or item.get("replacement")
        )
        if not old or not new or (old, new) in seen:
            continue
        seen.add((old, new))
        out.append({"old": old, "new": new})
        if len(out) >= MAX_ITEMS:
            break
    return out


def normalize_state(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return empty_state()
    return {
        "constraints": _normalize_text_list(raw.get("constraints")),
        "user_facts": _normalize_text_list(raw.get("user_facts")),
        "aliases": _normalize_aliases(raw.get("aliases")),
        "corrections": _normalize_corrections(raw.get("corrections")),
        "summary": _clean_text(raw.get("summary"), MAX_SUMMARY_CHARS),
    }


def state_is_empty(state: Any) -> bool:
    normalized = normalize_state(state)
    return (
        not normalized["constraints"]
        and not normalized["user_facts"]
        and not normalized["aliases"]
        and not normalized["corrections"]
        and not normalized["summary"]
    )


def _serialized_size(state: dict[str, Any]) -> int:
    return len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _trim_once(state: dict[str, Any]) -> bool:
    """缩小一点状态；返回是否真的缩小了。"""
    if len(state["summary"]) > 0:
        keep = max(0, len(state["summary"]) // 2 - 1)
        state["summary"] = state["summary"][:keep]
        return True
    # 按列表长度从多到少，去掉最旧（下标 0）的一项，保留最近说过的内容。
    candidates = [
        name for name in ("constraints", "user_facts", "aliases", "corrections") if state[name]
    ]
    if not candidates:
        return False
    name = max(candidates, key=lambda key: len(state[key]))
    state[name] = state[name][1:]
    return True


def enforce_state_size(state: Any, max_bytes: int = MAX_SESSION_BYTES) -> dict[str, Any]:
    normalized = normalize_state(state)
    while _serialized_size(normalized) > max_bytes and _trim_once(normalized):
        pass
    return normalized


def _merge_text_items(existing: list[str], incoming: list[str]) -> list[str]:
    out = list(existing)
    for item in incoming:
        if item not in out and len(out) < MAX_ITEMS:
            out.append(item)
    return out


def _merge_aliases(existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
    out = [dict(item) for item in existing]
    index = {item["alias"]: idx for idx, item in enumerate(out)}
    for item in incoming:
        key = item["alias"]
        if key in index:
            out[index[key]] = dict(item)
        elif len(out) < MAX_ITEMS:
            index[key] = len(out)
            out.append(dict(item))
    return out


def _merge_corrections(existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
    out = [dict(item) for item in existing]
    index = {item["old"]: idx for idx, item in enumerate(out)}
    for item in incoming:
        key = item["old"]
        if key in index:
            out[index[key]] = dict(item)
        elif len(out) < MAX_ITEMS:
            index[key] = len(out)
            out.append(dict(item))
    return out


def update_state(previous: Any, extracted: Any) -> dict[str, Any]:
    if not isinstance(extracted, dict):
        return normalize_state(previous)
    clear_previous = extracted.get("clear_previous") is True
    base = empty_state() if clear_previous else normalize_state(previous)
    if "constraints" in extracted:
        incoming = _normalize_text_list(extracted.get("constraints"))
        base["constraints"] = incoming if clear_previous else _merge_text_items(base["constraints"], incoming)
    if "user_facts" in extracted:
        incoming = _normalize_text_list(extracted.get("user_facts"))
        base["user_facts"] = incoming if clear_previous else _merge_text_items(base["user_facts"], incoming)
    if "aliases" in extracted:
        incoming = _normalize_aliases(extracted.get("aliases"))
        base["aliases"] = incoming if clear_previous else _merge_aliases(base["aliases"], incoming)
    if "corrections" in extracted:
        incoming = _normalize_corrections(extracted.get("corrections"))
        base["corrections"] = incoming if clear_previous else _merge_corrections(base["corrections"], incoming)
    if "summary" in extracted:
        incoming_summary = _clean_text(extracted.get("summary"), MAX_SUMMARY_CHARS)
        if clear_previous or incoming_summary:
            base["summary"] = incoming_summary
    return enforce_state_size(base)


def parse_extraction_response(text: Any) -> dict[str, Any] | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    candidates = []
    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        candidates.append(fenced.group(1).strip())
    candidates.append(raw)
    start, end = raw.find("{"), raw.rfind("}")
    if 0 <= start < end:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except Exception:  # noqa: BLE001
            try:
                parsed = json_repair.loads(candidate)
            except Exception:  # noqa: BLE001
                continue
        if isinstance(parsed, dict):
            return parsed
    return None


async def extract_short_term_state(
    previous_state: Any,
    latest_message: str,
    *,
    model: str,
    provider: str | None,
    llm_kwargs: dict[str, Any] | None = None,
    token_limit: int = 65536,
    timeout: float = EXTRACT_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """一次有界模型调用：只读已有状态与截短后的最新用户消息，失败返回 None。"""
    previous = enforce_state_size(previous_state)
    previous_json = json.dumps(previous, ensure_ascii=False, separators=(",", ":"))
    message = str(latest_message or "")[:MAX_MESSAGE_CHARS]
    messages = [
        {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
        {"role": "user", "content": f"已有状态：{previous_json}\n最新用户消息：{message}"},
    ]
    first_turn = state_is_empty(previous)
    attempts = 2 if first_turn else 1
    gateway = ModelGateway(None, events=None)
    for attempt in range(attempts):
        try:
            outcome = await asyncio.wait_for(
                gateway.text(
                    ModelTier.SMART,
                    messages,
                    purpose="chat.short_term_state",
                    model=model,
                    temperature=0.0,
                    max_tokens=token_limit,
                    llm_provider=provider,
                    llm_kwargs=llm_kwargs or {},
                ),
                timeout=timeout,
            )
            if not outcome.ok:
                raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
            response = outcome.text
        except Exception as exc:  # noqa: BLE001
            if attempt + 1 < attempts:
                continue
            logger.warning("短期会话状态提取失败，保留旧状态：%s", exc)
            return None
        parsed = parse_extraction_response(response)
        if parsed is not None and (parsed.get("constraints") or attempt + 1 == attempts):
            return parsed
        if parsed is None and attempt + 1 == attempts:
            return None
    return None


def build_short_term_memory_block(state: Any) -> str:
    normalized = normalize_state(state)
    if state_is_empty(normalized):
        return ""
    literal_tokens = _literal_tokens(normalized["constraints"])
    has_char_limit = _has_character_limit(normalized["constraints"])
    lines = [
        "",
        "【本会话短期记忆】",
        "以下是本段会话里用户亲口说过的要求、事实、代号和纠正。固定要求对每一轮回答（包括本轮）都生效，并且优先于本提示词前面的通用回答说明；如与通用说明冲突，以固定要求为准。回答前逐条核对并全部遵守；固定要求里出现的字面格式、数量、位置和标点必须原样满足，不要自行扩展、省略或改写；固定要求里给出的字面文字（包括括号中的文字）必须原样复制，不要把括号里的文字替换成具体来源或解释，不要加字、减字、加冒号或改标点。",
    ]
    if normalized["constraints"]:
        lines.append("用户固定要求（每次回答都必须遵守）：")
        lines.extend(f"- {item}" for item in normalized["constraints"])
        if literal_tokens:
            lines.append(
                "固定要求中的字面标注必须逐字标注、原样出现："
                + "、".join(literal_tokens)
                + "。每个需要标注的位置都只写该字面文字本身，不要在括号里加冒号、具体来源、文件名、人名或解释，也不要更换括号。"
            )
        if has_char_limit:
            lines.append(
                "字数上限按回答全文的字符数计算（包括标点、空格、换行和 markdown 表格符号）；必须删减到不超过上限再输出。"
            )
    if normalized["user_facts"]:
        lines.append(
            "用户口述的事实（用户口述，不是证据；只作对话上下文，不得当作研究证据、报告引用来源或写入任务记忆证据台账）："
        )
        lines.extend(f"- {item}" for item in normalized["user_facts"])
    if normalized["aliases"]:
        lines.append(
            "代号与别名（之后用新代号/新说法，不再用旧的；按用户指定的指向理解指代）："
        )
        for item in normalized["aliases"]:
            lines.append(f"- “{item['alias']}”指“{item['target']}”")
    if normalized["corrections"]:
        lines.append(
            "用户纠正（后说覆盖先说；之后用新代号/新说法，不再用旧的；回答里绝对不要再写出旧代号或旧说法，即使说明已停用或只是曾用名也不要写）："
        )
        for item in normalized["corrections"]:
            lines.append(f"- 旧说法：“{item['old']}” → 新说法：“{item['new']}”")
    if normalized["summary"]:
        lines.append(f"最近对话摘要：{normalized['summary']}")
    if normalized["constraints"]:
        lines.append("再次核对固定要求（本轮逐条满足；对“每条/逐项/每次/全部”等要求必须逐项落实，不能只在末尾统一写一次；有长度上限时先控制总字数、宁少勿超）：")
        lines.extend(f"- {item}" for item in normalized["constraints"])
    lines.append(
        "再次核对：固定要求中的字面文字和括号内容必须逐字出现；要求固定标注时，只写该标注本身，不要把括号里的文字替换为具体来源，不要加冒号、补充说明或改成其他写法。"
    )
    if literal_tokens:
        lines.append(
            "最后检查：每个需要标注的位置都必须逐字写 "
            + "、".join(literal_tokens)
            + "，只写这些字本身，不加冒号、来源名称或解释，也不改变括号。"
        )
    if has_char_limit:
        lines.append(
            "最后检查：先按回答全文的字符数（含标点、空格、换行和表格符号）删减到字数上限以内，再输出。"
        )
    lines.append(
        "注意：若用户口述与报告或任务记忆不一致，两者并陈，不悄悄覆盖；用户口述，不是证据。"
    )
    return "\n".join(lines)


class ShortTermMemoryStore:
    """进程内字典：空闲过期、最多 N 个会话、单会话序列化不超过 4 KB。"""

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        max_sessions: int = MAX_SESSIONS,
        max_bytes: int = MAX_SESSION_BYTES,
    ) -> None:
        self._clock = clock or time.monotonic
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.max_bytes = max_bytes
        self._items: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(conversation_id: Any) -> str:
        key = str(conversation_id or "").strip()
        if not key or len(key) > 256:
            return ""
        return key

    def _prune(self, now: float) -> None:
        expired = [
            key
            for key, item in self._items.items()
            if now - float(item.get("last_used", 0.0)) > self.ttl_seconds
        ]
        for key in expired:
            self._items.pop(key, None)

    def get(self, conversation_id: Any) -> dict[str, Any] | None:
        key = self._key(conversation_id)
        if not key:
            return None
        now = self._clock()
        with self._lock:
            self._prune(now)
            item = self._items.get(key)
            if item is None:
                return None
            item["last_used"] = now
            self._items.move_to_end(key)
            return copy.deepcopy(item["state"])

    def save(self, conversation_id: Any, state: Any) -> bool:
        key = self._key(conversation_id)
        if not key:
            return False
        bounded = enforce_state_size(state, self.max_bytes)
        now = self._clock()
        with self._lock:
            self._prune(now)
            self._items.pop(key, None)
            self._items[key] = {
                "state": copy.deepcopy(bounded),
                "last_used": now,
            }
            while len(self._items) > self.max_sessions:
                self._items.popitem(last=False)
        return True

    def clear(self, conversation_id: Any) -> None:
        key = self._key(conversation_id)
        if not key:
            return
        with self._lock:
            self._items.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._items.clear()


_default_store: ShortTermMemoryStore | None = None
_store_lock = threading.Lock()


def is_short_term_enabled() -> bool:
    raw = str(os.environ.get(SHORT_TERM_ENV, "true")).strip().lower()
    return raw not in {"0", "false", "no", "off", "disabled"}


def get_short_term_store() -> ShortTermMemoryStore:
    global _default_store
    if _default_store is None:
        with _store_lock:
            if _default_store is None:
                _default_store = ShortTermMemoryStore()
    return _default_store


def reset_short_term_store() -> None:
    global _default_store
    with _store_lock:
        _default_store = None


async def prepare_short_term_state(
    conversation_id: str,
    latest_message: str,
    config: Any,
) -> tuple[dict[str, Any] | None, str]:
    """提取并保存本轮状态；返回本轮应注入的状态与状态标签。

    提取成功且状态非空时本轮注入（首轮/过期后也从当前消息重建并注入）；
    提取失败且没有旧状态时返回 None，让提示词退回完整历史。
    """
    if not is_short_term_enabled():
        return None, "disabled"
    store = get_short_term_store()
    existing = store.get(conversation_id)
    extracted = await extract_short_term_state(
        existing,
        latest_message,
        model=getattr(config, "smart_llm_model", ""),
        provider=getattr(config, "smart_llm_provider", None),
        llm_kwargs=getattr(config, "llm_kwargs", {}) or {},
        token_limit=getattr(config, "smart_token_limit", 65536),
    )
    if extracted is None:
        if existing is None:
            return None, "missing"
        return existing, "used"
    new_state = update_state(existing, extracted)
    if state_is_empty(new_state):
        store.clear(conversation_id)
        return None, ("cleared" if existing is not None else "missing")
    store.save(conversation_id, new_state)
    return new_state, ("used" if existing is not None else "created")
