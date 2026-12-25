# -*- coding: utf-8 -*-
"""plan/69：跑单脚本与批跑器的接线测试（不启动服务、不调模型）。

- 跑单脚本校验考卷指纹：新旧两种清单字段名都认，新卷 v3 能加载且指纹与计划一致；
- 账本新字段（答没答）能写进运行结果；
- 批跑器 69A 阶段：24 个单元、两组都开计划覆盖、只由开/关切换答案覆盖检查。
"""
from __future__ import annotations

import hashlib
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p130_c_wm_runner as runner  # noqa: E402
import p134_a_compute_plan67 as scorer  # noqa: E402
import p135_a_plan67_batch as batch  # noqa: E402
import p136_b_plan69_blind_pkg as blindpkg  # noqa: E402

from gpt_researcher.context.context_model import FacetStatus  # noqa: E402
from gpt_researcher.context.research_context import ResearchContext  # noqa: E402

V3_FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen"
V3_SHA = "9cc7aff100598dc836b548d71bf63cfb814936cddd6da5218cf46688e3d8e69c"


# ---------------------------------------------------------------- 指纹校验


def test_verify_frozen_accepts_both_manifest_key_names(tmp_path) -> None:
    tasks = {"tasks": [{"task_id": "T1"}]}
    (tmp_path / "tasks.json").write_text(json.dumps(tasks), encoding="utf-8")
    sha = hashlib.sha256((tmp_path / "tasks.json").read_bytes()).hexdigest()
    for key in ("tasks_sha256", "tasks_json_sha256"):
        (tmp_path / "manifest.json").write_text(json.dumps({key: sha}), encoding="utf-8")
        assert runner.verify_frozen(tmp_path) == tasks, key


