"""plan85 附1 补算：第六版 4 个已知失败单元的残留片段，与模型事实清单对照。

存档 meta 没存信息位，所以重新走一次产品同一份核对提示词（4 次调用），
再用产品同一份 _coverage_residual_segments 算残留片段，检查事实清单是否拆出这些片段。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
from json_repair import repair_json

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
OUT = HERE / "addendum_residual"
OUT.mkdir(exist_ok=True)

sys.path.insert(0, str(ROOT))
from gpt_researcher.stages import writer  # noqa: E402

TASK_DIRS = {
    "PG01": ROOT / "outputs/plan81/evidence_125/work/p81_v6_glm/P81V6GLM_PG01_on",
    "PG05": ROOT / "outputs/plan81/evidence_125/work/p81_v6_glm/P81V6GLM_PG05_on",
    "PG06": ROOT / "outputs/plan81/evidence_125/work/p81_v6_glm/P81V6GLM_PG06_on",
    "PG10": ROOT / "outputs/plan81/evidence_125/work/p81_v6_glm/P81V6GLM_PG10_on",
}
DECL_HEADINGS = ("## 未覆盖/未完成方面", "## 需要确认的信息")


def load_env() -> dict:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            env.setdefault(key.strip(), value.strip())
    return env


async def main() -> int:
    env = load_env()
    base = os.environ.get("PROBE_BASE_URL") or env["OPENCODE_BASE_URL"].rstrip("/")
    key = os.environ.get("PROBE_API_KEY") or env["OPENCODE_API_KEY"]
    model = os.environ.get("PROBE_MODEL") or env["OPENCODE_MODEL"]
    session = os.environ.get("PROBE_SESSION_ID") or "p129-probe"

    results = []
    async with httpx.AsyncClient(timeout=240, trust_env=False) as client:
        for task_id, unit_dir in TASK_DIRS.items():
            meta = json.loads((unit_dir / "meta.json").read_text(encoding="utf-8"))
            query = str(meta.get("query") or "")
            facets = [str(f.get("text") or "") for f in (meta.get("task_state") or {}).get("facets") or []]
            text = (unit_dir / "report.md").read_text(encoding="utf-8")
            cut = min([i for i in (text.find(h) for h in DECL_HEADINGS) if i >= 0], default=-1)
            body = (text[:cut] if cut >= 0 else text).rstrip()
            prompt = writer._build_answer_coverage_prompt(query, facets, body)
            (OUT / f"{task_id}_prompt.txt").write_text(prompt, encoding="utf-8")
            started = time.monotonic()
            response = await client.post(
                base + "/chat/completions",
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json",
                    "x-opencode-session": session,
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 65536,
                },
            )
            response.raise_for_status()
            data = response.json()
            raw = str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "")
            (OUT / f"{task_id}_response.txt").write_text(raw, encoding="utf-8")
            rows, reason = writer._parse_answer_coverage(raw, len(facets))
            record = {
                "task_id": task_id,
                "seconds": round(time.monotonic() - started, 1),
                "parse_error": reason,
                "usage": data.get("usage"),
                "model_returned": data.get("model"),
                "facets": [],
            }
            if rows is None:
                record["aborted"] = True
            else:
                for facet_text, row in zip(facets, rows):
                    slots = [s for s in (row.get("slots") or []) if isinstance(s, dict)]
                    residuals = writer._coverage_residual_segments(facet_text, slots)
                    record["facets"].append(
                        {
                            "facet": facet_text[:60],
                            "slot_count": len(slots),
                            "slot_states": [s.get("state") for s in slots],
                            "residual_segments": residuals,
                        }
                    )
            results.append(record)
            print(task_id, 'parsed' if rows is not None else reason,
                  'residuals', sum(len(f['residual_segments']) for f in record['facets']), flush=True)

    (OUT / "residuals.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    # 与模型事实清单对照
    checks = []
    for record in results:
        work = HERE / "work" / f"P81V6GLM_{record['task_id']}_on"
        facts = json.loads((work / "facts.json").read_text(encoding="utf-8"))
        produced = writer._normalize_quote_text(" ".join(
            " ".join(str(f.get(k) or "") for k in ("subject", "attribute", "expected")) for f in facts
        ))
        for facet in record["facets"]:
            for segment in facet["residual_segments"]:
                checks.append(
                    {
                        "task_id": record["task_id"],
                        "segment": segment,
                        "covered": writer._normalize_quote_text(segment) in produced,
                        "facet": facet["facet"],
                    }
                )
    covered = sum(1 for c in checks if c["covered"])
    (OUT / "residual_checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"residual_checks {covered}/{len(checks)}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
