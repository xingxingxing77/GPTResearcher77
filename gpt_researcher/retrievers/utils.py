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

def _registry_names() -> list[str]:
    from ..tools.registry import search_retriever_names

    return search_retriever_names()


# 可用的回退检索器（从注册表取，保持原来的名称列表语义）
VALID_RETRIEVERS = _registry_names()


def get_all_retriever_names():
    """获取所有可用的检索器名称（从注册表取）。"""
    try:
        return _registry_names()
    except Exception as e:
        logger.error(f"获取检索器列表时出错：{e}")
        return VALID_RETRIEVERS
