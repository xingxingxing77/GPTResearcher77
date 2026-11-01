"""GPT Researcher 配置使用的枚举类型。"""

from enum import Enum


class ReportType(Enum):
    """可用报告类型的枚举。

    定义 GPT Researcher 智能体可生成的各类报告。

    Attributes:
        ResearchReport: 标准研究报告，包含综合分析。
        ResourceReport: 侧重资源罗列与说明的报告。
        OutlineReport: 提供主题结构化大纲的报告。
        CustomReport: 用户自定义的报告格式。
        DetailedReport: 深入详细的分析报告。
        SubtopicReport: 聚焦特定子主题的报告。
        DeepResearch: 深度研究模式，分析更为充分。
        MultiAgents: 多智能体协作报告（由 LangGraph 图执行）。
    """
    ResearchReport = "research_report"
    ResourceReport = "resource_report"
    OutlineReport = "outline_report"
    CustomReport = "custom_report"
    DetailedReport = "detailed_report"
    SubtopicReport = "subtopic_report"
    DeepResearch = "deep"
    MultiAgents = "multi_agents"


class ReportSource(Enum):
    """可用研究数据来源的枚举。

    定义研究者可用于生成报告的信息来源。

    Attributes:
        Web: 搜索并抓取网络内容。
        Local: 使用本地文档与文件。
        Azure: 使用 Azure blob 存储中的文档。
        LangChainDocuments: 使用 LangChain 文档对象。
        LangChainVectorStore: 使用 LangChain 向量库进行检索。
        Static: 使用预定义的静态内容。
        Hybrid: 组合多种来源类型。
    """
    Web = "web"
    Local = "local"
    Azure = "azure"
    LangChainDocuments = "langchain_documents"
    LangChainVectorStore = "langchain_vectorstore"
    Static = "static"
    Hybrid = "hybrid"


class Tone(Enum):
    """报告写作语气的枚举。

    定义生成研究报告时可选用的语气，以匹配期望的风格与读者。

    每个语气值都包含其所代表写作风格的描述（该描述会作为提示词传给 LLM，
    使用中文表述）。
    """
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
    """受支持的提示词家族名称"""
    Default = "default"
    Granite = "granite"
    Granite3 = "granite3"
    Granite31 = "granite3.1"
    Granite32 = "granite3.2"
    Granite33 = "granite3.3"
