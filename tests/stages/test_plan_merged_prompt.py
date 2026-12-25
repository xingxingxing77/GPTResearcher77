"""计划 115 任务 1：抽出拆方面规则并钉住原提示词。"""

from __future__ import annotations

import re

from gpt_researcher.stages.research_conductor import (
    _FACET_RULES,
    _PLAN_COVERAGE_PROMPT,
    build_plan_merged_prompt,
)

ORIGINAL_COVERAGE_PROMPT = '你是研究计划的覆盖检查器。给定原始任务和已生成的子查询，请：\n1. 只把原始任务拆成最小必需方面，每个方面写成一句可回答的问题。方面只能来自原始任务的文字和它的直接展开；子查询只用于第 2 步的覆盖判断，不得作为方面内容的来源。方面里不得出现原始任务没有提到的具体事物（具体的项目、产品、业务、事件、地点、机构、数字或专有名称）。每个方面只问一件事；原始任务里有并列的多件事，就拆成多条方面。\n   【规则 A，具体信息各自成条】原始任务里的每个具体信息需求（数量、时间、名称、来源、名单、条件）必须各自成为一条方面；原始任务同时要求比较、评估、建议或流程时，另加一条专门问这项比较或评估的方面，不得把具体信息合并进去或替换掉。\n   【规则 B，问资料状态的问法要展开】原始任务问的是某项信息有没有被资料说清楚或公开（问的是资料的状态，不是事实本身）时，保留这条问法，另拆一条问它指向的具体信息是什么、有哪些；原始任务问的是某件事本身是否成立时，不额外拆。\n   【规则 C，不新增具体事物；它高于规则 B】按规则 B 另拆的那条，只能沿用原始任务里已经出现的说法，不得引入新事物；原始任务已经直接写明某项具体信息时，不再为它另拆“具体是什么”。\n   每个方面必须自包含：读者不看原任务也能知道在问谁/什么；不要强行套某类模板；\n2. 判断每条子查询覆盖了哪些方面；\n3. 对没有被子查询覆盖的方面，给出最多 2 条补充子查询；不要重复已有子查询；\n   每个未覆盖方面都必须落到某条补充子查询上，不要留空。\n\n只输出 JSON，不要解释：\n{\n  "facets": [{"text": "<方面问题原文>", "keywords": ["<关键词>"]}],\n  "coverage": [{"facet_index": 0, "covered_by": [1, 2]}],\n  "supplements": [{"facet_indexes": [2], "query": "..."}]\n}\nfacet_index 从 0 开始；covered_by 是子查询编号（从 1 开始）。'


def test_coverage_prompt_unchanged_after_extracting_rules():
    assert _PLAN_COVERAGE_PROMPT == ORIGINAL_COVERAGE_PROMPT
    assert _FACET_RULES.startswith("只把原始任务拆成最小必需方面")
    assert _FACET_RULES.endswith("不要强行套某类模板")


def test_merged_prompt_contains_rules_and_no_example_entities():
    text = build_plan_merged_prompt(max_queries=3, today="2026年12月20日", search_results=None)
    assert _FACET_RULES in text
    assert "sub_queries" in text and "coverage" in text and "facets" in text
    assert not re.search(r"20\d\d年(?!12月20日)", text.split("如需使用当前日期")[0].split("1. 拆方面")[0])
    assert "参考信息（来自一次初步搜索" not in text


def test_merged_prompt_with_reference_results():
    text = build_plan_merged_prompt(
        max_queries=4,
        today="2026年12月20日",
        search_results=[{"title": "参考标题", "body": "参考正文"}],
    )
    assert "参考信息（来自一次初步搜索，只用于把查询写得更具体）：" in text
    assert "参考正文" in text
    assert "参考信息里提到的时事、最新进展或具体细节，可以用来把查询写得更具体。" in text
    assert "4 条搜索查询" in text
