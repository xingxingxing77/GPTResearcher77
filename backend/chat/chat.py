import logging
import os
import uuid
import json
from fastapi import WebSocket
from typing import List, Dict, Any

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import InMemoryVectorStore
from gpt_researcher.memory import Memory
from gpt_researcher.config.config import Config
from gpt_researcher.utils.llm import create_chat_completion
from gpt_researcher.utils.tools import create_chat_completion_with_tools, create_search_tool
from tavily import TavilyClient
from datetime import datetime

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
                "description": "Search for current events or online information when you need new knowledge that doesn't exist in the current context",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The search query"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
    ]
    return tools

class ChatAgentWithMemory:
    def __init__(
        self,
        report: str,
        config_path="default",
        headers=None,
        vector_store=None
    ):
        self.report = report
        self.headers = headers
        self.config = Config(config_path)
        self.vector_store = vector_store
        self.retriever = None
        self.search_metadata = None
        
        # 初始化 Tavily 客户端（可选——仅当存在 API key 时）
        tavily_api_key = os.environ.get("TAVILY_API_KEY")
        if tavily_api_key:
            self.tavily_client = TavilyClient(api_key=tavily_api_key)
        else:
            self.tavily_client = None
            logger.warning("TAVILY_API_KEY not set - web search in chat will be disabled")
        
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
                logger.warning(f"Tavily client not available, skipping web search for: {query}")
                self.search_metadata = {
                    "query": query,
                    "sources": [],
                    "error": "Web search is disabled - TAVILY_API_KEY not configured"
                }
                return {
                    "error": "Web search is disabled - TAVILY_API_KEY not configured",
                    "results": []
                }
            
            logger.info(f"Performing web search for: {query}")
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
            logger.error(f"Error performing web search: {str(e)}", exc_info=True)
            return {
                "error": str(e),
                "results": []
            }


    async def process_chat_completion(self, messages: List[Dict[str, str]]):
        """使用已配置的 LLM 提供商处理聊天补全，支持工具调用"""
                # 使用工具函数创建搜索工具
        search_tool = create_search_tool(self.quick_search)
        
        # 使用支持工具调用的聊天补全工具
        response, tool_calls_metadata = await create_chat_completion_with_tools(
            messages=messages,
            tools=[search_tool],
            model=self.config.smart_llm_model,
            llm_provider=self.config.smart_llm_provider,
            llm_kwargs=self.config.llm_kwargs,
        )
        
        # 处理元数据，使其匹配聊天系统预期格式
        processed_metadata = []
        for metadata in tool_calls_metadata:
            if metadata.get("tool") == "search_tool":
                # 从 args 中提取查询
                query = metadata.get("args", {}).get("query", "")
                
                # 再次触发搜索以获取元数据（搜索已由 LangChain 执行）
                if query:
                    self.quick_search(query)  # This populates self.search_metadata
                    
                processed_metadata.append({
                    "tool": "quick_search",
                    "query": query,
                    "search_metadata": self.search_metadata
                })
        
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
            
            # 用报告上下文填充系统提示词
            system_prompt = f"""
            You are GPT Researcher, an autonomous research agent maintained by xingxingxing at https://github.com/xingxingxing77/GPTResearcher77. 
            To learn more about GPT Researcher you can suggest to check out: https://github.com/xingxingxing77/GPTResearcher77/tree/master/docs.
            
            This is a chat about a research report that you created. Answer based on the given context and report.
            You must include citations to your answer based on the report.
            
            You may use the quick_search tool when the user asks about information that might require current data 
            not found in the report, such as recent events, updated statistics, or news. If there's no report available,
            you can use the quick_search tool to find information online.
            
            You must respond in markdown format. You must make it readable with paragraphs, tables, etc when possible. 
            Remember that you're answering in a chat not a report.
            
            Assume the current time is: {datetime.now()}.
            
            Report: {self.report}
            
            """
            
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
                    logger.warning(f"Skipping message with missing role or content: {msg}")
            
            # 使用已配置的 LLM 提供商处理聊天
            ai_message, tool_calls_metadata = await self.process_chat_completion(formatted_messages)
            
            # 若消息为空，提供兜底回复
            if not ai_message:
                logger.warning("No AI message content found in response, using fallback message")
                ai_message = "I apologize, but I couldn't generate a proper response. Please try asking your question again."
            
            logger.info(f"Generated response: {ai_message[:100]}..." if len(ai_message) > 100 else f"Generated response: {ai_message}")
            
            # 同时返回消息与工具使用元数据
            return ai_message, tool_calls_metadata
            
        except Exception as e:
            logger.error(f"Error in chat: {str(e)}", exc_info=True)
            raise

    def get_context(self):
        """返回当前聊天上下文"""
        return self.report
