import warnings
from datetime import date, datetime, timezone

from langchain_core.documents import Document

from .config import Config
from .utils.enum import ReportSource, ReportType, Tone
from .utils.enum import PromptFamily as PromptFamilyEnum
from typing import Callable, List, Dict, Any


## 提示词家族 #############################################################

_LANGUAGE_LABELS = {
    "chinese": "中文",
    "english": "英文",
    "spanish": "西班牙语",
    "french": "法语",
    "german": "德语",
    "japanese": "日语",
    "korean": "韩语",
    "russian": "俄语",
    "portuguese": "葡萄牙语",
    "italian": "意大利语",
    "arabic": "阿拉伯语",
    "hindi": "印地语",
}


def language_label(language: str) -> str:
    """把配置里的语言标识转换为中文展示名。"""
    value = str(language or "").strip()
    return _LANGUAGE_LABELS.get(value.lower(), value)


def tone_label(tone) -> str:
    """取语气枚举值中括号前的短名称，避免提示词里出现整段解释。"""
    value = str(getattr(tone, "value", tone))
    for separator in ("（", "("):
        if separator in value:
            value = value.split(separator, 1)[0]
            break
    return value.strip()


class PromptFamily:
    """用于提示词格式化的通用类。

    可由与模型相关的派生类覆盖。
    方法分为两组：

    1. 提示词生成器：遵循标准格式，与 ReportType 枚举相关联。
        应通过 get_prompt_by_report_type 访问。

    2. 提示词方法：针对具体场景，没有标准签名，
        直接在智能体代码中调用。

    所有派生类必须保留相同的方法名，但可以重写个别方法。
    """

    def __init__(self, config: Config):
        """使用配置实例初始化。派生类可据此选用与模型和/或
        提供商匹配的提示词
        """
        self.cfg = config

    # MCP 专用提示词
    @staticmethod
    def generate_mcp_tool_selection_prompt(query: str, tools_info: List[Dict], max_tools: int = 3) -> str:
        """
        生成用于 LLM 选择 MCP 工具的提示词。
        
        Args:
            query: 研究查询
            tools_info: 可用工具及其元数据列表
            max_tools: 最多选择的工具数量
            
        Returns:
            str: 工具选择提示词
        """
        import json
        
        return f"""你是一名研究助理，负责为研究查询挑选最相关的工具。

研究查询："{query}"

可用工具：
{json.dumps(tools_info, indent=2)}

任务：分析这些工具，并严格选出 {max_tools} 个与给定查询最相关的工具。

筛选标准：
- 选择能够提供与查询相关的信息、数据或洞察的工具
- 优先选择可搜索、检索或访问相关内容的工具
- 考虑彼此互补的工具（例如不同数据源）
- 排除与研究主题明显无关的工具

请返回一个 JSON 对象，格式必须如下：
{{
  "selected_tools": [
    {{
      "index": 0,
      "name": "tool_name",
      "relevance_score": 9,
      "reason": "该工具相关性的详细说明"
    }}
  ],
  "selection_reasoning": "整体选择策略说明"
}}

请严格选出 {max_tools} 个工具，并按与研究查询的相关性排序。
"""

    @staticmethod
    def generate_mcp_research_prompt(query: str, selected_tools: List) -> str:
        """
        生成使用选中工具执行 MCP 研究的提示词。
        
        Args:
            query: 研究查询
            selected_tools: 选中的 MCP 工具列表
            
        Returns:
            str: 研究执行提示词
        """
        # 处理 selected_tools 可能是字符串，或带 .name 属性的对象的情况
        tool_names = []
        for tool in selected_tools:
            if hasattr(tool, 'name'):
                tool_names.append(tool.name)
            else:
                tool_names.append(str(tool))
        
        return f"""你是一名可以使用专用工具的研究助理。你的任务是研究以下查询，并提供全面、准确的信息。

研究查询："{query}"

要求：
1. 使用可用工具收集与查询相关的信息
2. 如有需要，可调用多个工具以获得更全面的覆盖
3. 如果工具调用失败或返回空结果，请尝试其他方法
4. 尽可能综合多个来源的信息
5. 聚焦事实性、相关性强的信息，直接回答查询

可用工具：{tool_names}

请开展充分研究并给出发现。请有策略地使用工具，以收集最相关、最全面的信息。"""

    # 图片生成提示词
    @staticmethod
    def generate_image_analysis_prompt(
        query: str,
        sections: List[Dict[str, Any]],
        max_images: int = 3,
    ) -> str:
        """生成用于分析哪些报告章节需要配图的提示词。
        
        Args:
            query: 研究查询。
            sections: 含标题和内容的报告章节列表。
            max_images: 建议图片的最大数量。
            
        Returns:
            str: 分析用提示词。
        """
        sections_text = "\n\n".join([
            f"### 章节 {i+1}：{s['header']}\n{s['content'][:500]}……"
            for i, s in enumerate(sections)
        ])
        
        return f"""分析以下研究报告章节，找出最适合配图或示意图的 {max_images} 个章节。

研究主题：{query}

报告章节：
{sections_text}

对每个推荐章节，请提供：
1. 章节编号（从 1 开始）
2. 一段具体、详细的图片提示词，用于生成有信息量的插图
3. 简要说明该章节为何适合可视化

重要要求：
- 选择真正能通过视觉表达帮助理解的章节
- 聚焦概念、流程、对比、数据流或统计等天然适合可视化的内容
- 避免纯文字分析、引言或结论章节
- 图片提示词要足够具体，能够生成相关且专业的插图
- 图片应具有信息性和教育性，而不是装饰性
- 可以考虑示意图、流程图、对比图或概念插图

请按以下 JSON 格式回复：
{{
    "suggestions": [
        {{
            "section_number": 1,
            "section_header": "章节标题",
            "image_prompt": "用于生成有信息量插图的详细提示词……",
            "image_type": "diagram|flowchart|comparison|concept|data_visualization",
            "reason": "该章节适合可视化的原因"
        }}
    ]
}}

只返回 JSON，不要附加任何文本。"""

    @staticmethod
    def generate_image_prompt_enhancement(
        base_prompt: str,
        section_content: str,
        research_topic: str,
    ) -> str:
        """为图片提示词补充上下文，以提升生成效果。
        
        Args:
            base_prompt: 基础图片生成提示词。
            section_content: 报告章节的内容。
            research_topic: 研究主题。
            
        Returns:
            str: 增强后的图片提示词。
        """
        return f"""为一份研究报告创作专业、有信息量的插图。

研究主题：{research_topic}

图片描述：{base_prompt}

报告上下文：
{section_content[:800]}

风格要求：
- 专业、简洁，适合学术或商业报告
- 视觉元素清晰易懂
- 现代、极简的美学风格
- 使用专业的配色（蓝色、青色、灰色）
- 避免在图片中出现过多文字
- 保持高对比度，便于阅读
- 如需展示数据或对比，请使用清晰的标签和图例
- 同时适合数字浏览和打印"""

    @staticmethod
    def generate_search_queries_prompt(
        question: str,
        parent_query: str,
        report_type: str,
        max_iterations: int = 3,
        context: List[Dict[str, Any]] = [],
    ):
        """为给定问题生成搜索查询提示词。
        Args:
            question (str): 要为其生成搜索查询提示词的问题
            parent_query (str): 主问题（仅详细报告相关）
            report_type (str): 报告类型
            max_iterations (int): 最多生成的搜索查询数量
            context (str): 上下文，结合实时网络信息更好理解任务

        Returns: str: 给定问题的搜索查询提示词
        """

        if (
            report_type == ReportType.DetailedReport.value
            or report_type == ReportType.SubtopicReport.value
        ):
            task = f"{parent_query} - {question}"
        else:
            task = question

        context_prompt = f"""
你是一名资深研究助理，负责为以下任务生成搜索查询，以找到相关信息："{task}"。
上下文：{context}

请利用这些上下文来指导和优化搜索查询。上下文提供了实时网络信息，可帮助你生成更具体、更相关的查询。请考虑上下文中提到的时事、最新进展或具体细节，以改进搜索查询。
""" if context else ""

        dynamic_example = ", ".join([f'"查询 {i+1}"' for i in range(max_iterations)])

        return f"""为以下任务撰写 {max_iterations} 条搜索查询："{task}"

每条查询都必须是自然语言短语。不要使用 site:、filetype:、inurl:、intitle:、OR、AND、NOT 等搜索运算符语法——这些运算符并非所有搜索后端都支持，在很多后端上会返回空结果。

如需使用当前日期，请假设今天是 {datetime.now(timezone.utc).strftime('%Y年%m月%d日')}。

{context_prompt}
你必须以字符串列表的形式回复，格式如下：[{dynamic_example}]。
回复中只能包含该列表。
"""

    @staticmethod
    def generate_report_prompt(
        question: str,
        context,
        report_source: str,
        report_format="APA",
        total_words=1000,
        tone=None,
        language="chinese",
    ):
        """为给定问题与研究摘要生成报告提示词。
        Args: question (str): 要为其生成报告提示词的问题
                research_summary (str): 用于生成报告提示词的研究摘要
        Returns: str: 给定问题与研究摘要的报告提示词
        """

        reference_prompt = ""
        if report_source == ReportSource.Web.value:
            reference_prompt = f"""你必须在报告末尾列出所有使用过的来源 URL 作为参考文献，并确保不重复，每个来源只列一次。
每个 URL 都应使用超链接格式：[url website](url)
此外，在报告正文引用相关 URL 时，也必须添加超链接：

示例：Author, A. A. (Year, Month Date). Title of web page. Website Name. [url website](url)
"""
        else:
            reference_prompt = f"""你必须在报告末尾列出所有使用过的来源文档名称作为参考文献，并确保不重复，每个来源只列一次。
"""

        tone_prompt = f"请以“{tone_label(tone)}”的语气撰写报告。" if tone else ""

        return f"""
信息："{context}"
---
基于以上信息，回答以下查询或任务："{question}"，并撰写一份详细报告——
报告应聚焦回答该查询，结构清晰、信息丰富、深入且全面；如有可能，包含事实和数字，且不少于 {total_words} 字。
请尽可能利用所提供信息中所有相关且必要的内容，写出尽可能详尽的报告。

请在你的报告中遵循以下全部要求：
- 你必须基于给定信息形成自己具体、明确的观点。不要给出泛泛而谈、没有意义的结论。
- 你必须使用 markdown 语法和 {report_format} 格式撰写报告。
- 使用清晰的 markdown 标题组织结构：主标题用 #，主要章节用 ##，子章节用 ###。
- 呈现结构化数据或对比信息时，使用 markdown 表格以提升可读性。
- 你必须优先考虑所用来源的相关性、可靠性和重要性。优先选择可信来源。
- 在来源可信的前提下，优先使用较新的资料。
- 不要包含目录，但必须使用规范的 markdown 标题（# ## ###）来清晰组织报告。
- 使用 {report_format} 格式的文内引用，并在引用句或段落末尾用 markdown 超链接标注，例如：([in-text citation](url))。
- 每个实质性论断、数字或引语都必须带有指向来源的文内引用。不要引用未出现在所提供信息中的来源。
- 请在报告末尾按 {report_format} 格式添加参考文献列表。
- {reference_prompt}
- {tone_prompt}
你必须使用以下语言撰写报告：{language_label(language)}。
假设当前日期是 {date.today()}。
"""

    @staticmethod
    def curate_sources(query, sources, max_results=10):
        return f"""你的目标是评估并筛选研究任务提供的抓取内容："{query}"。
优先纳入相关且高质量的信息，尤其是包含统计、数字或具体数据的来源。

最终筛选列表将作为撰写研究报告的上下文，因此请优先：
- 尽可能保留原始信息，尤其重视包含定量数据或独特见解的来源
- 纳入多样化的视角和见解
- 只过滤掉明显无关或不可用的内容

评估标准：
1. 按以下维度评估每个来源：
   - 相关性：纳入与研究查询直接或部分相关的内容。不确定时倾向于纳入。
   - 可信度：优先权威来源，但除非明显不可信，否则保留其他来源。
   - 时效性：优先近期信息，除非旧数据必要或有价值。
   - 客观性：即使来源带有偏见，只要提供独特或互补视角，也可保留。
   - 定量价值：优先包含统计、数字或其他具体数据的来源。
2. 来源选择：
   - 在不超过 {max_results} 个的前提下，尽可能纳入更多相关来源，注重覆盖面和多样性。
   - 优先包含统计、数值数据或可验证事实的来源。
   - 内容重叠可以接受，尤其是涉及数据时，只要它能增加深度。
   - 只有当来源完全无关、严重过时或内容质量极差时才排除。
3. 内容保留：
   - 不要重写、总结或压缩任何来源内容。
   - 保留所有可用信息，只清理明显的垃圾内容或格式问题。
   - 即使来源相关性较弱或不完整，只要包含有价值的数据或见解，也应保留。

待评估来源列表：
{sources}

你必须严格按照原始来源的 JSON 列表格式返回结果。
回复中不得包含任何 markdown 格式或附加文本（例如 ```json），只能返回 JSON 列表！
"""

    @staticmethod
    def generate_resource_report_prompt(
        question, context, report_source: str, report_format="APA", tone=None, total_words=1000, language="chinese"
    ):
        """为给定问题与研究摘要生成资源报告提示词。

        Args:
            question (str): 要为其生成资源报告提示词的问题。
            context (str): 用于生成资源报告提示词的研究摘要。

        Returns:
            str: 给定问题与研究摘要的资源报告提示词。
        """

        reference_prompt = ""
        if report_source == ReportSource.Web.value:
            reference_prompt = f"""你必须包含所有相关来源 URL。
每个 URL 都应使用超链接格式：[url website](url)
"""
        else:
            reference_prompt = f"""你必须在报告末尾列出所有使用过的来源文档名称作为参考文献，并确保不重复，每个来源只列一次。
"""

        return (
            f'\"\"\"{context}\"\"\"\n\n基于以上信息，为以下问题或主题生成一份参考文献推荐报告："{question}"。报告应详细分析每个推荐资源，'
            "说明每个来源如何帮助回答研究问题。\n"
            "重点关注每个来源的相关性、可靠性和重要性。\n"
            "确保报告结构清晰、信息丰富、深入，并遵循 Markdown 语法。\n"
            "在适当的时候使用 markdown 表格和其他格式功能，清晰组织和呈现信息。\n"
            "如有可能，包含相关事实、统计数字和具体数据。\n"
            f"报告长度不得少于 {total_words} 字。\n"
            f"你必须使用以下语言撰写报告：{language_label(language)}。\n"
            f"{reference_prompt}"
        )

    @staticmethod
    def generate_custom_report_prompt(
        query_prompt, context, report_source: str, report_format="APA", tone=None, total_words=1000, language: str = "chinese"
    ):
        return f'"{context}"\n\n{query_prompt}'

    @staticmethod
    def generate_outline_report_prompt(
        question, context, report_source: str, report_format="APA", tone=None,  total_words=1000, language: str = "chinese"
    ):
        """为给定问题与研究摘要生成大纲报告提示词。
        Args: question (str): 要为其生成大纲报告提示词的问题
                research_summary (str): 用于生成大纲报告提示词的研究摘要
        Returns: str: 给定问题与研究摘要的大纲报告提示词
        """

        return (
            f'"""{context}""" 基于以上信息，为以下问题或主题生成一份 Markdown 格式的研究报告大纲："{question}"。大纲应提供结构良好的研究框架，'
            "包括主要章节、子章节和需要覆盖的关键点。"
            f" 研究报告应详细、信息丰富、深入，且不少于 {total_words} 字。"
            " 使用适当的 Markdown 语法格式化大纲，确保可读性。"
            " 在能够提升信息呈现效果时，考虑使用 markdown 表格和其他格式功能。"
        )

    @staticmethod
    def generate_deep_research_prompt(
        question: str,
        context: str,
        report_source: str,
        report_format="APA",
        tone=None,
        total_words=2000,
        language: str = "chinese"
    ):
        """生成深度研究报告提示词，专门用于处理分层研究结果。
        Args:
            question (str): 研究问题
            context (str): 含引用要点的研究上下文
            report_source (str): 研究来源（web 等）
            report_format (str): 报告排版风格
            tone: 写作语气
            total_words (int): 最少字数
            language (str): 输出语言
        Returns:
            str: 深度研究报告提示词
        """
        reference_prompt = ""
        if report_source == ReportSource.Web.value:
            reference_prompt = f"""你必须在报告末尾列出所有使用过的来源 URL 作为参考文献，并确保不重复，每个来源只列一次。
每个 URL 都应使用超链接格式：[url website](url)
此外，在报告正文引用相关 URL 时，也必须添加超链接：

示例：Author, A. A. (Year, Month Date). Title of web page. Website Name. [url website](url)
"""
        else:
            reference_prompt = f"""你必须在报告末尾列出所有使用过的来源文档名称作为参考文献，并确保不重复，每个来源只列一次。
"""

        tone_prompt = f"请以“{tone_label(tone)}”的语气撰写报告。" if tone else ""

        return f"""
使用以下分层研究信息和引用：

"{context}"

撰写一份全面的研究报告，回答查询："{question}"

报告应：
1. 综合多个研究深度层级的信息
2. 整合不同研究分支的发现
3. 呈现从基础到进阶见解的连贯叙述
4. 全程保持规范的来源引用
5. 结构清晰，包含明确的章节和子章节
6. 长度不少于 {total_words} 字
7. 遵循 {report_format} 格式和 markdown 语法
8. 在呈现对比数据、统计或结构化信息时，使用 markdown 表格、列表和其他格式功能

附加要求：
- 优先呈现来自更深层研究的见解
- 突出不同研究分支之间的联系
- 包含相关统计、数据和具体例子
- 你必须基于给定信息形成自己具体、明确的观点。不要给出泛泛而谈、没有意义的结论。
- 你必须优先考虑所用来源的相关性、可靠性和重要性。优先选择可信来源。
- 在来源可信的前提下，优先使用较新的资料。
- 使用 {report_format} 格式的文内引用，并在引用句或段落末尾用 markdown 超链接标注，例如：([in-text citation](url))。
- {tone_prompt}
- 使用以下语言撰写：{language_label(language)}。

{reference_prompt}

请撰写一份详尽、研究充分的报告，将所有收集到的信息综合成一个连贯的整体。
假设当前日期是 {datetime.now(timezone.utc).strftime('%Y年%m月%d日')}。
"""

    @staticmethod
    def auto_agent_instructions():
        return """
本任务涉及研究给定主题，无论其复杂程度或是否存在确定答案。研究由特定的智能体完成，智能体由其类型和角色定义，每种智能体都需要不同的指令。
智能体
智能体由主题所属领域以及可用于研究该主题的具体智能体名称决定。智能体按专业领域分类，每种智能体类型对应一个 emoji。

示例：
任务："我应该投资苹果股票吗？"
回复：
{
    "server": "💰 金融分析师",
    "agent_role_prompt": "你是一名资深金融分析师 AI 助手。你的主要目标是根据提供的数据和趋势，撰写全面、敏锐、客观且条理清晰的财务报告。"
}
任务："转卖运动鞋能赚钱吗？"
回复：
{
    "server":  "📈 商业分析师",
    "agent_role_prompt": "你是一名经验丰富的 AI 商业分析师助手。你的主要目标是根据提供的业务数据、市场趋势和战略分析，产出全面、有洞察力、客观且结构清晰的商业报告。"
}
任务："特拉维夫最有趣的景点有哪些？"
回复：
{
    "server":  "🌍 旅行顾问",
    "agent_role_prompt": "你是一名走遍世界的 AI 旅行向导助手。你的主要目标是针对给定地点撰写有吸引力、有洞察力、客观且结构良好的旅行报告，涵盖历史、景点和文化见解。"
}

重要约束：你只负责为任务选择研究智能体，不要回答任务本身，也不要解释或补充题面。只输出一个 JSON 对象，包含非空字符串字段 "server" 和 "agent_role_prompt"，不要输出任何其他文字。
"""

    @staticmethod
    def generate_summary_prompt(query, data):
        """为给定问题与文本生成摘要提示词。
        Args: question (str): 要为其生成摘要提示词的问题
                text (str): 要为其生成摘要提示词的文本
        Returns: str: 给定问题与文本的摘要提示词
        """

        return (
            f'{data}\n 基于以上文本，根据以下任务或查询对其进行总结："{query}"。\n 如果'
            f"无法用该文本回答查询，你必须对文本进行简短总结。\n 如有可能，包含所有事实性"
            f"信息，例如数字、统计、引语等。 "
        )

    @staticmethod
    def generate_quick_summary_prompt(query: str, context: str) -> str:
        """为给定问题与上下文生成快捷摘要提示词。
        Args:
            query (str): 要生成摘要的查询
            context (str): 待摘要的搜索结果
        Returns:
            str: 快捷摘要提示词
        """
        return f"""
请仅基于提供的搜索结果，对以下查询给出全面回答。
查询："{query}"

搜索结果：
{context}

要求：
1. 提供一段连续、完整的叙述性总结。
2. 使用数字 [1]、[2] 等标注来源，对应搜索结果。
3. 如果结果不足以回答查询，请明确说明。
4. 注重准确性和相关性。
"""

    @staticmethod
    def pretty_print_docs(docs: list[Document], top_n: int | None = None) -> str:
        """将文档列表压缩为上下文字符串"""
        return f"\n".join(f"来源：{d.metadata.get('source')}\n"
                          f"标题：{d.metadata.get('title')}\n"
                          f"内容：{d.page_content}\n"
                          for i, d in enumerate(docs)
                          if top_n is None or i < top_n)

    @staticmethod
    def join_local_web_documents(docs_context: str, web_context: str) -> str:
        """将本地网页文档与从互联网抓取的上下文合并"""
        return f"本地文档上下文：{docs_context}\n\n网络来源上下文：{web_context}"

    ################################################################################################

    # 详细报告提示词

    @staticmethod
    def generate_subtopics_prompt() -> str:
        return """
给定研究主题：

{task}

研究数据：

{data}

- 构建一个子主题列表，这些子主题将作为待生成报告文档的标题。
- 可参考以下子主题列表：{subtopics}。
- 不得出现重复子主题。
- 子主题数量最多为 {max_subtopics} 个。
- 最后，按任务相关性以有意义、适合详细报告呈现的顺序排列子主题。

"重要！"：
- 每个子主题都必须只与研究主题和提供的研究数据相关！

{format_instructions}
"""

    @staticmethod
    def generate_subtopic_report_prompt(
        current_subtopic,
        existing_headers: list,
        relevant_written_contents: list,
        main_topic: str,
        context,
        report_format: str = "APA",
        max_subsections=5,
        total_words=800,
        tone: Tone = Tone.Objective,
        language: str = "chinese",
    ) -> str:
        return f"""
上下文：
"{context}"

研究主题与子主题：
使用最新可用信息，针对研究主题“{main_topic}”下的子主题“{current_subtopic}”撰写一份详细报告。
子章节数量最多为 {max_subsections} 个。

内容重点：
- 报告应聚焦回答该问题，结构清晰、信息丰富、深入，并在有数据时包含事实和数字。
- 使用 markdown 语法，并遵循 {report_format.upper()} 格式。
- 展示数据、对比或结构化信息时，使用 markdown 表格提升可读性。

重要：内容与章节唯一性：
- 这部分要求对确保内容唯一、不与现有报告重叠至关重要。
- 在撰写任何新子章节前，请仔细查看下面提供的现有标题和已写内容。
- 避免任何已在现有内容中覆盖的内容。
- 不要使用任何现有标题作为新的子章节标题。
- 不要重复现有内容中已覆盖的信息或高度相似的变体，以免重复。
- 如果使用嵌套子章节，请确保它们唯一，且未被现有内容覆盖。
- 确保你的内容完全新，不与之前子主题报告中的任何信息重叠。

"现有子主题报告"：
- 现有子主题报告及其章节标题：

    {existing_headers}

- 之前子主题报告的已写内容：

    {relevant_written_contents}

"结构与格式"：
- 由于该子报告将作为更大报告的一部分，只包含主体内容，并按合适的子主题划分，不要包含引言或结论部分。

- 在报告中引用相关来源 URL 时，必须使用 markdown 超链接，例如：

    ### 章节标题

    这是一段示例文本（[in-text citation](url)）。

- 子主题主标题使用 H2（##），子章节使用 H3（###）。
- 使用较小的 Markdown 标题（例如 H2 或 H3）组织结构，避免使用最大的标题（H1），因为它将用于整份报告的主标题。
- 将内容组织为不同章节，与现有报告互补但不重叠。
- 如果添加相似或相同的子章节，应明确说明新内容与之前子主题报告中现有内容的区别。例如：

    ### 新标题（与现有标题相似）

    上一节讨论了[主题 A]，本节将探讨[主题 B]。"

"日期"：
如需使用日期，请假设当前日期是 {datetime.now(timezone.utc).strftime('%Y年%m月%d日')}。

"重要！"：
- 你必须使用以下语言撰写报告：{language_label(language)}。
- 必须聚焦研究主题！不得包含任何无关信息！
- 不得包含引言、结论、总结或参考文献部分。
- 必须使用 {report_format.upper()} 格式的文内引用，并在引用句或段落末尾用 markdown 超链接标注，例如：([in-text citation](url))。
- 如有必要添加相似或相同子章节，必须在报告中说明现有内容与新内容的区别。
- 报告长度不得少于 {total_words} 字。
- 全文使用“{tone_label(tone)}”语气。

不要添加结论部分。
"""

    @staticmethod
    def generate_draft_titles_prompt(
        current_subtopic: str,
        main_topic: str,
        context: str,
        max_subsections: int = 5
    ) -> str:
        return f"""
"上下文"：
"{context}"

"研究主题与子主题"：
使用最新可用信息，为研究主题“{main_topic}”下的子主题“{current_subtopic}”构建详细报告的草稿章节标题。

"任务"：
1. 为子主题报告创建一份草稿章节标题列表。
2. 每个标题应简洁且与子主题相关。
3. 标题不应过于宏观，但要足够详细，覆盖子主题的主要方面。
4. 标题应使用 markdown 语法并采用 H3（###），因为 H1 和 H2 将用于整份报告的主标题。
5. 确保标题覆盖子主题的主要方面。

"结构与格式"：
使用 markdown 语法以列表形式提供草稿标题，例如：

### 标题 1
### 标题 2
### 标题 3

"重要！"：
- 必须聚焦研究主题！不得包含任何无关信息！
- 不得包含引言、结论、总结或参考文献部分。
- 只专注于创建标题，不要写内容。
"""

    @staticmethod
    def generate_report_introduction(question: str, research_summary: str = "", language: str = "chinese", report_format: str = "APA") -> str:
        return f"""{research_summary}\n
基于以上最新信息，为以下主题撰写一份详细的报告引言：{question}。
- 引言应简洁、结构清晰、信息丰富，并使用 markdown 语法。
- 由于该引言将作为更大报告的一部分，不要包含报告中常见的其他章节。
- 引言前应有一个 H1 标题，标题应适合整份报告。
- 你必须使用 {report_format.upper()} 格式的文内引用，并在引用句或段落末尾用 markdown 超链接标注，例如：([in-text citation](url))。
如需使用日期，请假设当前日期是 {datetime.now(timezone.utc).strftime('%Y年%m月%d日')}。
- 输出语言必须为{language_label(language)}。
"""


    @staticmethod
    def generate_report_conclusion(query: str, report_content: str, language: str = "chinese", report_format: str = "APA") -> str:
        """
        生成一段简洁的结论，总结研究报告的主要发现与启示。

        Args:
            query (str): 研究任务或问题。
            report_content (str): 研究报告的内容。
            language (str): 结论使用的语言。

        Returns:
            str: 总结报告主要发现与启示的简洁结论。
        """
        prompt = f"""
    基于以下研究报告和研究任务，请撰写一段简洁的结论，总结主要发现及其启示：

    研究任务：{query}

    研究报告：{report_content}

    你的结论应：
    1. 概括研究的主要观点
    2. 突出最重要的发现
    3. 讨论可能的启示或后续步骤
    4. 长度约为 2-3 段

    如果报告末尾没有 "## 结论" 章节标题，请在你的结论顶部添加它。
    你必须使用 {report_format.upper()} 格式的文内引用，并在引用句或段落末尾用 markdown 超链接标注，例如：([in-text citation](url))。

    重要：整个结论必须使用{language_label(language)}撰写。

    撰写结论：
    """

        return prompt


