"""
基于 MCP 的研究检索器

使用 Model Context Protocol (MCP) 工具开展智能研究的检索器。
该检索器采用两阶段流程：
1. 工具选择：LLM 从所有可用 MCP 工具中选出 2-3 个最相关的工具
2. 研究执行：LLM 使用选中的工具开展智能研究
"""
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
    """
    GPT Researcher 的 Model Context Protocol (MCP) 检索器。
    
    该检索器采用两阶段流程：
    1. 工具选择：LLM 从所有可用 MCP 工具中选出 2-3 个最相关的工具
    2. 研究执行：绑定工具后的 LLM 开展智能研究
    
    相比调用全部工具，这种方式更高效，研究结果也更精准。
    
    检索器需要一个 researcher 实例，以访问：
    - mcp_configs: MCP 服务器配置列表
    - cfg: 包含 LLM 设置与参数的配置对象
    - add_costs: 用于统计研究成本的方法
    """

    def __init__(
        self, 
        query: str, 
        headers: Optional[Dict[str, str]] = None,
        query_domains: Optional[List[str]] = None,
        websocket=None,
        researcher=None,
        **kwargs
    ):
        """
        初始化 MCP 检索器。
        
        Args:
            query (str): 搜索查询字符串。
            headers (dict, optional): 包含 MCP 配置的请求头。
            query_domains (list, optional): 搜索域名列表（MCP 中不使用）。
            websocket: 用于流式日志的 WebSocket。
            researcher: 含 mcp_configs 与 cfg 的研究者实例。
            **kwargs: 其他参数（仅作兼容）。
        """
        self.query = query
        self.headers = headers or {}
        self.query_domains = query_domains or []
        self.websocket = websocket
        self.researcher = researcher
        self._reset_outcome()
        
        # 从 researcher 实例中提取 mcp_configs 与配置
        self.mcp_configs = self._get_mcp_configs()
        self.cfg = self._get_config()
        
        # 初始化各模块化组件
        self.client_manager = MCPClientManager(self.mcp_configs)
        self.tool_selector = MCPToolSelector(self.cfg, self.researcher)
        self.mcp_researcher = MCPResearchSkill(self.cfg, self.researcher)
        self.streamer = MCPStreamer(self.websocket, events=getattr(self.researcher, "events", None))
        
        # 初始化缓存
        self._all_tools_cache = None
        
        # 记录初始化信息
        if self.mcp_configs:
            self.streamer.stream_log_sync(f"🔧 正在为查询初始化 MCP 检索器：{self.query}")
            self.streamer.stream_log_sync(f"🔧 找到 {len(self.mcp_configs)} 个 MCP 服务器配置")
        else:
            logger.error("未找到任何 MCP 服务器配置。检索器在搜索时会失败。")
            self.streamer.stream_log_sync("❌ 严重：未找到任何 MCP 服务器配置，请查阅文档。")

    def _get_mcp_configs(self) -> List[Dict[str, Any]]:
        """
        从 researcher 实例中获取 MCP 配置。
        
        Returns:
            List[Dict[str, Any]]: MCP 服务器配置列表。
        """
        if self.researcher and hasattr(self.researcher, 'mcp_configs'):
            return self.researcher.mcp_configs or []
        return []

    def _get_config(self):
        """
        从 researcher 实例中获取配置。
        
        Returns:
            Config: 包含 LLM 设置的配置对象。
        """
        if self.researcher and hasattr(self.researcher, 'cfg'):
            return self.researcher.cfg
        
        # 拿不到配置属于严重错误
        logger.error("researcher 实例中未找到配置。MCPRetriever 需要带 cfg 属性的 researcher 实例。")
        raise ValueError("MCPRetriever 需要带 cfg 属性（含 LLM 配置）的 researcher 实例")

    async def search_async(self, max_results: int = 10) -> List[Dict[str, str]]:
        """
        使用 MCP 工具与智能两阶段流程执行异步搜索。
        
        Args:
            max_results: 返回结果的最大数量。
            
        Returns:
            List[Dict[str, str]]: 搜索结果。
        """
        self._reset_outcome()
        # 检查是否有服务器配置
        if not self.mcp_configs:
            error_msg = "没有可用的 MCP 服务器配置。请向 GPTResearcher 传入 mcp_configs 参数。"
            logger.error(error_msg)
            await self.streamer.stream_error("缺少服务器配置，MCP 检索器无法继续。")
            self.last_outcome = ToolStatus.NOT_CONFIGURED
            return []  # 返回空而不是抛异常，以便研究流程继续
            
        # 记录日志，便于调试集成流程
        logger.info(f"MCPRetriever.search_async 被调用，查询：{self.query}")
            
        try:
            # 阶段 1：获取所有可用工具
            await self.streamer.stream_stage_start("阶段 1", "获取所有可用 MCP 工具")
            all_tools = await self._get_all_tools()
            
            if not all_tools:
                await self.streamer.stream_warning("没有可用的 MCP 工具，跳过 MCP 研究")
                return self._empty()
            
            # 阶段 2：选出最相关的工具
            await self.streamer.stream_stage_start("阶段 2", "挑选最相关的工具")
            selected_tools = await self.tool_selector.select_relevant_tools(self.query, all_tools, max_tools=3)
            
            if not selected_tools:
                await self.streamer.stream_warning("未选出相关工具，跳过 MCP 研究")
                return self._empty()
            
            # 阶段 3：用选中的工具开展研究
            await self.streamer.stream_stage_start("阶段 3", "使用选中的工具开展研究")
            results = await self.mcp_researcher.conduct_research_with_tools(self.query, selected_tools)
            
            # 限制结果数量
            if len(results) > max_results:
                logger.info(f"将 {len(results)} 条 MCP 结果限制为 {max_results} 条")
                results = results[:max_results]
            
            # 记录结果摘要及实际内容样例
            logger.info(f"MCPRetriever 返回 {len(results)} 条结果")
            
            # 统计总内容长度用于摘要
            total_content_length = sum(len(result.get("body", "")) for result in results)
            await self.streamer.stream_research_results(len(results), total_content_length)
            
            # 记录详细内容样例，便于排查
            if results:
                # 展示前几条结果的样例
                for i, result in enumerate(results[:3]):  # 展示前 3 条结果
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
            # 搜索结束后确保清理客户端
            try:
                await self.client_manager.close_client()
            except Exception as e:
                logger.error(f"清理客户端时出错：{e}")

    def search(self, max_results: int = 10) -> List[Dict[str, str]]:
        """
        使用 MCP 工具与智能两阶段流程执行搜索。
        
        这是 GPT Researcher 所需的同步接口，内部封装 search_async。
        
        Args:
            max_results: 返回结果的最大数量。
            
        Returns:
            List[Dict[str, str]]: 搜索结果。
        """
        self._reset_outcome()
        # 检查是否有服务器配置
        if not self.mcp_configs:
            error_msg = "没有可用的 MCP 服务器配置。请向 GPTResearcher 传入 mcp_configs 参数。"
            logger.error(error_msg)
            self.streamer.stream_log_sync("❌ 缺少服务器配置，MCP 检索器无法继续。")
            self.last_outcome = ToolStatus.NOT_CONFIGURED
            return []  # 返回空而不是抛异常，以便研究流程继续
            
        # 记录日志，便于调试集成流程
        logger.info(f"MCPRetriever.search 被调用，查询：{self.query}")
        
        try:
            # 正确处理异步/同步边界
            try:
                # 尝试获取当前事件循环
                loop = asyncio.get_running_loop()
                # 处于异步上下文时，需要调度该协程
                # 这里稍作变通：创建任务并让它运行
                import concurrent.futures
                import threading
                
                # 在单独线程中创建新的事件循环
                def run_in_thread():
                    new_loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(new_loop)
                    try:
                        result = new_loop.run_until_complete(self.search_async(max_results))
                        return result
                    finally:
                        # 加强 MCP 连接的清理流程
                        try:
                            # 取消所有待处理任务（带超时）
                            pending = asyncio.all_tasks(new_loop)
                            for task in pending:
                                task.cancel()
                            
                            # 等待被取消的任务完成（带超时）
                            if pending:
                                try:
                                    new_loop.run_until_complete(
                                        asyncio.wait_for(
                                            asyncio.gather(*pending, return_exceptions=True),
                                            timeout=5.0  # 清理超时 5 秒
                                        )
                                    )
                                except asyncio.TimeoutError:
                                    logger.debug("清理任务时超时，继续……")
                                except Exception:
                                    pass  # 忽略其他清理错误
                        except Exception:
                            pass  # 忽略清理错误
                        finally:
                            try:
                                # 给事件循环一点时间完成最后的清理
                                import time
                                time.sleep(0.1)
                                
                                # 强制垃圾回收，清理残余引用
                                import gc
                                gc.collect()
                                
                                # 再给 HTTP 客户端一点时间完成清理
                                time.sleep(0.2)
                                
                                # 关闭事件循环
                                if not new_loop.is_closed():
                                    new_loop.close()
                            except Exception:
                                pass  # 忽略关闭错误
                
                # 在线程池中执行，避免阻塞主事件循环
                with concurrent.futures.ThreadPoolExecutor() as executor:
                    future = executor.submit(run_in_thread)
                    results = future.result(timeout=300)  # 超时 5 分钟
                    
            except RuntimeError:
                # 没有运行中的事件循环，可以直接执行
                results = asyncio.run(self.search_async(max_results))
            
            return results
            
        except Exception as e:
            logger.error(f"MCP 搜索出错：{e}")
            self.streamer.stream_log_sync(f"❌ MCP 搜索出错：{str(e)}")
            # 返回空结果而不是抛异常，以便研究流程继续
            return self._fail(e)

    async def _get_all_tools(self) -> List:
        """
        获取 MCP 服务器上所有可用工具。
        
        Returns:
            List: 所有可用的 MCP 工具
        """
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
