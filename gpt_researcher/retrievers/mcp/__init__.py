"""
MCP 检索器模块

本模块只包含 MCP 检索器的实现。
核心 MCP 功能已移至 gpt_researcher.mcp 模块。
"""
import logging

logger = logging.getLogger(__name__)

try:
    # 检查 langchain-mcp-adapters 是否可用
    from langchain_mcp_adapters.client import MultiServerMCPClient
    HAS_MCP_ADAPTERS = True
    logger.debug("langchain-mcp-adapters 可用")
    
    # 导入检索器
    from .retriever import MCPRetriever
    __all__ = ["MCPRetriever"]
    logger.debug("MCPRetriever 导入成功")
    
except ImportError as e:
    # 记录具体导入错误，便于排查
    logger.warning(f"导入 MCPRetriever 失败：{e}")
    # MCP 包未安装或其他导入错误时，提供占位值
    MCPRetriever = None
    __all__ = []
except Exception as e:
    # 捕获其他可能发生的异常
    logger.error(f"导入 MCPRetriever 时发生未预期错误：{e}")
    MCPRetriever = None
    __all__ = [] 