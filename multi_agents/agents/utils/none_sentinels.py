"""LLM / 人工“none”“no”接受哨兵值的严格解析器。

子串判断（``"None" in response``、``"no" in feedback``）会把
“None of the criteria are met”或“not enough cost data”这类评审意见
误判为通过。这里要求哨兵值完全匹配（允许周围引号 / 空白），
确保真正的关键意见永远不会被当作同意。
"""

from __future__ import annotations


def is_none_accept_response(response: str | None) -> bool:
    """仅当 *response* 恰好为接受哨兵值 ``None`` 时返回 True。

    允许周围空白与一对匹配的 ``'`` / ``"`` 引号（模型常给 token 加引号）。
    空串 / ``None`` 输入不算接受——调用方若想表达“无需评审”，
    应显式传入该状态，而不是依赖空字符串。
    """
    if response is None:
        return False
    if not isinstance(response, str):
        response = str(response)
    text = response.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text.lower() == "none"


def is_human_plan_approval(feedback: str | None) -> bool:
    """仅当 *feedback* 恰好为取消/同意哨兵值 ``no`` 时返回 True。

    人工反馈提示词要求用户在不需修改时回复 ``no``。
    匹配整串（归一化后）可避免把包含字母 ``no`` 的真实修订要求丢掉
    （例如“not enough on evaluation”、“novel methods”）。
    """
    if feedback is None:
        return False
    if not isinstance(feedback, str):
        feedback = str(feedback)
    return feedback.strip().lower() == "no"
