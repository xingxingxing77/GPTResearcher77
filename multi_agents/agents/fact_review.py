from .utils.fact_issues import classify_fact_issues, is_critical_issue

DEFAULT_MAX_FACT_CHECK_REVISIONS = 3


class MaxFactCheckRevisionsExceededError(RuntimeError):
    """写作/事实核查轮数超过配置上限时抛出。"""


def _route_by_count(
    state, max_fact_check_revisions, mode_label: str = ""
) -> str:
    if max_fact_check_revisions is None:
        return "revise"
    count = int(state.get("fact_check_revision_count") or 0)
    if count >= max_fact_check_revisions:
        raise MaxFactCheckRevisionsExceededError(
            "事实核查修订次数已超出上限。"
            f"收到 {count} 轮修订；"
            f"max_fact_check_revisions 为 {max_fact_check_revisions}。"
        )
    return "revise"


def decide_fact_route(
    state, max_fact_check_revisions=DEFAULT_MAX_FACT_CHECK_REVISIONS
):
    """纯函数事实核查路由：structured / legacy / legacy_fallback 三态。"""
    if state.get("fact_check_mode") == "structured":
        issues = [
            item
            for item in (state.get("fact_check_issues") or [])
            if isinstance(item, dict)
        ]
        critical = [item for item in issues if is_critical_issue(item)]
        if not critical:
            return "accept"
        active, _new_unresolved, _merged = classify_fact_issues(
            critical,
            state.get("previous_fact_check_issues") or [],
            state.get("unresolved_fact_issues") or [],
        )
        if not active:
            return "accept"
        return _route_by_count(
            state, max_fact_check_revisions, mode_label="structured"
        )

    if state.get("fact_check_notes") is None:
        return "accept"
    return _route_by_count(
        state, max_fact_check_revisions, mode_label="legacy"
    )


route_fact_check = decide_fact_route