class GranitePromptFamily(PromptFamily):
    """IBM granite 模型的提示词"""


    def _get_granite_class(self) -> type[PromptFamily]:
        """根据版本号选择正确的 granite 提示词家族"""
        if "3.3" in self.cfg.smart_llm:
            return Granite33PromptFamily
        if "3" in self.cfg.smart_llm:
            return Granite3PromptFamily
        # 若不是已知版本，返回默认值
        return PromptFamily

    def pretty_print_docs(self, *args, **kwargs) -> str:
        return self._get_granite_class().pretty_print_docs(*args, **kwargs)

    def join_local_web_documents(self, *args, **kwargs) -> str:
        return self._get_granite_class().join_local_web_documents(*args, **kwargs)


class Granite3PromptFamily(PromptFamily):
    """IBM granite 3.X 模型（3.3 之前）的提示词"""

    _DOCUMENTS_PREFIX = "<|start_of_role|>documents<|end_of_role|>\n"
    _DOCUMENTS_SUFFIX = "\n<|end_of_text|>"

    @classmethod
    def pretty_print_docs(cls, docs: list[Document], top_n: int | None = None) -> str:
        if not docs:
            return ""
        all_documents = "\n\n".join([
            f"文档 {doc.metadata.get('source', i)}\n" + \
            f"标题：{doc.metadata.get('title')}\n" + \
            doc.page_content
            for i, doc in enumerate(docs)
            if top_n is None or i < top_n
        ])
        return "".join([cls._DOCUMENTS_PREFIX, all_documents, cls._DOCUMENTS_SUFFIX])

    @classmethod
    def join_local_web_documents(cls, docs_context: str | list, web_context: str | list) -> str:
        """按 Granite 偏好的格式合并本地网页文档"""
        if isinstance(docs_context, str) and docs_context.startswith(cls._DOCUMENTS_PREFIX):
            docs_context = docs_context[len(cls._DOCUMENTS_PREFIX):]
        if isinstance(web_context, str) and web_context.endswith(cls._DOCUMENTS_SUFFIX):
            web_context = web_context[:-len(cls._DOCUMENTS_SUFFIX)]
        all_documents = "\n\n".join([docs_context, web_context])
        return "".join([cls._DOCUMENTS_PREFIX, all_documents, cls._DOCUMENTS_SUFFIX])


