from typing import TypedDict, Dict, List, Annotated
import operator


def _merge(old: dict, new: dict) -> dict:
    return {**old, **new}


class ResearchState(TypedDict):
    task: dict
    initial_research: str
    sections: List[str]
    research_data: Annotated[Dict[str, str], _merge]
    human_feedback: str
    human_feedback_history: Annotated[List[str], operator.add]
    plan_revision_count: int
    title: str
    headers: dict
    date: str
    table_of_contents: str
    introduction: str
    conclusion: str
    sources: List[str]
    report: str
    task_memory_snapshots: Annotated[List[dict], operator.add]
    task_memory: dict
    fact_check_notes: str
    fact_check_mode: str
    fact_check_issues: List[dict]
    previous_fact_check_issues: List[dict]
    unresolved_fact_issues: List[dict]
    fact_check_summary: str
    section_revision_applied: List[dict]
    section_revision_dropped: List[dict]
    diagrams: List[str]
    fact_check_revision_count: int
