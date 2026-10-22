"""GPT Researcher 的来源筛选技能。

本模块提供 SourceCurator 类，依据相关性、可信度和可靠性
对研究来源进行评估与排序。
"""

import json
from typing import Dict, List, Optional

from ..actions import stream_output
from ..config.config import Config
from ..utils.llm import create_chat_completion


class SourceCurator:
    """基于相关性、可信度和可靠性对来源进行排序与筛选。

    该类使用 LLM 评估研究来源，为报告生成挑选最合适的来源。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
    """

    def __init__(self, researcher):
        """初始化 SourceCurator。

        Args:
            researcher: 拥有该筛选器的 GPTResearcher 实例。
        """
        self.researcher = researcher

    async def curate_sources(
        self,
        source_data: List,
        max_results: int = 10,
    ) -> List:
        """
        根据研究数据和准则对来源排序。

        Args:
            query: 研究查询/任务
            source_data: 待排序的来源文档列表
            max_results: 返回的优质来源最大数量

        Returns:
            str: 带排序理由的来源 URL 列表
        """
        print(f"\n\n正在筛选 {len(source_data)} 个来源：{source_data}")
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "research_plan",
                f"⚖️ 正在按可信度与相关性评估并筛选来源……",
                self.researcher.websocket,
            )

        response = ""
        try:
            response = await create_chat_completion(
                model=self.researcher.cfg.smart_llm_model,
                messages=[
                    {"role": "system", "content": f"{self.researcher.role}"},
                    {"role": "user", "content": self.researcher.prompt_family.curate_sources(
                        self.researcher.query, source_data, max_results)},
                ],
                temperature=0.2,
                max_tokens=8000,
                llm_provider=self.researcher.cfg.smart_llm_provider,
                llm_kwargs=self.researcher.cfg.llm_kwargs,
                cost_callback=self.researcher.add_costs,
            )

            curated_sources = json.loads(response)
            print(f"\n\n最终筛选结果，共 {len(source_data)} 个来源：{curated_sources}")

            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "research_plan",
                    f"🏅 已校验并排序出前 {len(curated_sources)} 个最可靠的来源",
                    self.researcher.websocket,
                )

            return curated_sources

        except Exception as e:
            print(f"curate_sources 处理 LLM 响应时出错：{response}")
            if self.researcher.verbose:
                await stream_output(
                    "logs",
                    "research_plan",
                    f"🚫 来源校验失败：{str(e)}",
                    self.researcher.websocket,
                )
            return source_data
