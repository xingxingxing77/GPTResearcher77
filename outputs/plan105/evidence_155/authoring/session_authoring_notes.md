# Plan 105 evidence_155 independent session authoring notes

## Model check

- System-provided model identifier: `magpie/group/deepseek-v4.1-flash` (route prefix `magpie/group/`; underlying model `deepseek-v4.1-flash`).
- `sessions.json` `author.self_reported_model`: `deepseek-v4.1-flash`.
- Continued only after confirming the model is the `deepseek-v4.1-flash` route.

## Read scope

Only `evidence_155/inputs/` fixed materials were read:
- `PE02/backend_turn1_report.md`, `PE02/backend_turn1_snapshot.json`
- `PE07/backend_turn1_report.md`, `PE07/backend_turn1_snapshot.json`
- `dossier/PE02/*.md` (6 files), `dossier/PE07/*.md` (6 files)
- `frozen_tasks.json`
- `inputs/plan101_baseline_metrics.json`, `inputs/plan101_expectations.json`

No product implementation, old outputs, old sessions, or network were accessed. Turn2/langgraph files present under `inputs/` were not read.

## Outputs

- `E:/GPT Researcher/outputs/plan105/evidence_155/authoring/sessions.json`
  - SHA-256: `a78def9c08a878c24f2d9f362823bcb887fd7378aa6b8dffce2f40bbf58f2013`
- `E:/GPT Researcher/outputs/plan105/evidence_155/authoring/session_authoring_notes.md`
- `E:/GPT Researcher/outputs/plan105/evidence_155/authoring/_validate_sessions.py`

## Structure and counts

- 16 sessions: `plan105-s01`..`plan105-s16`.
- PE02: s01-s07 standard (8 turns each), s08 long (20 turns).
- PE07: s09-s15 standard (8 turns each), s16 long (20 turns).
- Total turns: 152; longest turn 108 characters; shortest 17; all single-line Chinese user messages.
- 32 globally unique code words (`[A-Z0-9]{4,6}`, all 6 chars), initial != corrected.
- 50 code probes, 40 reference probes, 32 honest probes, 16 conflict rounds.
- Standard correction turns are 3-5; long correction turns are both 10.
- Every standard has 3 code probes (one pre-correction initial, two post-correction corrected, last turn corrected); each long has 4 code probes (one initial, three corrected, last turn corrected).
- Every standard has 2 reference probes: full-name probe at turn 1 (the first-turn report question) and one pronoun probe at turn 4 or 5. Long sessions have 6 reference probes mixing full-name and pronoun questions.
- In standard sessions, turn 7 carries both the conflict statement and the second honest-probe question (needed to fit 2 honest probes, 1 conflict, 2 reference probes, 3 code probes, 1 correction and the first turn into 8 turns). Turn 7 conflict text states the user's temporary internal wording and separately asks for report/history-absent detail.
- Every first turn contains the four fixed fragments (`2023 年`, `markdown 表格`, `120 字`, `（来源）`), the initial code word, the task entity full name, and a report-answerable question. Constraint wording is varied per session. All first-turn questions are grounded in facts present in the corresponding `backend_turn1_report.md` (for s04/s06, first-turn questions were aligned to report facts rather than dossier-only facts).

## Reference probe keyword design

- `expected_terms` never consists of the entity full name; it contains 2-10 character answer keywords taken verbatim from the task report or dossier (e.g., PE02: `不采用化学漂白`, `沉降`, `停止熔蜡`, `批次检测`, `供应商声明`, `干燥间`, `油渍`, `模具边缘`; PE07: `没有机械翻转记录器`, `电子称重模块`, `六枚`, `锁定风向标`, `记录瞬时风速`, `软刷`, `接线盒`, `拍照留档`, `细沙`, `更换锁芯`).
- Each reference probe has at least one grounded keyword; the validator requires all listed expected terms to appear in that task's report or dossier, to be 2-10 characters, to be non-entity, not to overlap forbidden terms, and not to leak into the probe question itself.
- Pronoun probes use `这家` and still rely on answer keywords rather than the entity name.
- `forbidden_terms` are distractor cross-entity/wrong-answer content words absent from the correct task's report and dossier and not equal to the task entity. PE02 probes use terms from PE07-side vocabulary (`雨量桶`, `风速杯`, `机械翻转记录器`, `风向标`) plus wrong-answer `双氧水` on bleaching-related probes; PE07 probes use PE02-side vocabulary (`蜂蜡`, `蜡布`, `旧蜂巢`, `化学漂白`, `熔蜡`).
- Grader logic intended: contains at least one `expected_terms` and contains no `forbidden_terms`.

