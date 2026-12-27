"""注释同步检查脚本（scripts/check_comment_sync.py）行为测试：违规夹具能报错、正常夹具放行。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_checker():
    path = ROOT / "scripts" / "check_comment_sync.py"
    spec = importlib.util.spec_from_file_location("check_comment_sync", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


checker = _load_checker()


class FakeIndex:
    def __init__(self, plans=(), evidence=()):
        self.plans = set(plans)
        self.evidence = set(evidence)
        self.docs = ""

    def plan_present(self, num):
        return str(num) in self.plans

    def token_present(self, pattern, num):
        return str(num) in self.plans

    def evidence_present(self, num):
        return str(num) in self.evidence


GOOD_SOURCE = '''# -*- coding: utf-8 -*-
"""模块说明：阈值依据见知识库 05 §9.1（plan121、evidence_189 已存在）。"""

# 超时上限：120 秒
RERANK_TIMEOUT_SECONDS = 120.0
# 默认阈值 0.65；回滚：改回 0.7
WEAK_EVIDENCE_MAX_SIMILARITY = 0.65


def demo(x):
    """单行说明。"""
    return x + 1
'''


def test_clean_source_passes():
    idx = FakeIndex(plans={"121"}, evidence={"189"})
    assert checker.check_static("demo_clean.py", GOOD_SOURCE, idx) == []


def test_number_mismatch_reports():
    src = '''# 超时上限：20 秒
RERANK_TIMEOUT_SECONDS = 60.0
'''
    errs = checker.check_static("demo_bad_num.py", src, FakeIndex())
    assert any(e["rule"] == "number_mismatch" for e in errs), errs
    assert any("RERANK_TIMEOUT_SECONDS" in e["message"] for e in errs)


def test_threshold_mismatch_reports():
    src = '''# 默认阈值 0.8
WEAK_EVIDENCE_MAX_SIMILARITY = 0.65
'''
    errs = checker.check_static("demo_bad_threshold.py", src, FakeIndex())
    assert any(e["rule"] == "number_mismatch" for e in errs), errs


def test_named_constant_in_docstring_mismatch_reports():
    src = '''def demo():
    """开关 MEMORY_JUDGE_FAIL_CLOSED=True。"""
    return 1

MEMORY_JUDGE_FAIL_CLOSED = False
'''
    errs = checker.check_static("demo_named.py", src, FakeIndex())
    assert any(e["rule"] == "number_mismatch" for e in errs), errs


def test_dangling_plan_reports():
    src = '"""见 plan/99999。"""\n'
    errs = checker.check_static("demo_plan.py", src, FakeIndex(plans={"121"}))
    assert any(e["rule"] == "dangling_ref" and "99999" in e["message"] for e in errs), errs


def test_dangling_evidence_reports():
    src = "# 依据 evidence_9999\nX = 1\n"
    errs = checker.check_static("demo_ev.py", src, FakeIndex(evidence={"189"}))
    assert any(e["rule"] == "dangling_ref" and "evidence_9999" in e["message"] for e in errs), errs


def test_deleted_dir_reference_reports():
    src = '"""流程说明见 量化评测/11-门槛扫描。"""\n'
    errs = checker.check_static("demo_dead_dir.py", src, FakeIndex())
    assert any(e["rule"] == "dangling_ref" and "已删除目录" in e["message"] for e in errs), errs


def test_valid_reference_passes():
    src = '"""见 plan121 与 evidence_189，契约 C1。"""\n'
    errs = checker.check_static("demo_ok_ref.py", src, FakeIndex(plans={"121", "C1"}, evidence={"189"}))
    assert errs == [], errs


def test_historical_change_narrative_not_flagged():
    src = '''# 90→150→240；曾用 20 秒默认值
LLM_GATE_TIMEOUT_SECONDS = 240
'''
    errs = checker.check_static("demo_hist.py", src, FakeIndex())
    assert errs == [], errs


# ---- 检查 3：改代码没同改注释（用临时 git 仓库端到端验证）

def _run_git(cwd, *args):
    import subprocess
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def _init_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.email", "t@example.com")
    _run_git(repo, "config", "user.name", "t")
    return repo


def _commit(repo, rel, content, msg):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    _run_git(repo, "add", rel)
    out = _run_git(repo, "commit", "-q", "-m", msg)
    assert out.returncode == 0, out.stderr


def test_code_changed_without_comment_update_reports(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path)
    v1 = '''# 计算：返回原值加 1
def f(x):
    """加一。"""
    return x + 1
'''
    _commit(repo, "gpt_researcher/demo.py", v1, "v1")
    base = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
    v2 = v1.replace("return x + 1", "return x + 2")
    _commit(repo, "gpt_researcher/demo.py", v2, "v2")
    monkeypatch.setattr(checker, "ROOT", repo)
    errs = checker.check_diff(base, FakeIndex())
    assert any(e["rule"] == "code_changed_comment_stale" and "f" in e["message"] for e in errs), errs


def test_code_and_comment_changed_together_passes(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path)
    v1 = '''# 计算：返回原值加 1
def f(x):
    """加一。"""
    return x + 1
'''
    _commit(repo, "gpt_researcher/demo.py", v1, "v1")
    base = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
    v2 = '''# 计算：返回原值加 2
def f(x):
    """加二。"""
    return x + 2
'''
    _commit(repo, "gpt_researcher/demo.py", v2, "v2")
    monkeypatch.setattr(checker, "ROOT", repo)
    errs = checker.check_diff(base, FakeIndex())
    assert errs == [], errs


def test_comment_only_change_passes(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path)
    v1 = '''def f(x):
    """旧说明。"""
    return x + 1
'''
    _commit(repo, "gpt_researcher/demo.py", v1, "v1")
    base = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
    v2 = '''def f(x):
    """新说明（只改注释）。"""
    return x + 1
'''
    _commit(repo, "gpt_researcher/demo.py", v2, "v2")
    monkeypatch.setattr(checker, "ROOT", repo)
    errs = checker.check_diff(base, FakeIndex())
    assert errs == [], errs


def test_uncommented_function_change_not_forced(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path)
    v1 = 'def f(x):\n    return x + 1\n'
    _commit(repo, "gpt_researcher/demo.py", v1, "v1")
    base = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
    v2 = 'def f(x):\n    return x + 2\n'
    _commit(repo, "gpt_researcher/demo.py", v2, "v2")
    monkeypatch.setattr(checker, "ROOT", repo)
    errs = checker.check_diff(base, FakeIndex())
    assert errs == [], errs


def test_constant_value_changed_without_comment_update_reports(tmp_path, monkeypatch):
    repo = _init_repo(tmp_path)
    v1 = '''# 超时上限：60 秒
RERANK_TIMEOUT_SECONDS = 60.0
'''
    _commit(repo, "gpt_researcher/demo.py", v1, "v1")
    base = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
    v2 = '''# 超时上限：60 秒
RERANK_TIMEOUT_SECONDS = 120.0
'''
    _commit(repo, "gpt_researcher/demo.py", v2, "v2")
    monkeypatch.setattr(checker, "ROOT", repo)
    errs = checker.check_diff(base, FakeIndex())
    assert any(e["rule"] == "code_changed_comment_stale" and "RERANK_TIMEOUT_SECONDS" in e["message"]
               for e in errs), errs


# ---- main() 端到端：基线豁免放行、新增违规报错、--base 模式退出码 ----

def _make_main_env(tmp_path, monkeypatch, files_texts, baseline_entries=None):
    root = tmp_path / "repo"
    root.mkdir()
    for rel, text in files_texts.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    import json
    baseline.write_text(json.dumps({"entries": sorted(baseline_entries or [])}), encoding="utf-8")
    monkeypatch.setattr(checker, "ROOT", root)
    monkeypatch.setattr(checker, "BASELINE", baseline)
    monkeypatch.setattr(checker, "current_files", lambda: sorted(files_texts))
    monkeypatch.setattr(checker, "Index", lambda _root: FakeIndex())
    return root


def test_main_exempts_baseline_entries(tmp_path, monkeypatch):
    src = "# 超时上限：20 秒\nRERANK_TIMEOUT_SECONDS = 60.0\n"
    v = checker.check_static("gpt_researcher/demo.py", src, FakeIndex())[0]
    fp = checker.norm_fp(v["file"], v["rule"], str(v.get("text") or v.get("message") or ""))
    _make_main_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": src}, [fp])
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 0


def test_main_reports_new_violation_exit_1(tmp_path, monkeypatch):
    src = "# 超时上限：20 秒\nRERANK_TIMEOUT_SECONDS = 60.0\n"
    _make_main_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": src}, [])
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 1


def test_main_clean_repo_exit_0(tmp_path, monkeypatch):
    src = "# 超时上限：60 秒\nRERANK_TIMEOUT_SECONDS = 60.0\n"
    _make_main_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": src}, [])
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 0


def test_func_map_distinguishes_same_method_in_different_classes():
    import ast
    src = '''class A:
    def run(self):
        return 1

class B:
    def run(self):
        return 2
'''
    m = checker._func_map(ast.parse(src), src.splitlines())
    assert "A.run" in m and "B.run" in m
    assert m["A.run"]["code"] != m["B.run"]["code"]
