
from enum import Enum


class ReportType(Enum):
    ResearchReport = "research_report"
    ResourceReport = "resource_report"
    OutlineReport = "outline_report"
    CustomReport = "custom_report"
    DetailedReport = "detailed_report"
    SubtopicReport = "subtopic_report"
    DeepResearch = "deep"
    MultiAgents = "multi_agents"


class ReportSource(Enum):
    Web = "web"
    Local = "local"
    Azure = "azure"
    LangChainDocuments = "langchain_documents"
    LangChainVectorStore = "langchain_vectorstore"
    Static = "static"
    Hybrid = "hybrid"


class Tone(Enum):
    Objective = "客观分析（公正、无偏见地陈述事实与发现）"
    Formal = "学术风格（符合学术规范，使用严谨语言和结构）"
    Analytical = (
        "分析型（批判性评估，深入检查数据与理论）"
    )
    Persuasive = (
        "说服（使读者接受特定观点或论证）"
    )
    Informative = (
        "信息性（清晰、全面地提供主题信息）"
    )
    Explanatory = "解释性（阐明复杂概念与过程）"
    Descriptive = (
        "描述性（详细描绘现象、实验或案例）"
    )
    Critical = "批判性（判断研究及其结论的有效性与相关性）"
    Comparative = "比较（并列不同理论、数据或方法，突出异同）"
    Speculative = "推测（探索假设、潜在影响或未来研究方向）"
    Reflective = "反思（审视研究过程与个人见解或经历）"
    Narrative = (
        "叙事（通过讲故事说明研究发现或方法）"
    )
    Humorous = "幽默（轻松有趣，让内容更易产生共鸣）"
    Optimistic = "乐观（强调积极发现与潜在收益）"
    Pessimistic = (
        "悲观（聚焦局限、挑战或负面结果）"
    )
    Simple = "通俗易懂（面向年轻读者，使用基础词汇和清晰解释）"
    Casual = "轻松随意（口语化、轻松，适合日常阅读）"


class PromptFamily(Enum):
    Default = "default"
    Granite = "granite"
    Granite3 = "granite3"
    Granite31 = "granite3.1"
    Granite32 = "granite3.2"
    Granite33 = "granite3.3"
