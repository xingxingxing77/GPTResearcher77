DEFAULT_MAX_PLAN_REVISIONS = 3

NO_FEEDBACK_TOKENS = frozenset({
    "no",
    "none",
    "无",
    "没有",
    "无反馈",
    "没有反馈",
    "不需要",
    "不用",
    "否",
    "无需",
})


def is_no_feedback(text) -> bool:
    """判断人工反馈是否明确表示“无反馈”，只做整句精确匹配。"""
    if not isinstance(text, str):
        return False
    normalized = text.strip().lower().strip("。.!！?？ ")
    return normalized in NO_FEEDBACK_TOKENS


class MaxPlanRevisionsExceededError(RuntimeError):
    """人工反馈次数超过配置的规划上限时抛出。"""


def route_human_feedback(review, max_plan_revisions=DEFAULT_MAX_PLAN_REVISIONS):
    if review.get("human_feedback") is None:
        return "accept"

    if max_plan_revisions is None:
        return "revise"

    plan_revision_count = review.get("plan_revision_count", 0)
    if plan_revision_count > max_plan_revisions:
        raise MaxPlanRevisionsExceededError(
            "计划修订次数已超出上限。"
            f"收到 {plan_revision_count} 次修订请求；"
            f"max_plan_revisions 为 {max_plan_revisions}。"
        )

    return "revise"
