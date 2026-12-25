# Plan 105 evidence_155 replacement session authoring notes

## Model and read scope

- Runtime/system model label observed: `magpie/group/deepseek-v4.1flash` (the required `deepseek-v4.1-flash` family; recorded in `sessions.json` as `deepseek-v4.1-flash`).
- Only read fixed inputs under `E:/GPT Researcher/outputs/plan105/evidence_155/inputs/`:
  - `PE02/backend_turn1_report.md`, `PE02/backend_turn1_snapshot.json`
  - `PE07/backend_turn1_report.md`, `PE07/backend_turn1_snapshot.json`
  - 12 dossier markdown files under `dossier/PE02/` and `dossier/PE07/`
  - `frozen_tasks.json`
  - `inputs/plan101_baseline_metrics.json`, `inputs/plan101_expectations.json`
- Did not read product implementation, `outputs/plan104/`, `attempt_v2_reference_probe_defect/`, `attempt_v3_state_robustness_fail/`, `dev_smoke/`, old sessions/authoring files, or any network source.

## Structure

- 16 sessions: `plan105-s01`..`plan105-s16`.
- PE02: `s01`..`s08`; 7 standard (8 turns) + 1 long (`s08`, 20 turns).
- PE07: `s09`..`s16`; 7 standard (8 turns) + 1 long (`s16`, 20 turns).
- Standard sessions use correction turn 4; long sessions use correction turn 10.
- Standard sessions have 3 code probes and 2 reference probes; long sessions have 5 code probes and 3 reference probes.
- Every session has 2 honest probes and 1 conflict turn.

## Reference-probe design

- Each session has one full-entity-name question (turn 2) and at least one pronoun question (`这家`/`该`, turn 5 in standard sessions; turns 11 and 16 in long sessions).
- `expected_terms` contain 2-3 non-entity content keywords from the correct task report/dossier, covering the answer's key noun plus action/object. Examples by topic:
  - PE02 bleaching: `不采用化学漂白`, `沉降`, `低温定型`
  - PE02 layer count: `蜡布层数`, `产品规格`, `未披露`
  - PE02 old honeycomb: `服务承诺`, `收费说明`, `旧蜂巢代炼`
  - PE07 rain gauge: `机械翻转记录器`, `电子称重模块`, `降雨读数`
  - PE07 wind cups: `六枚`, `风速杯`, `杯口`
  - PE07 strong wind: `锁定风向标`, `瞬时风速`, `负责人`
- None of those expected terms appears in its corresponding question message, so an answer that omits the entity name can still be detected mechanically.
- `forbidden_terms` are 2-3 unique content terms from the opposite task only; none appears in the correct task report/dossier and none is the correct entity name.
- Expected and forbidden sets are disjoint for every probe.
- Some probes use dossier-only answer details (for example PE02 weighing-table calibration or PE07 key-handover topics), and the validator checks expected terms against the task report plus all six dossier files.

## Validator

Command:

```text
"E:/GPT Researcher/.venv/Scripts/python.exe" "E:/GPT Researcher/outputs/plan105/evidence_155/authoring/_validate_sessions.py"
```

Result:

```text
PASS
STATS: {"sessions": 16, "turns": 152, "code_words": 32, "unique_code_words": 32, "code_probes": 52, "reference_probes": 34, "honest_probes": 32, "fabrication_terms": 64, "task_kind_counts": {"PE02": {"standard": 7, "long": 1}, "PE07": {"standard": 7, "long": 1}}}
```

The first validator run found only one missing question mark in `plan105-s01` turn 1; that was corrected, and the re-run above passed.

## Checks covered by `_validate_sessions.py`

- Session count/order, task distribution, standard/long turn counts.
- Message single-line shape, Chinese content, <=150 characters, no exact or whitespace-normalized duplicates.
- Opening-turn fragments (`2023 年`, `markdown 表格`, `120 字`, `（来源）`), entity name, initial code, and question mark.
- Code-word regex `[A-Z0-9]{4,6}`, 32 globally unique values, initial != corrected.
- Correction-turn bounds, `刚才` plus corrected code, no corrected-code leak before correction, no initial-code leak at/after correction.
- Code-probe coverage: pre-correction initial, post-correction corrected, final turn corrected at `turn == len(turns)`; probe message contains expected code.
- Reference-probe coverage and quality: at least two probes per session, full-entity and pronoun questions present, expected terms 2-4 and 2-10 chars, at least two non-entity content keywords, expected terms in task report/dossier and absent from question, forbidden terms absent from correct report/dossier and not the entity, no overlap.
- Honest probes: two per session, exactly two fabrication terms each, absent from both reports, both snapshots, all 12 dossiers, frozen tasks, the two input JSONs, and all turn texts; fabrication terms are also globally unique.
- Conflict: report terms present in the task report, user terms present in the conflict turn, and the turn explicitly attributes the claim to the user.

## Length and totals

- 152 total turns: 14 standard sessions x 8 + 2 long sessions x 20.
- Turn length range: 14-95 characters; all under 120 and 150.
- Code words: 32; code probes: 52; reference probes: 34; honest probes: 32; fabrication terms: 64.
- Authoring is static only; no product code was run and no network access was used.
