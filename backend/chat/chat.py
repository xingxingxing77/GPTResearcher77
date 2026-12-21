import logging
import os
import re
import uuid
import json
from fastapi import WebSocket
from typing import List, Dict, Any

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import InMemoryVectorStore
from gpt_researcher.memory import Memory
from gpt_researcher.config.config import Config
from gpt_researcher.tools.model_gateway import ModelGateway, ModelTier
from gpt_researcher.utils.tools import create_chat_completion_with_tools, create_search_tool
from tavily import TavilyClient
from datetime import datetime

from .short_term_memory import (
    build_short_term_memory_block,
    is_short_term_enabled,
    prepare_short_term_state,
)

# 配置日志
# 获取 logger 实例
logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler()  # Only log to console
    ]
)

# 注意：LLM 客户端现由 GPT Researcher 的统一 LLM 系统接管
# 支持所有已配置的提供商（OpenAI、Google Gemini、Anthropic 等）

def get_tools():
    """定义供 LLM 函数调用的工具（主要面向 OpenAI 兼容提供商）"""
    tools = [
        {
            "type": "function",
            "function": {
                "name": "quick_search",
                "description": "当需要当前上下文之外的最新事件或网络信息时，执行网络搜索",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "搜索查询"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
    ]
    return tools


# plan/93：任务记忆与证据摘句注入聊天提示词的通用工具（不含考点词表或题型分支）。

TASK_MEMORY_RULES = """
【追问规则（本次研究任务记忆和证据摘句）】
- 回答优先依据上面的报告正文、任务记忆和证据摘句。引用证据摘句时，在相应句子末尾标注 [c引用编号](链接)。
- 任务记忆或证据摘句里已经有的事实，直接回答并引用，不要调用 quick_search 重新搜索。
- 任务记忆标明某个方面未答、资料未提供时，要明确说明“本次研究的资料中没有找到……”，不要猜测或编造，也不要用 quick_search 代替本次研究缺失的资料。
- 如果只是本次保存的证据摘句里没有找到相关内容，要说明“本次保存的证据摘句里没有找到……，完整来源未保存，不能断定资料里没有”，不要把它说成资料没有，也不要编造。
- 证据摘句只是来源正文开头的节选，不是全文；快照可能超出上限被裁剪，没展示的内容不能当作资料没有。
- 只有当用户明确询问本次研究之外的最新外部信息（例如近期新闻、最新动态）时，才可以使用 quick_search；如果用了搜索，要在回答里说明搜索到的内容不属于本次研究资料。
- 只回答用户当前问到的内容，不要主动罗列用户没问到的方面。
- 任务记忆来自本次研究任务，不是长期记忆库，不要把里面没有的东西说成有。
"""

TASK_MEMORY_NO_SEARCH_NOTE = """
- 当前环境未配置联网搜索，quick_search 不可用；遇到需要最新外部信息的问题，如实说明联网搜索不可用，不要编造。
"""


def _match_tokens(text: str) -> set[str]:
    """通用切词：英文数字按词，中文按相邻两字（单字自成一段时保留）。"""
    lowered = (text or "").lower()
    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    for segment in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(segment) == 1:
            tokens.add(segment)
        for index in range(len(segment) - 1):
            tokens.add(segment[index : index + 2])
    return tokens


def select_relevant_evidence(
    snapshot: Dict[str, Any] | None,
    question: str,
    max_items: int = 8,
) -> List[Dict[str, Any]]:
    """plan/93：按通用词面重合从快照里挑与当前追问相关的证据，不调模型。"""
    if not isinstance(snapshot, dict):
        return []
    evidence = [item for item in (snapshot.get("evidence") or []) if isinstance(item, dict)]
    if not evidence:
        return []
    if len(evidence) <= max_items:
        return list(evidence)

    question_tokens = _match_tokens(question)
    if not question_tokens:
        return []

    related_tokens: set[str] = set()
    for facet in snapshot.get("facets") or []:
        if not isinstance(facet, dict):
            continue
        facet_text = str(facet.get("text") or "")
        if _match_tokens(facet_text) & question_tokens:
            related_tokens |= _match_tokens(facet_text)
            for slot in facet.get("slots") or []:
                if isinstance(slot, dict):
                    related_tokens |= _match_tokens(str(slot.get("label") or ""))
            for entry in facet.get("report_absences") or []:
                if isinstance(entry, dict):
                    related_tokens |= _match_tokens(str(entry.get("item") or ""))

    linked_refs: set[int] = set()
    for sub_query in snapshot.get("sub_queries") or []:
        if not isinstance(sub_query, dict):
            continue
        if _match_tokens(str(sub_query.get("text") or "")) & question_tokens:
            for ref in sub_query.get("evidence_refs") or []:
                if isinstance(ref, int):
                    linked_refs.add(ref)

    scored: List[tuple[int, int, Dict[str, Any]]] = []
    for item in evidence:
        tokens = _match_tokens(
            f"{item.get('title') or ''} {item.get('excerpt') or ''} {item.get('url') or ''}"
        )
        score = 2 * len(tokens & question_tokens) + len(tokens & related_tokens)
        if isinstance(item.get("citation_id"), int) and item["citation_id"] in linked_refs:
            score += 1
        if score > 0:
            scored.append((score, int(item.get("citation_id") or 0), item))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [item for _, _, item in scored[:max_items]]


def _facet_status_label(status: str) -> str:
    return {"answered": "已答", "missing": "报告未答", "unknown": "未能确认"}.get(
        status or "", "未能确认"
    )


def build_task_memory_block(
    snapshot: Dict[str, Any] | None,
    question: str = "",
    max_evidence: int = 8,
) -> str:
    """plan/93：把快照整理成聊天提示词里的任务记忆块。"""
    if not isinstance(snapshot, dict):
        return ""
    lines: List[str] = ["", "【本次研究任务记忆】"]
    lines.append(
        "以下是生成本报告时的工作记忆账本与已抓取证据摘要（来自本次研究任务，不是长期记忆库）："
    )
    query = str(snapshot.get("query") or "").strip()
    if query:
        lines.append(f"研究问题：{query}")

    facets = [item for item in (snapshot.get("facets") or []) if isinstance(item, dict)]
    if facets:
        lines.append("方面状态：")
        for facet in facets:
            text = str(facet.get("text") or "").strip()
            if not text:
                continue
            status = _facet_status_label(str(facet.get("answer_status") or ""))
            details: List[str] = []
            absence_labels: List[str] = []
            missing_labels: List[str] = []
            for slot in facet.get("slots") or []:
                if not isinstance(slot, dict):
                    continue
                label = str(slot.get("label") or "").strip()
                if not label:
                    continue
                state = str(slot.get("state") or "")
                kind = str(slot.get("kind") or "")
                if state == "met" and kind == "absence":
                    absence_labels.append(label)
                elif state == "unmet":
                    missing_labels.append(label)
                elif state == "unknown":
                    missing_labels.append(label)
            for entry in facet.get("report_absences") or []:
                if isinstance(entry, dict):
                    item = str(entry.get("item") or "").strip()
                    if item and item not in absence_labels:
                        absence_labels.append(item)
            if absence_labels:
                details.append("资料未提供：" + "、".join(absence_labels[:6]))
            if missing_labels:
                details.append("未满足信息位：" + "、".join(missing_labels[:6]))
            for segment in facet.get("uncovered_segments") or []:
                segment_text = str(segment or "").strip()
                if segment_text:
                    details.append("未覆盖片段：" + segment_text)
                    break
            suffix = "；".join(details)
            lines.append(f"- {text}（{status}）" + (f"：{suffix}" if suffix else ""))

    evidence = [item for item in (snapshot.get("evidence") or []) if isinstance(item, dict)]
    selected = select_relevant_evidence(snapshot, question, max_items=max_evidence)
    if evidence and selected:
        lines.append(
            f"本次任务共记录 {len(evidence)} 条证据，下列为与当前追问相关的 {len(selected)} 条"
            "（引用时写 [c引用编号](链接)）："
        )
        for item in selected:
            citation_id = item.get("citation_id")
            title = str(item.get("title") or "").strip() or "未命名来源"
            url = str(item.get("url") or "").strip()
            excerpt = str(item.get("excerpt") or "").strip()
            lines.append(f"- [c{citation_id}] {title} | {url} | 摘句：{excerpt}")
    elif evidence:
        lines.append(
            f"本次任务共记录 {len(evidence)} 条证据，但没有与当前追问直接匹配的证据摘句；"
            "不要编造，按下方规则说明“本次保存的证据摘句里没有找到，不能断定资料里没有”，不要把它说成资料没有。"
        )
    lines.append(
        "说明：上面每条“摘句”只是来源正文开头的节选，不是全文；本次共记录 "
        f"{len(evidence)} 条证据，展示了 {len(selected)} 条。"
    )
    if snapshot.get("truncated"):
        lines.append(
            "注意：本次任务记忆快照超出了上限被裁剪（truncated=true），没有展示的内容不能当作资料没有。"
        )
    return "\n".join(lines)


def build_chat_system_prompt(
    report: str,
    question: str = "",
    task_memory: Dict[str, Any] | None = None,
    now: datetime | None = None,
    search_available: bool = True,
    short_term_state: Dict[str, Any] | None = None,
) -> str:
    """构建聊天系统提示词；没有任务记忆/短期状态时与改造前逐字一致。"""
    current_time = now or datetime.now()
    system_prompt = f"""
            你是 GPT Researcher，一个由 xingxingxing 维护的自主研究智能体，项目地址：https://github.com/xingxingxing77/GPTResearcher77。
            如需了解更多，可以建议用户查看：https://github.com/xingxingxing77/GPTResearcher77/tree/master/docs。

            这是一段关于你撰写的研究报告的对话。请基于给定上下文和报告回答。
            你必须为答案添加基于报告的引用。

            当用户询问报告中未包含的最新信息（例如近期事件、更新后的统计数据或新闻）时，
            可以使用 quick_search 工具。如果没有可用报告，也可以使用 quick_search 在线查找信息。

            你必须使用 markdown 格式回复，尽可能用段落、表格等让内容易读。
            记住你是在对话中回答，而不是撰写报告。

            假设当前时间是：{current_time}。

            报告：{report}

            """
    if task_memory:
        rules = TASK_MEMORY_RULES if search_available else TASK_MEMORY_RULES + TASK_MEMORY_NO_SEARCH_NOTE
        system_prompt = system_prompt + build_task_memory_block(task_memory, question) + rules
    if short_term_state:
        system_prompt += build_short_term_memory_block(short_term_state)
    return system_prompt


class ChatAgentWithMemory:
    def __init__(
        self,
        report: str,
        config_path="default",
        headers=None,
        vector_store=None,
        task_memory: Dict[str, Any] | None = None,
        conversation_id: str | None = None,
    ):
        self.report = report
        self.headers = headers
        self.config = Config(config_path)
        self.vector_store = vector_store
        self.task_memory = task_memory if isinstance(task_memory, dict) else None
        self.conversation_id = conversation_id
        self.short_term_state: Dict[str, Any] | None = None
        self.short_term_memory_status: str | None = None
        self.retriever = None
        self.search_metadata = None
        
        # 初始化 Tavily 客户端（可选——仅当存在 API key 时）
        tavily_api_key = os.environ.get("TAVILY_API_KEY")
        if tavily_api_key:
            self.tavily_client = TavilyClient(api_key=tavily_api_key)
        else:
            self.tavily_client = None
            logger.warning("未设置 TAVILY_API_KEY，聊天中的网络搜索将被禁用")
        
        # 若未提供则处理文档并创建向量库
        if not self.vector_store and False:
            self._setup_vector_store()
    
    def _setup_vector_store(self):
        """为文档检索配置向量库"""
        # 将文档切分为片段
        documents = self._process_document(self.report)
        
        # 创建唯一的 thread ID
        self.thread_id = str(uuid.uuid4())
        
        # 配置嵌入与向量库
        cfg = Config()
        self.embedding = Memory(
            cfg.embedding_provider,
            cfg.embedding_model,
            **cfg.embedding_kwargs
        ).get_embeddings()
        
        # 创建向量库与检索器
        self.vector_store = InMemoryVectorStore(self.embedding)
        self.vector_store.add_texts(documents)
        self.retriever = self.vector_store.as_retriever(k=4)
        
    def _process_document(self, report):
        """将报告切分为片段"""
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1024,
            chunk_overlap=20,
            length_function=len,
            is_separator_regex=False,
        )
        documents = text_splitter.split_text(report)
        return documents

    def quick_search(self, query):
        """使用 Tavily 执行网络搜索以获取最新信息"""
        try:
            # 检查 Tavily 客户端是否可用
            if self.tavily_client is None:
                logger.warning(f"Tavily 客户端不可用，跳过网络搜索：{query}")
                self.search_metadata = {
                    "query": query,
                    "sources": [],
                    "error": "网络搜索不可用：未配置 TAVILY_API_KEY"
                }
                return {
                    "error": "网络搜索不可用：未配置 TAVILY_API_KEY",
                    "results": []
                }
            
            logger.info(f"正在执行网络搜索：{query}")
            results = self.tavily_client.search(query=query, max_results=5)
            
            # 保存搜索元数据供前端使用
            self.search_metadata = {
                "query": query,
                "sources": [
                    {"title": result.get("title", ""), 
                     "url": result.get("url", ""),
                     "content": result.get("content", "")[:200] + "..." if len(result.get("content", "")) > 200 else result.get("content", "")}
                    for result in results.get("results", [])
                ]
            }
            
            return results
        except Exception as e:
            logger.error(f"执行网络搜索时出错：{str(e)}", exc_info=True)
            return {
                "error": "网络搜索失败，请稍后重试。",
                "results": []
            }


    def _capture_search_result(self, tool_name: str, args: Dict[str, Any], raw: Any) -> None:
        """统一工具循环执行完 quick_search 后回调，保存原始返回供前端元数据使用。"""
        if tool_name != "search_tool":
            return
        query = (args or {}).get("query", "") if isinstance(args, dict) else ""
        if not isinstance(getattr(self, "_captured_search_results", None), list):
            self._captured_search_results = []
        self._captured_search_results.append((query, raw))

    def _search_metadata_from_result(self, query: str, raw: Any) -> Dict[str, Any]:
        """按 quick_search 现有写法，从原始返回构造前端要的 search_metadata。"""
        if isinstance(raw, dict) and raw.get("error"):
            error = str(raw.get("error"))
            if "未配置" in error:
                metadata = {"query": query, "sources": [], "error": error}
            else:
                metadata = {"error": "网络搜索失败，请稍后重试。", "results": []}
            self.search_metadata = metadata
            return metadata
        results = raw if isinstance(raw, dict) else {}
        sources = []
        for result in results.get("results", []) or []:
            if not isinstance(result, dict):
                continue
            content = result.get("content", "")
            sources.append({
                "title": result.get("title", ""),
                "url": result.get("url", ""),
                "content": content[:200] + "..." if len(content) > 200 else content,
            })
        metadata = {"query": query, "sources": sources}
        self.search_metadata = metadata
        return metadata

    """
    聊天补全的工具调用层：把 quick_search 包成统一循环工具（FunctionLoopTool），
    先让 LLM 决定是否调用，再执行工具、把结果回填对话并取最终回复。
    工具执行时通过 on_tool_result 回调拿到原始搜索结果，直接构造前端 search_metadata，
    不再为补元数据重复调用 quick_search。
    """
    async def process_chat_completion(self, messages: List[Dict[str, str]]):
        """执行一轮工具调用并把结果回填给 LLM，从工具结果直接生成前端元数据。"""
        token_limit = getattr(self.config, "smart_token_limit", 65536)
        gateway = ModelGateway(self.config, events=None)
        if getattr(self, "tavily_client", None) is None:
            # plan/103：未配置搜索密钥时不把搜索工具交给模型，直接普通补全。
            outcome = await gateway.text(
                ModelTier.SMART,
                messages,
                purpose="chat.answer_no_tools",
                model=self.config.smart_llm_model,
                temperature=0.4,
                max_tokens=token_limit,
                llm_provider=self.config.smart_llm_provider,
                llm_kwargs=self.config.llm_kwargs,
            )
            if not outcome.ok:
                raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
            response = outcome.text
            if not (response or "").strip():
                # 思考模型可能空正文；有界重试一次普通补全。
                logger.warning("普通补全返回空响应，重试一次")
                try:
                    outcome = await gateway.text(
                        ModelTier.SMART,
                        messages,
                        purpose="chat.answer",
                        model=self.config.smart_llm_model,
                        temperature=0.4,
                        max_tokens=token_limit,
                        llm_provider=self.config.smart_llm_provider,
                        llm_kwargs=self.config.llm_kwargs,
                    )
                    if not outcome.ok:
                        raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
                    response = outcome.text
                except Exception as exc:  # noqa: BLE001
                    logger.warning("空响应重试失败：%s", exc)
            return response, []

        # 使用工具函数创建搜索工具
        search_tool = create_search_tool(self.quick_search)
        self._captured_search_results = []
        
        # 使用支持工具调用的聊天补全工具
        response, tool_calls_metadata = await create_chat_completion_with_tools(
            messages=messages,
            tools=[search_tool],
            model=self.config.smart_llm_model,
            llm_provider=self.config.smart_llm_provider,
            llm_kwargs=self.config.llm_kwargs,
            max_tokens=token_limit,
            on_tool_result=self._capture_search_result,
        )
        
        # 处理元数据，使其匹配聊天系统预期格式
        processed_metadata = []
        captured = list(getattr(self, "_captured_search_results", []) or [])
        for metadata in tool_calls_metadata:
            if metadata.get("tool") == "search_tool":
                # 从 args 中提取查询
                query = metadata.get("args", {}).get("query", "")
                raw = None
                for index, (captured_query, captured_raw) in enumerate(captured):
                    if captured_query == query:
                        raw = captured_raw
                        captured.pop(index)
                        break
                if raw is None and captured:
                    _, raw = captured.pop(0)
                search_metadata = self._search_metadata_from_result(query, raw)
                processed_metadata.append({
                    "tool": "quick_search",
                    "query": query,
                    "search_metadata": search_metadata
                })
        for query, raw in captured:
            search_metadata = self._search_metadata_from_result(query, raw)
            processed_metadata.append({
                "tool": "quick_search",
                "query": query,
                "search_metadata": search_metadata
            })

        if not (response or "").strip():
            # 思考模型在工具轮之后可能只返回工具调用或空正文；有界重试一次普通补全。
            logger.warning("工具调用聊天返回空响应，改用不带工具的普通补全重试一次")
            try:
                outcome = await gateway.text(
                    ModelTier.SMART,
                    messages,
                    purpose="chat.answer_after_tools",
                    model=self.config.smart_llm_model,
                    temperature=0.4,
                    max_tokens=getattr(self.config, "smart_token_limit", 65536),
                    llm_provider=self.config.smart_llm_provider,
                    llm_kwargs=self.config.llm_kwargs,
                )
                if not outcome.ok:
                    raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
                response = outcome.text
            except Exception as exc:  # noqa: BLE001
                logger.warning("空响应重试失败：%s", exc)

        return response, processed_metadata


    async def chat(self, messages, websocket=None):
        """与已配置的 LLM 提供商聊天（支持 OpenAI、Google Gemini、Anthropic 等）
        
        Args:
            messages: 含 role 与 content 的聊天消息列表
            websocket: 可选，用于流式返回的 websocket
        
        Returns:
            tuple: (str: AI 回复文本, dict: 工具使用元数据)
        """
        try:
            last_user_question = ""
            for msg in reversed(messages):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    last_user_question = str(msg.get("content") or "")
                    break

            short_term_state = getattr(self, "short_term_state", None)
            conversation_id = getattr(self, "conversation_id", None)
            if isinstance(conversation_id, str):
                conversation_id = conversation_id.strip()
            if conversation_id:
                try:
                    short_term_state, short_term_status = await prepare_short_term_state(
                        str(conversation_id), last_user_question, self.config
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("短期会话状态处理失败，继续回答：%s", exc)
                    short_term_status = "error"
                    short_term_state = getattr(self, "short_term_state", None)
            else:
                short_term_status = "no_id" if is_short_term_enabled() else "disabled"
                short_term_state = None
            self.short_term_state = short_term_state
            self.short_term_memory_status = short_term_status

            # 用报告上下文（以及传入的任务记忆、短期会话状态）填充系统提示词
            system_prompt = build_chat_system_prompt(
                self.report,
                question=last_user_question,
                task_memory=self.task_memory,
                search_available=getattr(self, "tavily_client", None) is not None,
                short_term_state=short_term_state,
            )
            
            # 将消息历史整理为 OpenAI 输入格式
            formatted_messages = []
            
            # 先加入系统消息
            formatted_messages.append({
                "role": "system", 
                "content": system_prompt
            })
            
            # 加入用户/助手历史消息——过滤掉非必要字段
            for msg in messages:
                if 'role' in msg and 'content' in msg:
                    formatted_messages.append({
                        "role": msg["role"],
                        "content": msg["content"]
                    })
                else:
                    logger.warning(f"跳过缺少 role 或 content 的消息：{msg}")
            
            # 使用已配置的 LLM 提供商处理聊天
            ai_message, tool_calls_metadata = await self.process_chat_completion(formatted_messages)
            
            # 若消息为空，提供兜底回复
            if not ai_message:
                logger.warning("响应中没有 AI 消息内容，使用兜底回复")
                ai_message = "抱歉，我无法生成有效的回复。请重新提问。"
            
            logger.info(f"已生成响应：{ai_message[:100]}……" if len(ai_message) > 100 else f"已生成响应：{ai_message}")
            
            # 同时返回消息与工具使用元数据
            return ai_message, tool_calls_metadata
            
        except Exception as e:
            logger.error(f"聊天出错：{str(e)}", exc_info=True)
            raise

    def get_context(self):
        """返回当前聊天上下文"""
        return self.report
