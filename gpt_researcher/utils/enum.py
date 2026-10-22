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
    """
    ResearchReport = "research_report"
    ResourceReport = "resource_report"
    OutlineReport = "outline_report"
    CustomReport = "custom_report"
    DetailedReport = "detailed_report"
    SubtopicReport = "subtopic_report"
    DeepResearch = "deep"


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
    因此保持英文原文）。
    """
    Objective = "Objective (impartial and unbiased presentation of facts and findings)"
    Formal = "Formal (adheres to academic standards with sophisticated language and structure)"
    Analytical = (
        "Analytical (critical evaluation and detailed examination of data and theories)"
    )
    Persuasive = (
        "Persuasive (convincing the audience of a particular viewpoint or argument)"
    )
    Informative = (
        "Informative (providing clear and comprehensive information on a topic)"
    )
    Explanatory = "Explanatory (clarifying complex concepts and processes)"
    Descriptive = (
        "Descriptive (detailed depiction of phenomena, experiments, or case studies)"
    )
    Critical = "Critical (judging the validity and relevance of the research and its conclusions)"
    Comparative = "Comparative (juxtaposing different theories, data, or methods to highlight differences and similarities)"
    Speculative = "Speculative (exploring hypotheses and potential implications or future research directions)"
    Reflective = "Reflective (considering the research process and personal insights or experiences)"
    Narrative = (
        "Narrative (telling a story to illustrate research findings or methodologies)"
    )
    Humorous = "Humorous (light-hearted and engaging, usually to make the content more relatable)"
    Optimistic = "Optimistic (highlighting positive findings and potential benefits)"
    Pessimistic = (
        "Pessimistic (focusing on limitations, challenges, or negative outcomes)"
    )
    Simple = "Simple (written for young readers, using basic vocabulary and clear explanations)"
    Casual = "Casual (conversational and relaxed style for easy, everyday reading)"


class PromptFamily(Enum):
    """受支持的提示词家族名称"""
    Default = "default"
    Granite = "granite"
    Granite3 = "granite3"
    Granite31 = "granite3.1"
    Granite32 = "granite3.2"
    Granite33 = "granite3.3"
