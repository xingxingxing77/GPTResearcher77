"""GPT Researcher 检索器的工具函数。

本模块提供各类搜索检索器实现共用的辅助函数和常量。
"""

import importlib.util
import logging
import os
import sys

logger = logging.getLogger(__name__)

def check_pkg(pkg: str) -> None:
    """
    检查依赖包是否已安装，未安装则报错。
    
    Args:
        pkg (str): 包名
    
    Raises:
        ImportError: 包未安装时抛出
    """
    if not importlib.util.find_spec(pkg):
        pkg_kebab = pkg.replace("_", "-")
        raise ImportError(
            f"无法导入 {pkg_kebab}。请使用 "
            f"`pip install -U {pkg_kebab}` 安装"
        )

# 可用的回退检索器
VALID_RETRIEVERS = [
    "tavily",
    "groundroute",
    "custom",
    "duckduckgo",
    "searchapi",
    "serper",
    "serpapi",
    "google",
    "searx",
    "bing",
    "brave",
    "arxiv",
    "semantic_scholar",
    "pubmed_central",
    "exa",
    "crw",
    "getxapi",
    "mcp",
    "xquik",
    "openalex",
    "mock"
]

def get_all_retriever_names():
    """
    获取所有可用的检索器名称
    :return: 所有可用检索器名称的列表
    :rtype: list
    """
    try:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        
        # 获取当前目录下的所有条目
        all_items = os.listdir(current_dir)
        
        # 只保留目录，排除 __pycache__
        retrievers = [
            item for item in all_items 
            if os.path.isdir(os.path.join(current_dir, item)) and not item.startswith('__')
        ]
        
        return retrievers
    except Exception as e:
        logger.error(f"获取检索器列表时出错：{e}")
        return VALID_RETRIEVERS
