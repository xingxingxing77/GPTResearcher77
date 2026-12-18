from typing import TypedDict, Dict, List, Annotated
import operator


def _merge(old: dict, new: dict) -> dict:
    """按章节标题合并草稿：同名章节保留旧稿，新稿覆盖旧值。"""
    return {**old, **new}


class ResearchState(TypedDict):
    task: dict                    # 任务配置（query, max_sections, model, guidelines...）
    initial_research: str         # browser 节点产出的初始研究报告
    sections: List[str]           # planner 节点产出的大纲章节列表
    research_data: Annotated[Dict[str, str], _merge]  # researcher 节点产出：章节标题 → 草稿全文；带 _merge 增量合并，未重跑的章节不丢
    human_feedback: str           # human 节点产出的人工反馈（本轮，无反馈时为 None）
    human_feedback_history: Annotated[List[str], operator.add]  # 历次人工反馈累加，供 planner 记住全部意见
    plan_revision_count: int      # 规划修订次数计数器
    # 报告布局
    title: str                    # 报告标题
    headers: dict                 # 报告分节标题映射
    date: str                     # 报告日期
    table_of_contents: str        # 目录
    introduction: str             # 引言
    conclusion: str               # 结论
    sources: List[str]            # 引用来源列表
    report: str                   # 最终报告 Markdown 文本
    task_memory_snapshots: Annotated[List[dict], operator.add]  # 各子研究导出的任务记忆快照（只读汇总输入）
    task_memory: dict             # 汇总后的任务记忆快照（只读汇总字段，不覆盖 report）
    fact_check_notes: str         # 事实核查问题文本（通过核查时为 None；保留以兼容旧路径）
    fact_check_mode: str          # 事实核查模式：structured / legacy_fallback
    fact_check_issues: List[dict]  # 本轮结构化问题清单（location/claim/evidence/severity/fix_instruction/key）
    previous_fact_check_issues: List[dict]  # 上一轮问题清单（用于跨轮问题指纹比对）
    unresolved_fact_issues: List[dict]      # 结构性未解决问题（重复两轮/无补丁且重合，不再触发修订）
    fact_check_summary: str       # 核查摘要或回退标记（如 structured_parse_failed）
    section_revision_applied: List[dict]    # 本轮实际应用的修订记录（引言/结论/章节补丁）
    section_revision_dropped: List[dict]    # 被丢弃的章节补丁及原因
    diagrams: List[str]           # Mermaid 图表列表
    fact_check_revision_count: int  # 事实核查修订次数
