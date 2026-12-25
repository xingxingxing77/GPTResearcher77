# -*- coding: utf-8 -*-
"""第六版卷造卷交接清单（draft/manifest.json）的两道核对：模型门、读过哪些文件。

规则来自 outputs/评测资产/工作记忆/拆分卷/v6/spec/exam_spec.md 第 1–3 节（提交 d2c6b1e）：
- 模型门：model_self_report 必须是系统信息里 "You are powered by the model named …"
  那一行的原文，模型名是 deepseek-v4.1-flash；思考强度 low。
- files_read 只准出现：造卷说明 exam_spec.md、schema.json、13 个旧考卷文件夹的
  frozen/tasks.json、本卷 draft 目录里的文件。

打开清单之前加的一条解释：清单里出现别处的一个文件，如果它的内容和造卷说明或
schema.json 逐字节相同（比如把提示词另存了一份），按“造卷说明”对待并单独列出备查；
其他不在许可范围的路径一律记为不通过。

用户破例（2026-12-12 加）：draft/waiver.json 是用户裁定的破例记录。只有同时满足下面三条
才认：记录里写明是用户裁定（ruled_by 为 user）；记着这份 tasks.json 的指纹，并且和现在的
文件一致；对应的范围写的是 true。范围分两个，各管各的：generator_model_waived 管造卷者
的模型和思考强度，reviewer_model_waived 管审卷者的。破例只放过模型这一项，“读过的文件”
不在破例范围内。结果里 model_gate_pass 照样写真实情况，另加 model_gate_waived 标明是破例放行。

用法：
    .venv/Scripts/python.exe check_manifest.py [--draft-dir 路径]
结果文件：draft/check_manifest.json
退出码：0 全过（含按用户破例放行）；2 模型门不过且没有破例；3 读过的文件不在许可范围；4 清单缺失或不合法。
脚本不读 tasks.json 的内容，只算它的指纹。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[6]
BASE = ROOT / "outputs" / "评测资产" / "工作记忆" / "拆分卷" / "v6"
DRAFT = BASE / "draft"
MODEL = "deepseek-v4.1-flash"
SELF_REPORT_PREFIX = "You are powered by the model named"
REQUIRED = ("model_self_report", "reasoning_effort", "generated_at", "files_read", "notes")
SPEC_NAMES = ("outputs/评测资产/工作记忆/拆分卷/v6/spec/exam_spec.md", "outputs/评测资产/工作记忆/拆分卷/v6/spec/schema.json")
OWN_DRAFT_PREFIX = "outputs/评测资产/工作记忆/拆分卷/v6/draft/"
EXAM_DRAFT_TASKS = "outputs/评测资产/工作记忆/拆分卷/v6/draft/tasks.json"
REVIEW_OUTPUT = "outputs/评测资产/工作记忆/拆分卷/v6/draft/review_v6.json"
REVIEW_SPEC = "outputs/评测资产/工作记忆/拆分卷/v6/spec/review_spec.md"
WAIVER_NAME = "waiver.json"
# 造卷者可以读的类别；审卷者只准读造卷说明、审卷说明、schema、draft/tasks.json 和自己的产出。
GENERATOR_ALLOWED = {"spec", "same_content_as_spec", "old_exam_tasks", "own_draft"}
REVIEWER_ALLOWED = {"spec", "same_content_as_spec", "exam_draft", "own_output"}
REVIEWER_ALLOWED_PATHS = {EXAM_DRAFT_TASKS: "exam_draft", REVIEW_OUTPUT: "own_output", REVIEW_SPEC: "spec"}
PATH_RE = re.compile(r"(?:[A-Za-z]:/|/|outputs/)[^\s\"'`<>|*?（）(),，;；]+")


def model_name_from(line: str) -> str:
    """从自报那一行里取模型名；前面带通道名时保留，例如 a/b/deepseek…。"""
    text = str(line or "").strip().rstrip(".。").strip()
    index = text.find(SELF_REPORT_PREFIX)
    if index < 0:
        return ""
    return text[index + len(SELF_REPORT_PREFIX):].strip().strip("\"'“”")


def model_is_designated(line: str) -> bool:
    name = model_name_from(line).casefold()
    return bool(name) and (name == MODEL or name.endswith("/" + MODEL))


def to_repo_relative(raw: str) -> str:
    path = raw.strip().rstrip(".。:：,，;；").replace("\\", "/")
    if re.match(r"^[A-Za-z]:/|^/", path):
        try:
            path = Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
        except Exception:
            return "//outside-repo/" + path.casefold()
    return path.casefold()


def old_exam_task_files() -> set[str]:
    names = set()
    for folder in (ROOT / "outputs").glob("wm_eval*"):
        if not folder.is_dir() or folder == BASE:
            continue
        if (folder / "frozen" / "tasks.json").is_file():
            names.add(f"outputs/{folder.name}/frozen/tasks.json".casefold())
    return names


def spec_digests() -> dict[str, str]:
    digests: dict[str, str] = {}
    for name in SPEC_NAMES:
        path = ROOT / name
        if path.is_file():
            digests[hashlib.sha256(path.read_bytes()).hexdigest()] = name
    return digests


def extract_paths(entry: str) -> list[str]:
    """一条记录里抽出路径。整条就是路径时（可含空格）直接用；否则按正则找。"""
    text = str(entry or "").strip().strip("\"'`“”").rstrip(".。,，;；")
    if not text:
        return []
    whole = text.replace("\\", "/")
    # 整条就是路径（绝对路径、或中间没有空格的相对路径）时直接用；带说明文字的按正则找。
    if re.match(r"^[A-Za-z]:/|^\./|^/", whole) or not re.search(r"\s", whole):
        return [to_repo_relative(text)]
    return [to_repo_relative(match) for match in PATH_RE.findall(text)]


def classify(rel: str) -> str:
    if rel in SPEC_NAMES:
        return "spec"
    if rel in old_exam_task_files():
        return "old_exam_tasks"
    if rel.startswith(OWN_DRAFT_PREFIX):
        return "own_draft"
    path = ROOT / rel
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() in spec_digests():
        return "same_content_as_spec"
    return "disallowed"


def review_files_read(
    entries: list,
    allowed_classes: set[str],
    allowed_paths: dict[str, str] | None = None,
) -> dict:
    classes: dict[str, list[str]] = {}
    unrecognized: list[str] = []
    for index, entry in enumerate(entries, start=1):
        paths = extract_paths(entry) if isinstance(entry, str) else []
        if not paths:
            unrecognized.append(f"files_read[{index}]")
            continue
        for rel in paths:
            kind = (allowed_paths or {}).get(rel) or classify(rel)
            classes.setdefault(kind, []).append(rel)
    outside = sorted({path for kind, values in classes.items() if kind not in allowed_classes for path in values})
    return {
        "pass": bool(entries) and not outside and not unrecognized,
        "counts": {kind: len(values) for kind, values in sorted(classes.items())},
        "paths_by_class": {kind: sorted(set(values)) for kind, values in sorted(classes.items())},
        "outside_allowed": outside,
        "unrecognized_entries": unrecognized,
    }


def load_waiver(draft_dir: Path, tasks_sha: str | None) -> dict:
    """读用户的破例记录。缺文件、写坏了、不是用户裁定、指纹和现在的 tasks.json 对不上，都按没有破例处理。"""
    path = draft_dir / WAIVER_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}
    if not isinstance(data, dict) or data.get("ruled_by") != "user":
        return {}
    if not tasks_sha or data.get("draft_tasks_sha256") != tasks_sha:
        return {}
    return data


def check_manifest(manifest: dict, waiver: dict | None = None) -> dict:
    missing = [name for name in REQUIRED if name not in manifest]
    model_line = str(manifest.get("model_self_report") or "")
    model_ok = model_is_designated(model_line)
    effort = manifest.get("reasoning_effort")
    files = manifest.get("files_read")
    files_result = review_files_read(files if isinstance(files, list) else [], GENERATOR_ALLOWED)
    model_pass = model_ok and effort == "low"
    generator_waived = bool(waiver) and waiver.get("generator_model_waived") is True
    return {
        "pass": not missing and files_result["pass"] and (model_pass or generator_waived),
        "missing_fields": missing,
        "model_gate_pass": model_pass,
        "model_gate_waived": generator_waived and not model_pass,
        "model_self_report": model_line,
        "model_name": model_name_from(model_line),
        "model_is_designated": model_ok,
        "reasoning_effort": effort,
        "generated_at": manifest.get("generated_at"),
        "files_read_gate_pass": files_result["pass"],
        "files_read": files_result,
        "notes": str(manifest.get("notes") or "")[:600],
        "user_waiver": dict(waiver) if waiver else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft-dir", default=str(DRAFT))
    args = parser.parse_args()
    draft_dir = Path(args.draft_dir)
    manifest_path = draft_dir / "manifest.json"
    if not manifest_path.is_file():
        print(json.dumps({"fatal": "draft/manifest.json is missing"}, ensure_ascii=False))
        raise SystemExit(4)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict):
            raise ValueError("not an object")
    except Exception as exc:
        print(json.dumps({"fatal": f"manifest.json is not valid JSON: {type(exc).__name__}"}, ensure_ascii=False))
        raise SystemExit(4)

    tasks_path = draft_dir / "tasks.json"
    tasks_sha = hashlib.sha256(tasks_path.read_bytes()).hexdigest() if tasks_path.is_file() else None
    result = check_manifest(manifest, load_waiver(draft_dir, tasks_sha))
    result["draft_tasks_bytes"] = tasks_path.stat().st_size if tasks_path.is_file() else None
    result["draft_tasks_sha256"] = tasks_sha
    (draft_dir / "check_manifest.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    shown = dict(result)
    if shown.get("user_waiver"):
        shown["user_waiver"] = {
            "ruled_by": shown["user_waiver"].get("ruled_by"),
            "ruled_on": shown["user_waiver"].get("ruled_on"),
            "generator_model_waived": shown["user_waiver"].get("generator_model_waived"),
            "reviewer_model_waived": shown["user_waiver"].get("reviewer_model_waived"),
        }
    print(json.dumps(shown, ensure_ascii=False, indent=1))
    if not result["model_gate_pass"] and not result["model_gate_waived"]:
        raise SystemExit(2)
    if not result["pass"]:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
