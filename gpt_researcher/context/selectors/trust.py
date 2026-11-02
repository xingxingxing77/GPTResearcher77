"""可信度选择器（M3）：收编原 stages/curator.py 的 SourceCurator。

语义与旧实现逐字对齐（契约 C14/C16）：
- LLM 对来源整体重排，输入是拼接后的上下文文本（不是结构化条目——
  LLM 重写的条目没有可靠的账本映射，结构化推迟到 M4 渲染层，决策 D11）；
- 任何失败（LLM 异常 / JSON 解析失败）→ 返回原始输入（fail-open）。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

from ...actions.utils import stream_output

logger = logging.getLogger("research")

__all__ = ["TrustSelector"]


class TrustSelector:
    """LLM 来源重排（原 SourceCurator.curate_sources 的等价迁移）。"""

    name = "trust"

    def __init__(
        self,
        *,
        llm_call: Callable[..., Any],
        prompt_family: Any,
        role: str | None,
        cfg: Any,
        cost_callback: Callable[[float], None] | None = None,
        verbose: bool = False,
        websocket: Any = None,
    ) -> None:
        self.llm_call = llm_call
        self.prompt_family = prompt_family
        self.role = role
        self.cfg = cfg
        self.cost_callback = cost_callback
        self.verbose = verbose
        self.websocket = websocket

    async def curate(self, query: str, source_data: Any, max_results: int = 10) -> Any:
        """LLM 重排来源；失败退回原始 source_data（fail-open，契约 C14）。

        Args:
            query: 研究查询。
            source_data: 拼接后的来源上下文（str）或来源列表，原样进入提示词。
            max_results: 保留的优质来源上限。

        Returns:
            LLM 解析出的来源列表（预期含 Title/Content/Source 键）；失败时为原 source_data。
        """
        if self.verbose:
            await stream_output(
                "logs",
                "research_plan",
                "⚖️ 正在按可信度与相关性评估并筛选来源……",
                self.websocket,
            )

        response = ""
        try:
            response = await self.llm_call(
                model=self.cfg.smart_llm_model,
                messages=[
                    {"role": "system", "content": f"{self.role}"},
                    {
                        "role": "user",
                        "content": self.prompt_family.curate_sources(
                            query, source_data, max_results
                        ),
                    },
                ],
                temperature=0.2,
                max_tokens=8000,
                llm_provider=self.cfg.smart_llm_provider,
                llm_kwargs=self.cfg.llm_kwargs,
                cost_callback=self.cost_callback,
            )

            curated_sources = json.loads(response)
            logger.info("来源筛选完成：%d 条入选", len(curated_sources) if isinstance(curated_sources, list) else 0)

            if self.verbose:
                await stream_output(
                    "logs",
                    "research_plan",
                    f"🏅 已校验并排序出前 {len(curated_sources)} 个最可靠的来源",
                    self.websocket,
                )

            return curated_sources

        except Exception as exc:
            logger.warning("来源筛选失败，退回原始来源（fail-open）：%s", exc)
            if self.verbose:
                await stream_output(
                    "logs",
                    "research_plan",
                    f"🚫 来源校验失败：{str(exc)}",
                    self.websocket,
                )
            return source_data
