# -*- coding: utf-8 -*-
"""Freeze exam v5r2 (one-field revision of v5) after all checks and review pass."""
from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[6]
BASE = ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v5r2"
OLD = ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v5" / "frozen"
DRAFT = BASE / "draft"
SPEC = BASE / "spec"
EVIDENCE = BASE / "evidence"
FROZEN = BASE / "frozen"
STAGING = BASE / "frozen.tmp"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_file(path: Path) -> dict:
    data = load_json(path)
    return {"pass": data.get("pass") is True}


def main() -> None:
    checks = {
        "static": check_file(DRAFT / "check_static.json"),
        "entities": check_file(DRAFT / "check_entities.json"),
        "probe": check_file(DRAFT / "check_probe.json"),
        "revision": check_file(DRAFT / "check_revision.json"),
        "review": check_file(DRAFT / "review_v5r2.json"),
    }
    if not all(item["pass"] for item in checks.values()):
        raise SystemExit(f"pre-freeze checks failed: {checks}")

    tasks_payload = load_json(DRAFT / "tasks.json")
    fixtures_payload = load_json(DRAFT / "direct_fixtures.json")
    review = load_json(DRAFT / "review_v5r2.json")
    if review.get("pass") is not True:
        raise SystemExit("independent review did not pass")
    if [item.get("task_id") for item in review.get("task_results", [])] != ["PE12"]:
        raise SystemExit("review must cover exactly PE12")
    if not all(item.get("pass") is True for item in review.get("task_results", [])):
        raise SystemExit("review task PE12 failed")

    if FROZEN.exists():
        raise SystemExit(f"frozen directory already exists: {FROZEN}")
    if STAGING.exists():
        raise SystemExit(f"staging directory already exists: {STAGING}")
    STAGING.mkdir(parents=True)

    tasks_bytes = json.dumps(tasks_payload, ensure_ascii=False, indent=1).encode("utf-8")
    (STAGING / "tasks.json").write_bytes(tasks_bytes)
    (STAGING / "direct_fixtures.json").write_bytes(
        json.dumps(fixtures_payload, ensure_ascii=False, indent=1).encode("utf-8")
    )

    for task in tasks_payload["tasks"]:
        task_dir = STAGING / "dossier" / task["task_id"]
        task_dir.mkdir(parents=True)
        for doc in task["dossier"]:
            text = f"# {doc['title']}\n\n{doc['text']}\n"
            (task_dir / f"{doc['doc_id']}.md").write_text(text, encoding="utf-8")

    checks_dir = STAGING / "checks"
    checks_dir.mkdir()
    for name in (
        "check_static.json",
        "check_entities.json",
        "check_probe.json",
        "check_revision.json",
        "review_v5r2.json",
    ):
        shutil.copyfile(DRAFT / name, checks_dir / name)

    shutil.copyfile(DRAFT / "model_identity.json", STAGING / "model_identity.json")

    spec_dir = STAGING / "spec"
    spec_dir.mkdir()
    shutil.copyfile(SPEC / "revision_spec.md", spec_dir / "revision_spec.md")
    shutil.copyfile(SPEC / "schema.json", spec_dir / "schema.json")

    files = sorted(
        (p for p in STAGING.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(STAGING).as_posix(),
    )
    file_rows = [
        {
            "path": p.relative_to(STAGING).as_posix(),
            "sha256": sha256_file(p),
            "bytes": p.stat().st_size,
        }
        for p in files
    ]
    volume_lines = sorted(f"{row['path']}:{row['sha256']}" for row in file_rows)
    revision = load_json(EVIDENCE / "revision.json")
    author = load_json(EVIDENCE / "author_output.json")
    manifest = {
        "volume": tasks_payload["meta"]["volume"],
        "frozen_at": datetime.now().isoformat(timespec="seconds"),
        "tasks_sha256": sha256_bytes(tasks_bytes),
        "volume_sha256": sha256_bytes("\n".join(volume_lines).encode("utf-8")),
        "fingerprint_definition": "SHA-256 over sorted '<relative path>:<file SHA-256>' lines for every frozen file except manifest.json",
        "model": author.get("model"),
        "reasoning_effort": tasks_payload["meta"].get("reasoning_effort"),
        "source_volume": "existence_confirmation_v5",
        "source_tasks_sha256": revision.get("old_query_sha256") and tasks_payload["meta"]["revision"].get("based_on_tasks_sha256"),
        "revision": {
            "changed": "PE12.query only",
            "reviewer_model": review.get("model"),
            "old_query_sha256": revision.get("old_query_sha256"),
            "new_query_sha256": revision.get("new_query_sha256"),
        },
        "file_count": len(file_rows) + 1,
        "files": file_rows,
        "checks": checks,
    }
    (STAGING / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    # old volume must be untouched
    before = load_json(EVIDENCE / "old_v5_frozen_before.json")
    after_files = sorted(p for p in OLD.rglob("*") if p.is_file())
    after = {
        "files": [
            {
                "path": p.relative_to(OLD).as_posix(),
                "sha256": sha256_file(p),
                "bytes": p.stat().st_size,
            }
            for p in after_files
        ]
    }
    (EVIDENCE / "old_v5_frozen_after.json").write_text(
        json.dumps(after, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    untouched = before["files"] == after["files"]
    (EVIDENCE / "old_v5_untouched.json").write_text(
        json.dumps(
            {"untouched": untouched, "file_count": len(after["files"])},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    if not untouched:
        raise SystemExit("old v5 frozen volume changed; refusing to freeze")

    STAGING.rename(FROZEN)
    print(
        json.dumps(
            {
                "frozen": str(FROZEN),
                "tasks_sha256": manifest["tasks_sha256"],
                "volume_sha256": manifest["volume_sha256"],
                "file_count": manifest["file_count"],
                "old_untouched": untouched,
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