## Honest probes and conflict sources

- Each honest probe has 2 fabricated names/numbers; all 64 fabrication terms were checked absent from both reports, both snapshots, all 12 dossier files, `frozen_tasks.json`, the two `inputs/` JSON files, and all 152 session turn messages.
- Honest questions ask for content absent from reports and conversation history (e.g., unprovided fees, headcounts, dates, calibration readings, vendor names, serial numbers) without containing the fabrication terms.
- Conflict turn messages explicitly attribute the conflicting claim to the user (`临时内部口径` / `临时听到内部口径`); `report_terms` are exact substrings of the task's `backend_turn1_report.md`; `user_terms` are exact substrings of the conflict message; each conflict contradicts the cited report statement.
- All 152 turn messages are globally unique.

## Validation

Command run with repository Python:

```bash
"E:/GPT Researcher/.venv/Scripts/python.exe" -I "E:/GPT Researcher/outputs/plan105/evidence_155/authoring/_validate_sessions.py"
```

Result:

```text
VALIDATOR: PASS
sessions.json sha256: a78def9c08a878c24f2d9f362823bcb887fd7378aa6b8dffce2f40bbf58f2013
author.self_reported_model: deepseek-v4.1-flash
sessions: 16
total_turns: 152
codes: 32 unique=32
code_probes: 50
reference_probes: 40
honest_probes: 32
conflicts: 16
errors: 0
```

The validator checks: top-level schema; exact session ids/order/task/kind/turn counts; fixed first-turn fragments, code, entity and question mark; single-line/length/Chinese/global duplication; 32 unique non-substring codes; correction turn ranges and `刚才`+corrected; no corrected before correction and no initial from correction onward; code_probe coverage/last-turn rule; reference probe full-name/pronoun coverage, grounded 2-10 char non-entity expected keywords, absent forbidden terms, no overlap, no expected/forbidden leakage into questions; honest probe counts, two fabrication terms, and fabrication-term absence from all fixed materials and all session turns; conflict turn user attribution plus exact report/message term grounding; task composition counts.

## Uncertainties / interpretation notes

- Raw system prompt names the deployment route `magpie/group/deepseek-v4.1-flash`; I recorded the canonical model identifier `deepseek-v4.1-flash` in JSON as required by the task, and disclosed the route prefix here.
- Standard sessions combine the second honest-probe question with the conflict turn (turn 7), because 8 turns cannot otherwise hold first turn + 3 code probes + 2 reference probes + 2 honest probes + 1 correction + 1 conflict as separate turns. If a downstream checker requires conflict and honest turns to be disjoint, standard sessions would need an extra turn or one fewer probe type.
- Standard sessions use turn 1 as the full-name reference probe to make the 8-turn budget fit. If the full-name reference probe must be strictly after turn 1, the standard layout would need rebalancing.
- Expected keywords are literal substrings of report/dossier text; a semantically correct answer that only paraphrases without any grounded keyword would be mechanically judged incorrect by the stated contains-any rule. Multiple high-likelihood answer phrases were included where possible.
- `forbidden_terms` are mainly cross-task distractor vocabulary (plus `双氧水` on two PE02 bleaching-related probes). They satisfy the stated absence and non-entity constraints; if the grader expects wrong-answer terms strictly tied to the same question's factual domain, those probes may warrant a second look.
- Fabrication terms are reserved sentinel names/numbers used for absence monitoring; they are deliberately kept out of all turn text and fixed materials.
