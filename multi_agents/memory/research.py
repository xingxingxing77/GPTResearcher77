from typing import TypedDict, Dict, List, Annotated
import operator


def _merge(old: dict, new: dict) -> dict:
    """按章节标题合并草稿：同名章节保留旧稿，新稿覆盖旧值。"""
    return {**old, **new}


class ResearchState(TypedDict):
    # 多智能体模板
    task: dict
    # 初步研究的长文本
    initial_research: str
    #本轮清单，记录当前报告要哪几章节，什么顺序
    sections: List[str]
    # 当前成果库存，记录已生成的章节内容
    research_data: Annotated[Dict[str, str], _merge]
    # 本轮人工反馈
    human_feedback: str
    # 历史轮次的全部反馈
    human_feedback_history: Annotated[List[str], operator.add]
    # 用户打回次数
    plan_revision_count: int
    # 报告布局
    title: str
    # 报告标题
    headers: dict
    # 报告日期
    date: str
    # 目录
    table_of_contents: str
    # 引言
    introduction: str
    # 结论
    conclusion: str
    # 引用来源
    sources: List[str]
    # 最终报告
    report: str
    # 事实核查笔记
    fact_check_notes: str
    # 生成的mermaid图块
    diagrams: List[str]
    # 事实核查次数
    fact_check_revision_count: int
