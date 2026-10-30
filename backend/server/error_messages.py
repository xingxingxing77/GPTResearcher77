"""将异常转换为用户可见的中文提示。

原始异常由调用方写入日志，界面只展示这里返回的中文文案。
"""

import asyncio
import json
import re

from fastapi import HTTPException

_CJK = re.compile(r"[\u4e00-\u9fff]")

_TYPE_MESSAGES = {
    "RateLimitError": "请求过于频繁，请稍后重试。",
    "AuthenticationError": "认证失败，请检查 API 密钥配置。",
    "PermissionDeniedError": "权限不足，无法执行此操作。",
    "APIConnectionError": "无法连接外部服务，请检查网络或服务配置。",
    "ConnectError": "无法连接外部服务，请检查网络或服务配置。",
    "TimeoutException": "操作超时，请稍后重试。",
    "ReadTimeout": "读取超时，请稍后重试。",
    "ValueError": "输入内容无效，请检查后重试。",
    "KeyError": "缺少必要的配置或字段。",
}


def _has_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


def friendly_error(error: BaseException) -> str:
    """返回不包含第三方英文原文的中文错误提示。"""
    if isinstance(error, asyncio.TimeoutError):
        return "操作超时，请稍后重试。"
    if isinstance(error, json.JSONDecodeError):
        return "消息格式无效，请检查请求内容。"
    if isinstance(error, FileNotFoundError):
        return "文件不存在。"
    if isinstance(error, PermissionError):
        return "没有权限执行此操作。"
    if isinstance(error, (ConnectionError, OSError)):
        return "网络连接异常，请检查网络后重试。"
    if isinstance(error, HTTPException):
        detail = error.detail
        if isinstance(detail, str) and _has_cjk(detail):
            return detail
        return "请求处理失败，请稍后重试。"

    type_name = type(error).__name__
    for known_type, message in _TYPE_MESSAGES.items():
        if known_type in type_name:
            return message
    return f"操作失败（{type_name}）。详情已写入服务端日志。"
