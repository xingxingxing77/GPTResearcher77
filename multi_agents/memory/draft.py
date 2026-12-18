from typing import TypedDict, List, Annotated
import operator


class DraftState(TypedDict):
    task: dict
    topic: str
    draft: dict
    review: str
    revision_notes: str
    draft_revision_count: int
    task_memory_snapshots: List[dict]
