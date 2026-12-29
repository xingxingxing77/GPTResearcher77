from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_checker():
    path = ROOT / "scripts" / "check_comment_sync.py"
    spec = importlib.util.spec_from_file_location("check_comment_sync", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


checker = _load_checker()

CLEAN_SOURCE = '''#!/usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations


def add(a, b):
    return a + b


def guarded():
    try:
        return 1
    except Exception:
        return 0  # noqa: BLE001


VALUE: int = 1  # type: ignore[assignment]


def never_called():
    return 2  # pragma: no cover
'''


def test_clean_source_passes():
    assert checker.check_file("demo_clean.py", CLEAN_SOURCE) == []


def test_module_docstring_reports():
    src = '"""模块说明"""\nVALUE = 1\n'
    errs = checker.check_file("demo_mod.py", src)
    assert any(e["rule"] == "docstring" for e in errs), errs


def test_function_docstring_reports():
    src = 'def f():\n    """函数说明"""\n    return 1\n'
    errs = checker.check_file("demo_func.py", src)
    assert any(e["rule"] == "docstring" for e in errs), errs


def test_class_docstring_reports():
    src = 'class A:\n    """类说明"""\n    pass\n'
    errs = checker.check_file("demo_class.py", src)
    assert any(e["rule"] == "docstring" for e in errs), errs


def test_standalone_comment_reports():
    src = "# 一句解释\nVALUE = 1\n"
    errs = checker.check_file("demo_comment.py", src)
    assert any(e["rule"] == "comment" for e in errs), errs


def test_inline_comment_reports():
    src = "VALUE = 1  # 行尾说明\n"
    errs = checker.check_file("demo_inline.py", src)
    assert any(e["rule"] == "comment" for e in errs), errs


def test_directive_comments_allowed():
    src = "# noqa: BLE001\n# type: ignore[arg-type]\n# pragma: no cover\nVALUE = 1\n"
    assert checker.check_file("demo_directive.py", src) == []


def test_shebang_and_coding_allowed():
    src = "#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\nVALUE = 1\n"
    assert checker.check_file("demo_header.py", src) == []


def test_parse_error_reports():
    errs = checker.check_file("demo_broken.py", "def f(:\n")
    assert any(e["rule"] == "parse_error" for e in errs), errs


def _make_env(tmp_path, monkeypatch, files):
    root = tmp_path / "repo"
    root.mkdir()
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    monkeypatch.setattr(checker, "ROOT", root)
    monkeypatch.setattr(checker, "current_files", lambda: sorted(files))


def test_main_clean_repo_exit_0(tmp_path, monkeypatch):
    _make_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": "def f():\n    return 1\n"})
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 0


def test_main_violation_exit_1(tmp_path, monkeypatch):
    _make_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": 'def f():\n    """说明"""\n    return 1\n'})
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 1


def test_main_reports_comment_exit_1(tmp_path, monkeypatch):
    _make_env(tmp_path, monkeypatch, {"gpt_researcher/demo.py": "# 注释\nVALUE = 1\n"})
    monkeypatch.setattr(sys, "argv", ["check_comment_sync.py"])
    assert checker.main() == 1
