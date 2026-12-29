import asyncio
import logging
from typing import List, Dict, Any, Optional

try:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    HAS_MCP_ADAPTERS = True
except ImportError:
    HAS_MCP_ADAPTERS = False

from ...mcp.client import MCPClientManager
from ...tools.adapters.search import ErrorSignalMixin
from ...tools.contract import ToolStatus
from ...mcp.tool_selector import MCPToolSelector
from ...mcp.research import MCPResearchSkill
from ...mcp.streaming import MCPStreamer

logger = logging.getLogger(__name__)


class MCPRetriever(ErrorSignalMixin):

    def __init__(
        self, 
        query: str, 
        headers: Optional[Dict[str, str]] = None,
        query_domains: Optional[List[str]] = None,
        websocket=None,
        researcher=None,
        **kwargs
    ):
        self.query = query
        self.headers = headers or {}
        self.query_domains = query_domains or []
        self.websocket = websocket
        self.researcher = researcher
        self._reset_outcome()
        
        self.mcp_configs = self._get_mcp_configs()
        self.cfg = self._get_config()
        
        self.client_manager = MCPClientManager(self.mcp_configs)
        self.tool_selector = MCPToolSelector(self.cfg, self.researcher)
        self.mcp_researcher = MCPResearchSkill(self.cfg, self.researcher)
        self.streamer = MCPStreamer(self.websocket, events=getattr(self.researcher, "events", None))
        
        self._all_tools_cache = None
        
        if self.mcp_configs:
            self.streamer.stream_log_sync(f"🔧 正在为查询初始化 MCP 检索器：{self.query}")
            self.streamer.stream_log_sync(f"🔧 找到 {len(self.mcp_configs)} 个 MCP 服务器配置")
        else:
            logger.error("未找到任何 MCP 服务器配置。检索器在搜索时会失败。")
            self.streamer.stream_log_sync("❌ 严重：未找到任何 MCP 服务器配置，请查阅文档。")

    def _get_mcp_configs(self) -> List[Dict[str, Any]]:
        if self.researcher and hasattr(self.researcher, 'mcp_configs'):
            return self.researcher.mcp_configs or []
        return []

    def _get_config(self):
        if self.researcher and hasattr(self.researcher, 'cfg'):
            return self.researcher.cfg
        
        logger.error("researcher 实例中未找到配置。MCPRetriever 需要带 cfg 属性的 researcher 实例。")
        raise ValueError("MCPRetriever 需要带 cfg 属性（含 LLM 配置）的 researcher 实例")

    async def search_async(self, max_results: int = 10) -> List[Dict[str, str]]:
        self._reset_outcome()
        if not self.mcp_configs:
            error_msg = "没有可用的 MCP 服务器配置。请向 GPTResearcher 传入 mcp_configs 参数。"
            logger.error(error_msg)
            await self.streamer.stream_error("缺少服务器配置，MCP 检索器无法继续。")
            self.last_outcome = ToolStatus.NOT_CONFIGURED
            return []
            
        logger.info(f"MCPRetriever.search_async 被调用，查询：{self.query}")
            
        try:
            await self.streamer.stream_stage_start("阶段 1", "获取所有可用 MCP 工具")
            all_tools = await self._get_all_tools()
            
            if not all_tools:
                await self.streamer.stream_warning("没有可用的 MCP 工具，跳过 MCP 研究")
                return self._empty()
            
            await self.streamer.stream_stage_start("阶段 2", "挑选最相关的工具")
            selected_tools = await self.tool_selector.select_relevant_tools(self.query, all_tools, max_tools=3)
            
            if not selected_tools:
                await self.streamer.stream_warning("未选出相关工具，跳过 MCP 研究")
                return self._empty()
            
            await self.streamer.stream_stage_start("阶段 3", "使用选中的工具开展研究")
            results = await self.mcp_researcher.conduct_research_with_tools(self.query, selected_tools)
            
            if len(results) > max_results:
                logger.info(f"将 {len(results)} 条 MCP 结果限制为 {max_results} 条")
                results = results[:max_results]
            
            logger.info(f"MCPRetriever 返回 {len(results)} 条结果")
            
            total_content_length = sum(len(result.get("body", "")) for result in results)
            await self.streamer.stream_research_results(len(results), total_content_length)
            
            if results:
                for i, result in enumerate(results[:3]):
                    title = result.get("title", "无标题")
                    url = result.get("href", "无 URL")
                    content = result.get("body", "")
                    content_length = len(content)
                    content_sample = content[:400] + "..." if len(content) > 400 else content
                    
                    logger.debug(f"结果 {i+1}/{len(results)}：'{title}'")
                    logger.debug(f"URL：{url}")
                    logger.debug(f"内容（{content_length:,} 字符）：{content_sample}")
                    
                if len(results) > 3:
                    remaining_results = len(results) - 3
                    remaining_content = sum(len(result.get("body", "")) for result in results[3:])
                    logger.debug(f"…… 另有 {remaining_results} 条结果（{remaining_content:,} 字符）")
                    
            return results or self._empty()
            
        except Exception as e:
            logger.error(f"MCP 搜索出错：{e}")
            await self.streamer.stream_error(f"MCP 搜索出错：{str(e)}")
            return self._fail(e)
        finally:
            try:
                await self.client_manager.close_client()
            except Exception as e:
                logger.error(f"清理客户端时出错：{e}")

    def search(self, max_results: int = 10) -> List[Dict[str, str]]:
        self._reset_outcome()
        if not self.mcp_configs:
            error_msg = "没有可用的 MCP 服务器配置。请向 GPTResearcher 传入 mcp_configs 参数。"
            logger.error(error_msg)
            self.streamer.stream_log_sync("❌ 缺少服务器配置，MCP 检索器无法继续。")
            self.last_outcome = ToolStatus.NOT_CONFIGURED
            return []
            
        logger.info(f"MCPRetriever.search 被调用，查询：{self.query}")
        
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise RuntimeError(
                "MCPRetriever.search() 不能在运行中的事件循环里同步调用，请改用 await search_async()"
            )

        try:
            results = asyncio.run(self.search_async(max_results))
            return results
        except Exception as e:
            logger.error(f"MCP 搜索出错：{e}")
            self.streamer.stream_log_sync(f"❌ MCP 搜索出错：{str(e)}")
            return self._fail(e)

    async def _get_all_tools(self) -> List:
        if self._all_tools_cache is not None:
            return self._all_tools_cache
            
        try:
            all_tools = await self.client_manager.get_all_tools()
            
            if all_tools:
                await self.streamer.stream_log(f"📋 已从 MCP 服务器加载 {len(all_tools)} 个工具")
                self._all_tools_cache = all_tools
                return all_tools
            else:
                await self.streamer.stream_warning("MCP 服务器没有可用工具")
                return []
                
        except Exception as e:
            logger.error(f"获取 MCP 工具时出错：{e}")
            await self.streamer.stream_error(f"获取 MCP 工具时出错：{str(e)}")
            return [] 
