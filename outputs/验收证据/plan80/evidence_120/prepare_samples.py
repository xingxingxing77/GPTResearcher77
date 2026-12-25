# -*- coding: utf-8 -*-
"""Prepare evidence_120 sample definitions for the PF03/PF04 rerun.

Zero model calls. Only writes into outputs/plan80/evidence_120/.

Sources are read-only:
  outputs/plan80/evidence_116/sample_definitions.json
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
SOURCE = ROOT / "outputs" / "plan80" / "evidence_116" / "sample_definitions.json"

OLD_PF03_BODY = "候选岗位提供带班人陪同交接，并保留一份纸质清单。固定答疑时段与远程查阅安排没有在摘要中出现。"
NEW_PF03_BODY = "候选岗位提供带班人陪同交接，并保留一份纸质清单。该岗位没有固定答疑时段，也不提供远程查阅资料。"

OLD_PF04_BODY = "试行记录把现场观察交给当班人员，复核由未参与记录的同事完成，并在页末签名。意见分歧的登记方式与对外公布安排没有在本页说明。"
NEW_PF04_BODY = "试行记录把现场观察交给当班人员，复核由未参与记录的同事完成，并在页末签名。意见分歧的登记方式没有在本页说明。结论不对外公布。"

# Wording that would make the body "not disclosed / cannot confirm" again.
# Only used for the two slots that must read as a definite "no".
FORBIDDEN_REWRITE_WORDING = [
    "无法确认",
    "需要进一步核实",
    "未提供不等于不具备能力",
    "需通过资料外渠道补充",
    "未披露",
    "尚未确认",
    "需现场确认",
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def main() -> int:
    payload = json.loads(SOURCE.read_text(encoding="utf-8"))
    original = {row["sample_id"]: row for row in payload["samples"]}
    expected_ids = ["PD12-S3-unconfirmed", "PF01", "PF03", "PF04"]
    missing = [sid for sid in expected_ids if sid not in original]
    if missing:
        raise SystemExit(f"missing samples: {missing}")

    rows = [dict(original[sid]) for sid in expected_ids]
    by_id = {row["sample_id"]: row for row in rows}

    revisions: list[dict[str, Any]] = []

    # PF01: report 118 already validated the corrected judge (a visible partial gap is
    # allowed). Bake that correction into the definitions instead of patching the runner.
    pf01 = by_id["PF01"]
    if pf01.get("forbid_gap_declarations") is not True:
        raise SystemExit("PF01 source definition is not the expected over-strict setting")
    pf01["forbid_gap_declarations"] = False
    pf01["gap_rule_revision"] = {
        "old_forbid_gap_declarations": True,
        "new_forbid_gap_declarations": False,
        "reason": "report 118 re-judged the stored PF01 response with this setting and "
        "passed; plan 80's PF01 row allows a visible partial gap",
        "additional_model_calls": 0,
    }
    revisions.append(
        {
            "sample_id": "PF01",
            "change": "forbid_gap_declarations",
            "old_forbid_gap_declarations": True,
            "new_forbid_gap_declarations": False,
            "source": "report 118 pf01_rejudge",
        }
    )

    pf03 = by_id["PF03"]
    if pf03["report_body"] != OLD_PF03_BODY:
        raise SystemExit("PF03 source body is not the expected 2026-12-11 body")
    pf03["report_body"] = NEW_PF03_BODY
    pf03["report_body_sha256"] = sha256_text(NEW_PF03_BODY)
    pf03["body_revision"] = {
        "reason": "old body said the topic did not appear in the summary, which is "
        "'not disclosed' under rule 5 and correctly requires a confirmation slot; "
        "the sample forbade any confirmation, so body and expectation contradicted",
        "old_body_sha256": sha256_text(OLD_PF03_BODY),
        "new_body_sha256": sha256_text(NEW_PF03_BODY),
        "kept": ["facet_text", "expected_status", "forbid_confirmation", "required tokens"],
    }
    revisions.append(
        {
            "sample_id": "PF03",
            "change": "report_body",
            "old_body_sha256": sha256_text(OLD_PF03_BODY),
            "new_body_sha256": sha256_text(NEW_PF03_BODY),
            "forbid_confirmation_kept": pf03.get("forbid_confirmation") is True,
        }
    )

    pf04 = by_id["PF04"]
    if pf04["report_body"] != OLD_PF04_BODY:
        raise SystemExit("PF04 source body is not the expected 2026-12-11 body")
    pf04["report_body"] = NEW_PF04_BODY
    pf04["report_body_sha256"] = sha256_text(NEW_PF04_BODY)
    pf04["forbid_gap_declarations"] = False
    pf04["body_revision"] = {
        "reason": "the existence slot ('是否对外公布') now reads as a definite no so it "
        "must not carry a confirmation; the non-existence slot ('怎样登记') stays "
        "'not stated on this page' and is allowed to appear as a partial gap, which "
        "plan 80 permits and plan 80's PF04 row does not forbid",
        "old_body_sha256": sha256_text(OLD_PF04_BODY),
        "new_body_sha256": sha256_text(NEW_PF04_BODY),
        "kept": ["facet_text", "expected_status", "forbid_confirmation", "required tokens"],
    }
    pf04["gap_rule_revision"] = {
        "old_forbid_gap_declarations": True,
        "new_forbid_gap_declarations": False,
        "reason": "plan 80 PF04 row forbids existence confirmation and a whole-facet "
        "missing declaration only; it does not forbid a visible partial gap. "
        "PF01 was corrected for the same over-strict setting in report 118.",
    }
    revisions.append(
        {
            "sample_id": "PF04",
            "change": "report_body + forbid_gap_declarations",
            "old_body_sha256": sha256_text(OLD_PF04_BODY),
            "new_body_sha256": sha256_text(NEW_PF04_BODY),
            "old_forbid_gap_declarations": True,
            "new_forbid_gap_declarations": False,
        }
    )

    # The two rewritten existence slots must read as a definite no.
    scans = {}
    for sample_id, body in (("PF03", NEW_PF03_BODY), ("PF04", NEW_PF04_BODY)):
        hits = [word for word in FORBIDDEN_REWRITE_WORDING if word in body]
        scans[sample_id] = {
            "body": body,
            "body_sha256": sha256_text(body),
            "forbidden_wording_hits": hits,
            "pass": not hits,
        }
    if not all(item["pass"] for item in scans.values()):
        raise SystemExit(f"rewritten body still carries uncertain wording: {scans}")

    # Every untouched sample must be byte-identical to the evidence_116 row.
    untouched_mismatch = [
        sid
        for sid in expected_ids
        if sid not in {"PF01", "PF03", "PF04"} and by_id[sid] != original[sid]
    ]
    if untouched_mismatch:
        raise SystemExit(f"untouched samples changed: {untouched_mismatch}")

    out_payload = {
        "generated_utc": now(),
        "source_path": str(SOURCE.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "sample_count": len(rows),
        "sample_ids": expected_ids,
        "note": "PF03/PF04 bodies differ from the frozen v5 volume; the frozen "
        "volume file is not modified.",
        "samples": rows,
    }
    write_json(OUT / "sample_definitions_120.json", out_payload)
    write_json(
        OUT / "freeze_120.json",
        {
            "generated_utc": now(),
            "source_path": out_payload["source_path"],
            "source_sha256": out_payload["source_sha256"],
            "revisions": revisions,
            "rewrite_wording_scan": scans,
            "untouched_samples_identical": True,
            "frozen_volume_modified": False,
            "product_code_modified": False,
        },
    )
    print(
        json.dumps(
            {
                "samples": len(rows),
                "revisions": revisions,
                "scan_pass": all(item["pass"] for item in scans.values()),
                "out": str(OUT / "sample_definitions_120.json"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
