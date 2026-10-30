DEFAULT_MAX_DRAFT_REVISIONS = 3


class MaxDraftRevisionsExceededError(RuntimeError):
    """审阅/修订轮数超过配置的草稿上限时抛出。"""


def route_draft_review(draft, max_draft_revisions=DEFAULT_MAX_DRAFT_REVISIONS):
    """为编辑审阅循环返回 accept | revise。

    * ``review is None`` → accept（包括调用方在硬性上限后强制通过并清空 review 的情况）。
    * ``max_draft_revisions is None`` → 永不强制通过（运维方主动关闭）。
    * ``draft_revision_count > max`` → 抛异常，使该边能平稳地强制通过，
      而不会撞上 LangGraph 的 recursion_limit。
    """
    if draft.get("review") is None:
        return "accept"

    if max_draft_revisions is None:
        return "revise"

    count = draft.get("draft_revision_count", 0)
    if count > max_draft_revisions:
        raise MaxDraftRevisionsExceededError(
            "草稿修订次数已超出上限。"
            f"收到 {count} 轮修订；"
            f"max_draft_revisions 为 {max_draft_revisions}。"
        )

    return "revise"