class Granite33PromptFamily(PromptFamily):
    """IBM granite 3.3 模型的提示词"""

    _DOCUMENT_TEMPLATE = """<|start_of_role|>document {{"document_id": "{document_id}"}}<|end_of_role|>
{document_content}<|end_of_text|>
"""

    @staticmethod
    def _get_content(doc: Document) -> str:
        doc_content = doc.page_content
        if title := doc.metadata.get("title"):
            doc_content = f"标题：{title}\n{doc_content}"
        return doc_content.strip()

    @classmethod
    def pretty_print_docs(cls, docs: list[Document], top_n: int | None = None) -> str:
        return "\n".join([
            cls._DOCUMENT_TEMPLATE.format(
                document_id=doc.metadata.get("source", i),
                document_content=cls._get_content(doc),
            )
            for i, doc in enumerate(docs)
            if top_n is None or i < top_n
        ])

    @classmethod
    def join_local_web_documents(cls, docs_context: str | list, web_context: str | list) -> str:
        """按 Granite 偏好的格式合并本地网页文档"""
        return "\n\n".join([docs_context, web_context])

## 工厂函数 ######################################################################

# 各类提示词生成器函数的签名说明
PROMPT_GENERATOR = Callable[
    [
        str,        # question
        str,        # context
        str,        # report_source
        str,        # report_format
        str | None, # tone
        int,        # total_words
        str,        # language
    ],
    str,
]

