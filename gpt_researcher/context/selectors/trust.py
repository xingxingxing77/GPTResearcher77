
from __future__ import annotations

import json
import logging
from typing import Any, Callable

from ...events import get_event_bus

logger = logging.getLogger("research")

__all__ = ["TrustSelector"]


class TrustSelector:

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
        events: Any = None,
    ) -> None:
        self.llm_call = llm_call
        self.prompt_family = prompt_family
        self.role = role
        self.cfg = cfg
        self.cost_callback = cost_callback
        self.verbose = verbose
        self.websocket = websocket
        self.events = events

    async def curate(self, query: str, source_data: Any, max_results: int = 10) -> Any:
        events = self.events or get_event_bus()
        events.progress(
            "research_plan",
            "⚖️ 正在按可信度与相关性评估并筛选来源……",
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

            events.progress(
                "research_plan",
                f"🏅 已校验并排序出前 {len(curated_sources)} 个最可靠的来源",
            )

            return curated_sources

        except Exception as exc:
            logger.warning("来源筛选失败，退回原始来源（fail-open）：%s", exc)
            events.progress(
                "research_plan",
                f"🚫 来源校验失败：{str(exc)}",
            )
            return source_data