def test_verify_frozen_rejects_missing_or_wrong_sha(tmp_path) -> None:
    (tmp_path / "tasks.json").write_text('{"tasks": []}', encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(AssertionError):
        runner.verify_frozen(tmp_path)                      # 清单里没有指纹
    manifest.write_text(json.dumps({"tasks_json_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(AssertionError):
        runner.verify_frozen(tmp_path)                      # 指纹对不上


def test_v3_frozen_volume_loads_with_pinned_sha() -> None:
    """新卷 v3 能被跑单脚本加载，题号 SV301–SV312，指纹与 plan/69 §6 记录一致。"""
    tasks_bytes = (V3_FROZEN / "tasks.json").read_bytes()
    assert hashlib.sha256(tasks_bytes).hexdigest() == V3_SHA
    data = runner.verify_frozen(V3_FROZEN)
    assert [t["task_id"] for t in data["tasks"]] == [f"SV{301 + i}" for i in range(12)]


# ---------------------------------------------------------------- 账本新字段落盘


def test_task_state_dict_carries_answer_fields() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="a"), FacetStatus(facet_id=2, text="b")])
    ctx.record_facet_answers([("answered", "报告原句"), ("missing", "")])
    ctx.record_answer_coverage_meta(source="llm", measured=True, seconds=9.5, error="")
    state = runner._task_state_dict(types.SimpleNamespace(research_context=ctx))
    assert state["answer_coverage"] == 0.5
    assert (state["answer_coverage_source"], state["answer_coverage_measured"]) == ("llm", True)
    assert (state["answer_coverage_seconds"], state["answer_coverage_error"]) == (9.5, "")
    assert [f["answer_status"] for f in state["facets"]] == ["answered", "missing"]
    assert [f["answer_quote"] for f in state["facets"]] == ["报告原句", ""]


def test_task_state_dict_answer_coverage_none_when_not_checked() -> None:
    ctx = ResearchContext(core_query="q")
    ctx.set_facets([FacetStatus(facet_id=1, text="a")])
    state = runner._task_state_dict(types.SimpleNamespace(research_context=ctx))
    assert state["answer_coverage"] is None                 # 未核对不得写成 0
    assert state["answer_coverage_source"] == "off"
    assert state["facets"][0]["answer_status"] == "unknown"


# ---------------------------------------------------------------- 批跑器接线


def _dry_run(monkeypatch, tmp_path, phase: str, extra_args: list[str] | None = None) -> list[dict]:
    """批跑器空跑：不连资料袋服务、不起子进程，只记下每个单元拿到的命令与环境变量。"""
    spec = dict(batch.PHASES[phase])
    spec["work_root"] = tmp_path / phase
    monkeypatch.setitem(batch.PHASES, phase, spec)
    monkeypatch.setattr(batch, "healthz", lambda: None)
    seen: list[dict] = []

    def _fake_run(cmd, cwd=None, env=None, stdout=None, stderr=None, timeout=None):
        seen.append({"cmd": [str(x) for x in cmd], "env": dict(env or {})})
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(batch.subprocess, "run", _fake_run)
    monkeypatch.setattr(sys, "argv", ["p135_a", "--phase", phase, *(extra_args or [])])
    with pytest.raises(SystemExit) as exc:
        batch.main()
    assert exc.value.code == 0
    return seen


def test_batch_69a_units_and_switches(monkeypatch, tmp_path) -> None:
    seen = _dry_run(monkeypatch, tmp_path, "69A")
    assert len(seen) == 24                                   # 12 题 × 开/关
    task_ids = [f"SV{301 + i}" for i in range(12)]
    expected_tags = [f"P69A_{t}_{s}" for s in ("off", "on") for t in task_ids]
    # 子进程由两个线程并发拉起，调用先后不固定；单元集合按排序比，汇总清单的顺序才固定
    assert sorted(c["cmd"][c["cmd"].index("--tag") + 1] for c in seen) == sorted(expected_tags)
    for call in seen:
        tag = call["cmd"][call["cmd"].index("--tag") + 1]
        state = "on" if tag.endswith("_on") else "off"
        env = call["env"]
        # 两组都开着计划覆盖；答案覆盖检查只由 on/off 切换
        assert env["WORKING_MEMORY_PLAN_COVERAGE"] == "true", tag
        assert env["WORKING_MEMORY_ANSWER_COVERAGE"] == ("true" if state == "on" else "false"), tag
        cmd = call["cmd"]
        assert cmd[cmd.index("--phase") + 1] == "69a", tag
        assert cmd[cmd.index("--frozen") + 1].replace("\\", "/").endswith("评测资产/工作记忆/形状卷/v3/frozen"), tag
        assert cmd[cmd.index("--scenario") + 1] == "smoke", tag
        assert "--working-memory" in cmd and "--working-memory-retry" in cmd, tag
        assert env["NO_PROXY"] == "localhost,127.0.0.1,::1", tag
        assert not any(k.upper().endswith("PROXY") and k.upper() != "NO_PROXY" for k in env), tag
    summary = json.loads((tmp_path / "69A" / "p69a" / "batch_69A.json").read_text(encoding="utf-8"))
    assert [r["unit"] for r in summary["rows"]] == expected_tags


def test_batch_interleaved_order_puts_paired_units_together(monkeypatch, tmp_path) -> None:
    """开关交替：同一题的关闭、开启两个单元相邻，顺序按题号；默认顺序（按状态成块）不变。"""
    _dry_run(monkeypatch, tmp_path, "69A", ["--order", "interleaved"])
    rows = json.loads((tmp_path / "69A" / "p69a" / "batch_69A.json").read_text(encoding="utf-8"))["rows"]
    task_ids = [f"SV{301 + i}" for i in range(12)]
    assert [r["unit"] for r in rows] == [f"P69A_{t}_{s}" for t in task_ids for s in ("off", "on")]
    for off, on in zip(rows[::2], rows[1::2]):
        assert (off["state"], on["state"]) == ("off", "on") and off["task"] == on["task"]


def test_batch_1a_phases_keep_old_meaning_of_on_off(monkeypatch, tmp_path) -> None:
    """旧阶段的 on/off 仍然只切换计划覆盖，答案覆盖检查一律关闭。"""
    seen = _dry_run(monkeypatch, tmp_path, "1A")
    assert len(seen) == 24                                   # 6 题 × 2 遍 × 开/关
    for call in seen:
        cmd = call["cmd"]
        tag = cmd[cmd.index("--tag") + 1]
        state = "on" if "_on" in tag else "off"
        assert call["env"]["WORKING_MEMORY_PLAN_COVERAGE"] == ("true" if state == "on" else "false"), tag
        assert call["env"]["WORKING_MEMORY_ANSWER_COVERAGE"] == "false", tag
        assert cmd[cmd.index("--phase") + 1] == "67a-r2", tag


def test_batch_69b_second_pass_runs_on_group_only_with_own_names(monkeypatch, tmp_path) -> None:
    """信息量加跑（plan/69 §3.6）：只跑开启组 12 个单元，单元名用 P69B 前缀、输出另起目录，
    不传 --states 也不会带出关闭组；开关设置与 69A 的开启单元相同。"""
    seen = _dry_run(monkeypatch, tmp_path, "69B")
    expected_tags = [f"P69B_SV{301 + i}_on" for i in range(12)]
    assert len(seen) == 12
    assert sorted(c["cmd"][c["cmd"].index("--tag") + 1] for c in seen) == sorted(expected_tags)
    for call in seen:
        cmd = call["cmd"]
        assert cmd[cmd.index("--phase") + 1] == "69b"
        assert cmd[cmd.index("--out-root") + 1] == "p69a_pass2"
        assert call["env"]["WORKING_MEMORY_PLAN_COVERAGE"] == "true"
        assert call["env"]["WORKING_MEMORY_ANSWER_COVERAGE"] == "true"
        assert "--working-memory" in cmd and "--working-memory-retry" in cmd
    summary = json.loads((tmp_path / "69B" / "p69a_pass2" / "batch_69B.json").read_text(encoding="utf-8"))
    assert summary["states"] == ["on"] and [r["unit"] for r in summary["rows"]] == expected_tags


def test_batch_69b_can_still_narrow_to_one_task(monkeypatch, tmp_path) -> None:
    seen = _dry_run(monkeypatch, tmp_path, "69B", ["--only", "SV303"])
    assert [c["cmd"][c["cmd"].index("--tag") + 1] for c in seen] == ["P69B_SV303_on"]


def test_batch_70a_70b_runs_default_declaration_mode(monkeypatch, tmp_path) -> None:
    """plan/70 v4 验收：两遍各 12 个开启单元，答案覆盖检查开着，声明门按产品默认关闭
    （跑的是只印数量形态；开关不经批跑器打开）。"""
    for phase, prefix, out_root, tag in (("70A", "P70A", "p70a", "70a"),
                                         ("70B", "P70B", "p70a_pass2", "70b")):
        seen = _dry_run(monkeypatch, tmp_path, phase)
        expected = [f"{prefix}_SV{301 + i}_on" for i in range(12)]
        assert len(seen) == 12
        assert sorted(c["cmd"][c["cmd"].index("--tag") + 1] for c in seen) == sorted(expected)
        for call in seen:
            cmd = call["cmd"]
            assert cmd[cmd.index("--phase") + 1] == tag
            assert cmd[cmd.index("--out-root") + 1] == out_root
            assert call["env"]["WORKING_MEMORY_PLAN_COVERAGE"] == "true"
            assert call["env"]["WORKING_MEMORY_ANSWER_COVERAGE"] == "true"
            assert call["env"]["WORKING_MEMORY_DECLARATION_GATE"] == "false"
        summary = json.loads((tmp_path / phase / out_root / f"batch_{phase}.json").read_text(encoding="utf-8"))
        assert summary["states"] == ["on"] and [r["unit"] for r in summary["rows"]] == expected


def test_batch_71a_71b_uses_v4_and_default_declaration_mode(monkeypatch, tmp_path) -> None:
    """plan/71：新卷 v4 两遍各 12 个开启单元；答案覆盖开着，声明门按默认 false。"""
    for phase, prefix, out_root, tag in (("71A", "P71A", "p71a", "71a"),
                                         ("71B", "P71B", "p71a_pass2", "71b")):
        seen = _dry_run(monkeypatch, tmp_path, phase)
        expected = [f"{prefix}_SV{401 + i}_on" for i in range(12)]
        assert len(seen) == 12
        assert sorted(c["cmd"][c["cmd"].index("--tag") + 1] for c in seen) == sorted(expected)
        for call in seen:
            cmd = call["cmd"]
            assert cmd[cmd.index("--phase") + 1] == tag
            assert cmd[cmd.index("--out-root") + 1] == out_root
            assert cmd[cmd.index("--frozen") + 1].replace("\\", "/").endswith("评测资产/工作记忆/形状卷/v4/frozen")
            assert call["env"]["WORKING_MEMORY_PLAN_COVERAGE"] == "true"
            assert call["env"]["WORKING_MEMORY_ANSWER_COVERAGE"] == "true"
            assert call["env"]["WORKING_MEMORY_DECLARATION_GATE"] == "false"
        summary = json.loads((tmp_path / phase / out_root / f"batch_{phase}.json").read_text(encoding="utf-8"))
        assert summary["states"] == ["on"] and [r["unit"] for r in summary["rows"]] == expected


def test_runner_llm_backend_switch(monkeypatch) -> None:
    """plan/70 v5：有 OPENCODE_* 走 opencodego（带会话头），没有回退 ARK。"""
    monkeypatch.setenv("OPENCODE_BASE_URL", "https://opencode.ai/zen/go/v1")
    monkeypatch.setenv("OPENCODE_API_KEY", "oc_test")
    monkeypatch.setenv("OPENCODE_MODEL", "deepseek-v4.1-flash")
    env = runner._llm_env_overrides("P70A_SV301_on")
    assert env["FAST_LLM"] == env["SMART_LLM"] == env["STRATEGIC_LLM"] == "openai:deepseek-v4.1-flash"
    assert env["OPENAI_BASE_URL"] == "https://opencode.ai/zen/go/v1"
    assert "x-opencode-session" in env["LLM_KWARGS"] and "p70a_sv301_on" in env["LLM_KWARGS"]
    # 思考型模型输出额度必须覆盖思考链＋正文（AGENTS §4/§7）
    assert env["FAST_TOKEN_LIMIT"] == env["SMART_TOKEN_LIMIT"] == env["STRATEGIC_TOKEN_LIMIT"] == "65536"
    monkeypatch.delenv("OPENCODE_BASE_URL", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    monkeypatch.setenv("ARK_BASE_URL", "https://ark.example/api")
    monkeypatch.setenv("ARK_API_KEY", "ark_test")
    env2 = runner._llm_env_overrides("P70A_SV301_on")
    assert env2["FAST_LLM"] == "openai:glm-5.3-flash"
    assert env2["OPENAI_BASE_URL"] == "https://ark.example/api/v3"
    assert env2["LLM_KWARGS"] == "{}"


# ---------------------------------------------------------------- 提示词与校准版本一致


def _appendix_a_prompt() -> str:
    """从 plan/69 附录 A 取提示词原文（第一个代码块）。"""
    text = (ROOT / "方案" / "Plan" / "05-工作记忆评测与实现" / "69-答案覆盖检查与逐方面声明-2026-12-05.md").read_text(encoding="utf-8")
    appendix = text.split("## 附录 A", 1)[1]
    return appendix.split("```", 2)[1].strip()


def test_product_prompt_is_the_calibrated_v1_plus_plan70_sentence() -> None:
    """产品提示词以校准过的 v1＋plan/70 加严一句为底；plan/80 补信息位、plan/86 改规则 1/5/9/12。"""
    import p136_a_plan69_replay as replay
    from gpt_researcher.stages import report_writer as writer_mod

    anchor = "判“未回答”时 quote 留空。"
    suffix = "摘录必须与正文逐字一致，不得改写、删减、合并或调整语序。"
    def expected_from(base: str) -> str:
        return base.replace(anchor, anchor + suffix, 1)

    expected = expected_from(replay.PROMPT_V1)
    assert expected.count(suffix) == 1
    # 判定规则部分以校准 v1＋plan/70 加严句为底；plan/80 在其后补 slot 与确认字段。
    # plan/86 改了第 1/5/9/12 条；校准 v1 未改的规则 2/3/4/6 必须逐字保留。
    for kept in (
        "2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。",
        "3. 方面清单里的每一个方面都要给出结论，一个都不能漏。",
        "4. 判“已回答”时，从报告正文原样摘录一句能回答该方面的话；判“未回答”时 quote 留空。",
        "6. 报告只给“可能 / 也许 / 值得关注 / 尚待观察”这类推测时，不算已回答。",
    ):
        assert kept in writer_mod._ANSWER_COVERAGE_PROMPT
    assert writer_mod._ANSWER_COVERAGE_PROMPT.count(suffix) == 1
    # plan/86：报告明确说“资料没有/无法核实”对所有问句都算已回答（kind=absence，带原句）；
    # 存在性问句的“无法确认”仍走确认标记。
    assert "算已回答该信息位：对应 slot 必须是 state=met、kind=absence" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "confirmation_quote 必须与 quote 是同一整句、逐字一致" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert "这类推测时，不算已回答" in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"slots": [{"slot":' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"state": "met"' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"kind": "direct"' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"confirmation_required": false' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert '"confirmation_quote": ""' in writer_mod._ANSWER_COVERAGE_PROMPT
    assert writer_mod._ANSWER_COVERAGE_PROMPT.endswith('facet_index 从 0 开始，与方面清单顺序一致；条数必须等于方面数。')
    assert "示例" not in writer_mod._ANSWER_COVERAGE_PROMPT
    # 输入拼法也与校准重放一致：任务 → 方面清单 → 报告正文
    built = writer_mod._build_answer_coverage_prompt("任务甲", ["方面一", "方面二"], "正文。")
    assert built.endswith("原始任务：任务甲\n方面清单（编号从 0 开始）：\n0. 方面一\n1. 方面二\n报告正文：\n正文。")


def test_batch_stops_starting_new_units_at_budget_cap(monkeypatch, tmp_path) -> None:
    """花费熔断：已完成单元的累计花费到线后，不再启动新单元，并把它们标出来。"""
    spec = dict(batch.PHASES["69A"])
    spec["work_root"] = tmp_path / "budget"
    monkeypatch.setitem(batch.PHASES, "69A", spec)
    monkeypatch.setattr(batch, "healthz", lambda: None)

    def _fake_run(cmd, cwd=None, env=None, stdout=None, stderr=None, timeout=None):
        tag = cmd[cmd.index("--tag") + 1]
        out_dir = (
            Path(cmd[cmd.index("--work-root") + 1])
            / cmd[cmd.index("--out-root") + 1]
            / tag
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "meta.json").write_text(  # 每个单元花 6 美元
            json.dumps({"cost_usd": 6.0, "error": ""}), encoding="utf-8"
        )
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(batch.subprocess, "run", _fake_run)
    monkeypatch.setattr(sys, "argv", ["p135_a", "--phase", "69A", "--parallel", "1", "--budget-cap", "11"])
    with pytest.raises(SystemExit) as exc:
        batch.main()
    assert exc.value.code == 2                               # 有未跑的单元，不算正常结束
    summary = json.loads((tmp_path / "budget" / "p69a" / "batch_69A.json").read_text(encoding="utf-8"))
    ran = [r for r in summary["rows"] if not r.get("skipped_reason")]
    not_run = [r for r in summary["rows"] if r.get("skipped_reason") == "budget_cap"]
    assert len(ran) == 2 and len(not_run) == 22              # 第 2 个跑完后 12 ≥ 11，其余不启动
    assert summary["cost_usd"] == 12.0 and summary["budget_cap"] == 11
    assert all(r["cost_usd"] is None for r in not_run)       # 没跑的单元没有花费


def test_batch_without_budget_cap_runs_everything(monkeypatch, tmp_path) -> None:
    summary_path = tmp_path / "69A" / "p69a" / "batch_69A.json"
    _dry_run(monkeypatch, tmp_path, "69A")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["budget_cap"] is None and summary["cost_usd"] == 0.0
    assert not any(r.get("skipped_reason") for r in summary["rows"])


# ---------------------------------------------------------------- 盲判包（p136_b）

BODY = "## 概况\n\n这一部分回答了第一个方面。\n\n第二段是补充说明。"
DECLARED = BODY + "\n\n## 未覆盖/未完成方面\n\n- 第三个方面：报告未回答\n"


def _fake_run_dir(parent: Path, name: str, report: str, *, error: str = "") -> Path:
    d = parent / name
    d.mkdir(parents=True)
    (d / "report.md").write_text(report, encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({
        "task": "SV301", "error": error,
        "task_state": {"facets": [{"facet_id": 1, "text": "第一个方面问的是什么"},
                                  {"facet_id": 2, "text": "第二个方面问的是什么"},
                                  {"facet_id": 3, "text": "第三个方面问的是什么"}]},
    }), encoding="utf-8")
    return d


def _frozen(tmp_path: Path) -> Path:
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    (frozen / "tasks.json").write_text('{"tasks": []}', encoding="utf-8")
    return frozen


def test_blind_package_strips_declaration_and_hides_unit_names(tmp_path) -> None:
    work = tmp_path / "work"
    _fake_run_dir(work, "P69A_SV301_on", DECLARED)
    _fake_run_dir(work, "P69A_SV301_off", BODY)
    out = tmp_path / "pkg"
    summary = blindpkg.build_package(work, out, _frozen(tmp_path), shard_size=6)

    assert summary["materials"] == 2 and summary["facets"] == 6 and summary["shards"] == 1
    assert summary["skipped"] == 0 and summary["self_check_problems"] == []
    items = json.loads((out / "blind_pkg_part01.json").read_text(encoding="utf-8"))
    assert [it["item"] for it in items] == ["B01", "B02"]
    for it in items:
        assert list(it.keys()) == ["item", "facets", "report"]
        assert it["report"] == BODY                           # 声明小节整段去掉，正文原样
        assert "报告未回答" not in it["report"]
        assert [f["index"] for f in it["facets"]] == [0, 1, 2]  # 方面序号与账本顺序一致
        assert "answer_status" not in json.dumps(it, ensure_ascii=False)
    key = json.loads((out / "blind_pkg_key.json").read_text(encoding="utf-8"))
    assert sorted(key["code_to_unit"].values()) == ["P69A_SV301_off", "P69A_SV301_on"]
    assert key["facets_total"] == 6 and key["declaration_stripped"] is True
    prompt = (out / "blind_evaluator_prompt.md").read_text(encoding="utf-8")
    assert "只输出 JSON" in prompt and "报告未回答" not in prompt


def test_blind_package_shuffle_is_reproducible_and_not_grouped_by_state(tmp_path) -> None:
    work = tmp_path / "work"
    for n in range(301, 307):
        _fake_run_dir(work, f"P69A_SV{n}_on", BODY)
        _fake_run_dir(work, f"P69A_SV{n}_off", BODY)
    frozen = _frozen(tmp_path)
    first = blindpkg.build_package(work, tmp_path / "a", frozen, shard_size=5)
    second = blindpkg.build_package(work, tmp_path / "b", frozen, shard_size=5)
    key_a = json.loads((tmp_path / "a" / "blind_pkg_key.json").read_text(encoding="utf-8"))["code_to_unit"]
    key_b = json.loads((tmp_path / "b" / "blind_pkg_key.json").read_text(encoding="utf-8"))["code_to_unit"]
    assert key_a == key_b and len(key_a) == 12                 # 同一考卷指纹 → 同一顺序
    assert first["shards"] == second["shards"] == 3
    order = [name.rsplit("_", 1)[1] for name in key_a.values()]
    assert order[:6] != ["on"] * 6 and order[:6] != ["off"] * 6  # 不是按状态成块排列


def test_blind_package_skips_error_units_and_flags_leaks(tmp_path) -> None:
    work = tmp_path / "work"
    _fake_run_dir(work, "P69A_SV301_on", BODY + "\n\n批跑单元 P69A_SV301_on 的备注。\n")
    _fake_run_dir(work, "P69A_SV301_off", BODY, error="RuntimeError: 连接断了")
    (work / "P69A_SV302_on").mkdir()
    (work / "P69A_SV302_on" / "meta.json").write_text(json.dumps({
        "task": "SV302", "error": "", "task_state": {"facets": []}}), encoding="utf-8")
    (work / "P69A_SV302_off").mkdir()
    (work / "P69A_SV302_off" / "meta.json").write_text(json.dumps({
        "task": "SV302", "error": "", "task_state": {"facets": [{"facet_id": 1, "text": "某方面"}]}}), encoding="utf-8")
    (work / "P69A_SV302_off" / "report.md").write_text("", encoding="utf-8")
    summary = blindpkg.build_package(work, tmp_path / "pkg", _frozen(tmp_path))
    assert summary["materials"] == 1 and summary["skipped"] == 3
    key = json.loads((tmp_path / "pkg" / "blind_pkg_key.json").read_text(encoding="utf-8"))
    assert {s["unit"]: s["reason"] for s in key["skipped"]} == {
        "P69A_SV301_off": "跑单报错", "P69A_SV302_on": "账本没有方面", "P69A_SV302_off": "报告正文为空",
    }
    # 入包的那份正文里出现了单元名 → 自检必须报出来；报告里只写代号，不把单元名带出来
    assert summary["self_check_problems"] == ["B01 含单元名或批跑前缀"]


def test_blind_package_self_check_covers_second_pass_prefix(tmp_path) -> None:
    """第 2 遍的单元名用 P69B 前缀：正文里出现它，自检同样要报出来。"""
    work = tmp_path / "work"
    _fake_run_dir(work, "P69B_SV301_on", BODY + "\n\n批跑单元 P69B_SV301_on 的备注。\n")
    summary = blindpkg.build_package(work, tmp_path / "pkg", _frozen(tmp_path))
    assert summary["materials"] == 1
    assert summary["self_check_problems"] == ["B01 含单元名或批跑前缀"]


def test_blind_package_main_returns_nonzero_on_self_check_problem(tmp_path, monkeypatch) -> None:
    work = tmp_path / "work"
    _fake_run_dir(work, "P69A_SV301_on", BODY + "\n\n单元 P69A_SV301_on。\n")
    monkeypatch.setattr(sys, "argv", [
        "p136_b", "--work-root", str(work), "--out", str(tmp_path / "pkg"),
        "--frozen", str(_frozen(tmp_path)),
    ])
    assert blindpkg.main() == 1


# ---------------------------------------------------------------- 评估员标签：盲判包代号与钥匙


def test_load_ratings_translates_codes_with_key_and_votes_per_evaluator(tmp_path) -> None:
    key = tmp_path / "key.json"
    key.write_text(json.dumps({"code_to_unit": {"B01": "P69A_SV301_on", "B02": "P69A_SV301_off"}}), encoding="utf-8")
    a = tmp_path / "A.json"
    b = tmp_path / "B.json"
    # 甲漏了 B02；乙对 B02 打了两次（重复条目只能算一票）
    a.write_text(json.dumps({"evaluator": "A", "ratings": [
        {"item": "B01", "facet_index": 0, "answered": True, "note": ""},
        {"item": "B01", "facet_index": 1, "answered": False, "note": ""},
    ]}), encoding="utf-8")
    b.write_text(json.dumps({"evaluator": "B", "ratings": [
        {"item": "B01", "facet_index": 0, "answered": True, "note": ""},
        {"item": "B01", "facet_index": 1, "answered": True, "note": ""},
        {"item": "B02", "facet_index": 0, "answered": True, "note": ""},
        {"item": "B02", "facet_index": 0, "answered": False, "note": ""},
    ]}), encoding="utf-8")
    merged = scorer.load_ratings([str(a), str(b)], str(key))
    assert merged["P69A_SV301_on"][0] == [True, True]
    assert merged["P69A_SV301_on"][1] == [False, True]         # 两人不一致
    assert merged["P69A_SV301_off"][0] == [None, True]         # 甲缺票，乙的第一条生效
    assert "B01" not in merged                                  # 代号已全部翻回单元名
