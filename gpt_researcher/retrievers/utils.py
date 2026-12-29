
import importlib.util
import logging
import os
import sys

logger = logging.getLogger(__name__)

def check_pkg(pkg: str) -> None:
    if not importlib.util.find_spec(pkg):
        pkg_kebab = pkg.replace("_", "-")
        raise ImportError(
            f"无法导入 {pkg_kebab}。请使用 "
            f"`pip install -U {pkg_kebab}` 安装"
        )

def _registry_names() -> list[str]:
    from ..tools.registry import search_retriever_names

    return search_retriever_names()


VALID_RETRIEVERS = _registry_names()


def get_all_retriever_names():
    try:
        return _registry_names()
    except Exception as e:
        logger.error(f"获取检索器列表时出错：{e}")
        return VALID_RETRIEVERS
