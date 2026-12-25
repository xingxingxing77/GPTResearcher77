# -*- coding: utf-8 -*-
"""第六版卷（计划拆分，plan/81）的存档脚本：前置项全过才把 draft 存成 frozen。

要求的前置项（都在 draft 目录）：
- check_manifest.json：造卷者模型门、读过哪些文件（check_manifest.py 产出）
- check_static.json / check_entities.json / check_probe.json：格式、实体反查、检索预检
  （check_draft.py 产出，里面记着当时 tasks.json 的指纹）
- review_v6.json：独立审卷结果。审卷者要自报模型那一行（deepseek-v4.1-flash）、
  思考强度 low，只读过造卷说明、审卷说明、schema.json、draft/tasks.json 和自己的产出文件；
  14 题逐题 pass=true。

用户破例（2026-12-12）：draft/waiver.json 是用户裁定的破例记录（规则见 check_manifest.py）。
generator_model_waived 为真时，造卷者模型没过也放行；reviewer_model_waived 为真时，审卷者
模型没过也放行。放行不等于核实：存档清单的 model 一栏照实写“未核实”，破例记录原样存进 checks/。

存档内容沿用第五版卷的做法：tasks.json（统一缩进）、dossier/<题号>/<资料编号>.md、
checks/、spec/、model_identity.json、manifest.json（每个文件的字节数和指纹、全卷指纹）。
新卷指纹不得和任何旧卷指纹相同。

用法：
    .venv/Scripts/python.exe freeze_exam.py
退出码：0 存档成功；1 有前置项不过或卷已存在。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[6]
BASE = ROOT / "outputs" / "评测资产" / "工作记忆" / "拆分卷" / "v6"
DRAFT = BASE / "draft"
SPEC = BASE / "spec"
FROZEN = BASE / "frozen"
STAGING = BASE / "frozen.tmp"
VOLUME = "plan_split_v6"
TASK_IDS = [f"PG{i:02d}" for i in range(1, 15)]
CHECK_NAMES = ("check_static.json", "check_entities.json", "check_probe.json")
ALL_RESULT_NAMES = ("check_manifest.json", *CHECK_NAMES, "review_v6.json")
WAIVER_NAME = "waiver.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_manifest import (  # noqa: E402
    REVIEWER_ALLOWED,
    REVIEWER_ALLOWED_PATHS,
    load_waiver,
    model_is_designated,
    model_name_from,
    review_files_read,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def fail(message: str) -> None:
    print(json.dumps({"frozen": False, "reason": message}, ensure_ascii=False, indent=1))
    raise SystemExit(1)


def validate_review(review: dict, task_ids: list[str], model_waived: bool = False) -> dict:
    if review.get("pass") is not True:
        fail("independent review did not pass")
    model_line = str(review.get("reviewer_model_self_report") or "")
    model_ok = model_is_designated(model_line)
    effort_ok = review.get("reasoning_effort") == "low"
    if not (model_ok and effort_ok) and not model_waived:
        fail("reviewer model or reasoning effort is not the designated one and there is no user waiver")
    files = review.get("files_read")
    files_result = review_files_read(
        files if isinstance(files, list) else [], REVIEWER_ALLOWED, REVIEWER_ALLOWED_PATHS
    )
    if not files_result["pass"]:
        fail(f"reviewer files_read gate failed: {files_result['outside_allowed']}")
    results = [item for item in (review.get("task_results") or []) if isinstance(item, dict)]
    ids = [str(item.get("task_id") or "") for item in results]
    if ids != task_ids:
        fail("review task ids do not match the draft order")
    if not all(item.get("pass") is True for item in results):
        failed = [str(item.get("task_id") or "?") for item in results if item.get("pass") is not True]
        print(json.dumps({"review_failed_task_ids": failed}, ensure_ascii=False))
        fail("at least one task review failed")
    return {
        "model_self_report": model_line,
        "model_name": model_name_from(model_line),
        "model_verified": model_ok and effort_ok,
        "model_waived": not (model_ok and effort_ok),
        "files_read_counts": files_result["counts"],
    }


def main() -> None:
    for name in ALL_RESULT_NAMES:
        if not (DRAFT / name).is_file():
            fail(f"missing {name}")
    manifest_check = load_json(DRAFT / "check_manifest.json")
    if not isinstance(manifest_check, dict) or manifest_check.get("pass") is not True:
        fail("manifest gate (model / files read) did not pass")
    checks = {}
    for name in CHECK_NAMES:
        data = load_json(DRAFT / name)
        if not isinstance(data, dict):
            fail(f"{name} is not an object")
        checks[name] = data
    if not all(check.get("pass") is True for check in checks.values()):
        fail("static, entity or retrieval check did not pass")
    review = load_json(DRAFT / "review_v6.json")
    if not isinstance(review, dict):
        fail("review_v6.json is not an object")

    tasks_path = DRAFT / "tasks.json"
    tasks_payload = load_json(tasks_path)
    if not isinstance(tasks_payload, dict):
        fail("tasks.json is not an object")
    tasks = [task for task in (tasks_payload.get("tasks") or []) if isinstance(task, dict)]
    task_ids = [str(task.get("task_id") or "") for task in tasks]
    if task_ids != TASK_IDS:
        fail("draft task ids are not PG01..PG14 in order")

    # 核对结果必须是针对现在这份 tasks.json 跑出来的（指纹一致），防止改了卷没重查。
    current_sha = sha256_file(tasks_path)
    for name, check in checks.items():
        if check.get("draft_tasks_sha256") != current_sha:
            fail(f"{name} was produced for a different tasks.json; rerun check_draft.py")
    if manifest_check.get("draft_tasks_sha256") != current_sha:
        fail("check_manifest.json was produced for a different tasks.json; rerun check_manifest.py")

    # 破例记录只认和现在这份卷指纹一致的那份；而且必须和 check_manifest.json 当时用到的是同一份。
    waiver = load_waiver(DRAFT, current_sha)
    reviewer = validate_review(review, task_ids, waiver.get("reviewer_model_waived") is True)
    generator_waived = manifest_check.get("model_gate_waived") is True
    if generator_waived and not waiver:
        fail("check_manifest.json recorded a waiver, but no valid waiver.json matches this tasks.json")
    if generator_waived and waiver.get("generator_model_waived") is not True:
        fail("check_manifest.json recorded a generator waiver, but waiver.json no longer grants it")

    if FROZEN.exists():
        fail(f"frozen directory already exists: {FROZEN}")
    if STAGING.exists():
        fail(f"staging directory already exists: {STAGING}")
    STAGING.mkdir(parents=True)

    tasks_bytes = json.dumps(tasks_payload, ensure_ascii=False, indent=1).encode("utf-8")
    tasks_sha = sha256_bytes(tasks_bytes)
    (STAGING / "tasks.json").write_bytes(tasks_bytes)
    for task in tasks:
        task_dir = STAGING / "dossier" / str(task["task_id"])
        task_dir.mkdir(parents=True)
        for doc in task.get("dossier") or []:
            if isinstance(doc, dict):
                (task_dir / f"{doc['doc_id']}.md").write_text(
                    f"# {doc['title']}\n\n{doc['text']}\n", encoding="utf-8"
                )

    checks_dir = STAGING / "checks"
    checks_dir.mkdir()
    for name in ALL_RESULT_NAMES:
        shutil.copyfile(DRAFT / name, checks_dir / name)
    if waiver:
        shutil.copyfile(DRAFT / WAIVER_NAME, checks_dir / WAIVER_NAME)

    spec_dir = STAGING / "spec"
    spec_dir.mkdir()
    for name in ("exam_spec.md", "review_spec.md", "schema.json"):
        shutil.copyfile(SPEC / name, spec_dir / name)

    generator_manifest = load_json(DRAFT / "manifest.json")
    generator_line = str(generator_manifest.get("model_self_report") or "") if isinstance(generator_manifest, dict) else ""
    generator_verified = manifest_check.get("model_gate_pass") is True
    model_identity = {
        "identity_source": "each session wrote its own system line into its own result file",
        "generator": {
            "model_self_report": generator_line,
            "model_name": model_name_from(generator_line),
            "model_verified": generator_verified,
            "model_waived": generator_waived,
            "reasoning_effort": generator_manifest.get("reasoning_effort") if isinstance(generator_manifest, dict) else None,
            "files_read_counts": (manifest_check.get("files_read") or {}).get("counts"),
        },
        "reviewer": reviewer,
    }
    (STAGING / "model_identity.json").write_text(
        json.dumps(model_identity, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    old_fingerprints: set[str] = set()
    for manifest_path in (ROOT / "outputs").glob("wm_eval*/frozen/manifest.json"):
        if FROZEN in manifest_path.parents:
            continue
        try:
            old_manifest = load_json(manifest_path)
        except Exception:
            continue
        if not isinstance(old_manifest, dict):
            continue
        for key in ("tasks_sha256", "tasks_json_sha256", "volume_sha256"):
            value = old_manifest.get(key)
            if value:
                old_fingerprints.add(str(value))

    files: list[dict] = []
    volume_lines: list[str] = []
    for path in sorted(STAGING.rglob("*")):
        if not path.is_file() or path.name == "manifest.json":
            continue
        relative = str(path.relative_to(STAGING)).replace("\\", "/")
        digest = sha256_file(path)
        files.append({"path": relative, "sha256": digest, "bytes": path.stat().st_size})
        volume_lines.append(f"{relative}:{digest}")
    volume_sha = sha256_bytes("\n".join(volume_lines).encode("utf-8"))
    if tasks_sha in old_fingerprints or volume_sha in old_fingerprints:
        fail("new fingerprint collides with an old frozen volume")

    manifest = {
        "volume": VOLUME,
        "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tasks_sha256": tasks_sha,
        "volume_sha256": volume_sha,
        "fingerprint_definition": (
            "SHA-256 over sorted '<relative path>:<file SHA-256>' lines for every frozen file except manifest.json"
        ),
        # 模型一栏照实写：核实过才写模型名；用户破例放行的写“未核实”，不冒充指定模型。
        "model": "deepseek-v4.1-flash" if generator_verified else "not verified (accepted by user waiver)",
        "reasoning_effort": "low" if generator_verified else "not verified (accepted by user waiver)",
        "generator_model_verified": generator_verified,
        "generator_model_waived": generator_waived,
        "reviewer_model_verified": reviewer["model_verified"],
        "user_waiver": waiver or None,
        "file_count": len(files) + 1,
        "files": files,
        "checks": {
            "manifest_gate": {
                "pass": manifest_check.get("pass"),
                "model_gate_pass": manifest_check.get("model_gate_pass"),
                "model_gate_waived": manifest_check.get("model_gate_waived"),
                "model_self_report": manifest_check.get("model_self_report"),
                "files_read_counts": (manifest_check.get("files_read") or {}).get("counts"),
            },
            "static": {
                "pass": checks["check_static.json"].get("pass"),
                "model_labels_waived": checks["check_static.json"].get("model_labels_waived"),
                "tasks": checks["check_static.json"].get("tasks"),
            },
            "entities": {"pass": checks["check_entities.json"].get("pass")},
            "retrieval": {
                "pass": checks["check_probe.json"].get("pass"),
                "positive": checks["check_probe.json"].get("positive"),
                "negative": checks["check_probe.json"].get("negative"),
            },
            "independent_review": review,
        },
    }
    (STAGING / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(STAGING, FROZEN)
    print(
        json.dumps(
            {
                "frozen": True,
                "tasks_sha256": tasks_sha,
                "volume_sha256": volume_sha,
                "file_count": manifest["file_count"],
                "model": manifest["model"],
                "reasoning_effort": manifest["reasoning_effort"],
                "generator_model_waived": generator_waived,
                "reviewer_model_verified": reviewer["model_verified"],
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
