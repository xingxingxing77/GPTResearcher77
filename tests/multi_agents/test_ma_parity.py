"""计划 118 任务 1：整图对拍（三份任务）。"""

from __future__ import annotations

import pytest

from ma_harness import record_or_compare, run_scenario


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["single", "revise", "feedback"])
async def test_multi_agent_graph_parity(monkeypatch, tmp_path, scenario):
    snapshot = await run_scenario(monkeypatch, tmp_path, scenario, outcomes=True)
    record_or_compare(scenario, snapshot)