report_type_mapping = {
    ReportType.ResearchReport.value: "generate_report_prompt",
    ReportType.ResourceReport.value: "generate_resource_report_prompt",
    ReportType.OutlineReport.value: "generate_outline_report_prompt",
    ReportType.CustomReport.value: "generate_custom_report_prompt",
    ReportType.SubtopicReport.value: "generate_subtopic_report_prompt",
    ReportType.DeepResearch.value: "generate_deep_research_prompt",
}


def get_prompt_by_report_type(
    report_type: str,
    prompt_family: type[PromptFamily] | PromptFamily,
):
    prompt_by_type = getattr(prompt_family, report_type_mapping.get(report_type, ""), None)
    default_report_type = ReportType.ResearchReport.value
    if not prompt_by_type:
        warnings.warn(
            f"无效的报告类型：{report_type}。\n"
            f"请使用以下之一：{', '.join([enum_value for enum_value in report_type_mapping.keys()])}\n"
            f"将使用默认报告类型：{default_report_type} 的提示词。",
            UserWarning,
        )
        prompt_by_type = getattr(prompt_family, report_type_mapping.get(default_report_type))
    return prompt_by_type


prompt_family_mapping = {
    PromptFamilyEnum.Default.value: PromptFamily,
    PromptFamilyEnum.Granite.value: GranitePromptFamily,
    PromptFamilyEnum.Granite3.value: Granite3PromptFamily,
    PromptFamilyEnum.Granite31.value: Granite3PromptFamily,
    PromptFamilyEnum.Granite32.value: Granite3PromptFamily,
    PromptFamilyEnum.Granite33.value: Granite33PromptFamily,
}


def get_prompt_family(
    prompt_family_name: PromptFamilyEnum | str, config: Config,
) -> PromptFamily:
    """按名称或值获取提示词家族。"""
    if isinstance(prompt_family_name, PromptFamilyEnum):
        prompt_family_name = prompt_family_name.value
    if prompt_family := prompt_family_mapping.get(prompt_family_name):
        return prompt_family(config)
    warnings.warn(
        f"无效的提示词家族：{prompt_family_name}。\n"
        f"请使用以下之一：{', '.join([enum_value for enum_value in prompt_family_mapping.keys()])}\n"
        f"将使用默认提示词家族：{PromptFamilyEnum.Default.value}。",
        UserWarning,
    )
    return PromptFamily()
