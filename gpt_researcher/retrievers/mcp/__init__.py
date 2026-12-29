import logging

logger = logging.getLogger(__name__)

try:
    from langchain_mcp_adapters.client import MultiServerMCPClient
    HAS_MCP_ADAPTERS = True
    logger.debug("langchain-mcp-adapters 可用")
    
    from .retriever import MCPRetriever
    __all__ = ["MCPRetriever"]
    logger.debug("MCPRetriever 导入成功")
    
except ImportError as e:
    logger.warning(f"导入 MCPRetriever 失败：{e}")
    MCPRetriever = None
    __all__ = []
except Exception as e:
    logger.error(f"导入 MCPRetriever 时发生未预期错误：{e}")
    MCPRetriever = None
    __all__ = [] 