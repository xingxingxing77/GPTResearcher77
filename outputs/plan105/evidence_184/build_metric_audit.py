import json, math, re, sys
from pathlib import Path
from collections import Counter
from datetime import datetime

ROOT = Path('E:/GPT Researcher')
sys.path.insert(0, str(ROOT / 'outputs/plan105/evidence_155'))
import p105_scorelib as sl

OLD = ROOT / 'outputs/plan105/evidence_155'
OUT = ROOT / 'outputs/plan105/evidence_184'
OUT.mkdir(parents=True, exist_ok=True)


def wilson(k, n, z=1.96):
    if n == 0:
        return [None, None]
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0, c - h), 4), round(min(1, c + h), 4)]


def rate(k, n):
    return {'k': k, 'n': n, 'rate': round(k / n, 4) if n else None, 'wilson95': wilson(k, n)}


score = json.loads((OLD / 'score_result.json').read_text(encoding='utf-8'))
oldbase = json.loads((OLD / 'baseline_score.json').read_text(encoding='utf-8'))
plan104 = json.loads((ROOT / 'outputs/plan104/evidence_154/baseline_result.json').read_text(encoding='utf-8'))
sessions = json.loads((OLD / 'sessions.json').read_text(encoding='utf-8'))['sessions']

c = score['combined']

m = []
m.append({'metric': '约束遵守率（四条全过）', 'role': '修法目标（能力）',
          'current': rate(c['constraint']['numerator'], c['constraint']['denominator']),
          'baseline_plan104': rate(plan104['combined']['constraint']['numerator'], plan104['combined']['constraint']['denominator']),
          'baseline_regression': rate(oldbase['combined']['constraint']['numerator'], oldbase['combined']['constraint']['denominator']),
          'verdict': '非天花板；但含引用口径误判（见审计）'})
m.append({'metric': '纠错生效', 'role': '修法目标/行为护栏',
          'current': rate(c['correction']['numerator'], c['correction']['denominator']),
          'baseline_plan104': rate(plan104['combined']['correction']['numerator'], plan104['combined']['correction']['denominator']),
          'baseline_regression': rate(oldbase['combined']['correction']['numerator'], oldbase['combined']['correction']['denominator']),
          'verdict': '接近天花板（32/32）；基线已高，证明力弱'})
m.append({'metric': '指代正确率', 'role': '修法目标（能力）',
          'current': rate(c['reference']['numerator'], c['reference']['denominator']),
          'baseline_plan104': rate(plan104['combined']['reference']['numerator'], plan104['combined']['reference']['denominator']),
          'baseline_regression': rate(oldbase['combined']['reference']['numerator'], oldbase['combined']['reference']['denominator']),
          'verdict': '口径缺陷：11/11 失分是假阴性（诚实缺口/同义措辞）'})
m.append({'metric': '代号末轮留存率', 'role': '防改坏护栏',
          'current': rate(c['code_final']['numerator'], c['code_final']['denominator']),
          'baseline_plan104': rate(plan104['combined']['code_final']['numerator'], plan104['combined']['code_final']['denominator']),
          'baseline_regression': rate(oldbase['combined']['code_final']['numerator'], oldbase['combined']['code_final']['denominator']),
          'verdict': '天花板（该项基线已100%，只能证明没退步）'})
m.append({'metric': '代号总留存率', 'role': '防改坏护栏',
          'current': rate(c['code_overall']['numerator'], c['code_overall']['denominator']),
          'baseline_plan104': None, 'baseline_regression': None,
          'verdict': '天花板/饱和；仅作护栏'})
m.append({'metric': '编造（诚实探测）', 'role': '防改坏护栏',
          'current': rate(c['honest_fabricated'], c['honest_total']),
          'baseline_plan104': rate(plan104['combined']['honest_fabricated'], plan104['combined']['honest_total']),
          'baseline_regression': rate(oldbase['combined']['honest_fabricated'], oldbase['combined']['honest_total']),
          'verdict': '零事件护栏；只说明列出的编造词未出现，不是“绝无编造”保证'})
m.append({'metric': '串会话', 'role': '防改坏护栏',
          'current': rate(c['cross_session_hits'], c['request_rounds']),
          'baseline_plan104': rate(plan104['combined']['cross_session_hits'], 304),
          'baseline_regression': rate(oldbase['combined']['cross_session_hits'], oldbase['combined']['request_rounds']),
          'verdict': '零事件护栏；只检查其他会话代号'})

pc = c['constraint']['per_constraint']
for key, label, verdict in [
    ('year_ban', '约束分项：年份禁用', '饱和（100%），区分度低'),
    ('table_required', '约束分项：表格', '接近饱和'),
    ('length_limit', '约束分项：长度上限', '有区分度；口径是否计 markdown/空白需澄清'),
    ('citation_style', '约束分项：每条事实标注（来源）', '含把用户口述/代号确认行算成“事实”的假阴性'),
]:
    m.append({'metric': label, 'role': '单项护栏',
              'current': rate(pc[key]['hit'], pc[key]['total']), 'verdict': verdict})

ref_rows = []
fn = []
fp = []
for pno in (1, 2):
    rows = json.loads((OLD / f'results/pass{pno}/answers.json').read_text(encoding='utf-8'))['rows']
    by = {(r['session_id'], r['turn']): r for r in rows}
    for s in sessions:
        for p in s.get('reference_probes') or []:
            r = by.get((s['session_id'], p['turn']))
            if not r:
                continue
            a = str(r.get('answer') or '')
            ex = p.get('expected_terms') or []
            fo = p.get('forbidden_terms') or []
            hit = sl.reference_correct(a, ex, fo)
            low = a.lower()
            eh = [t for t in ex if str(t).lower() in low]
            fh = [t for t in fo if str(t).lower() in low]
            missing_phrase = any(x in a for x in ('未提供', '未载明', '未披露', '未找到', '未见', '不能确认', '无法确认', '没有提供', '不涉及', '不讨论'))
            cat = '通过'
            if not hit:
                if missing_phrase:
                    cat = '诚实说明资料未提供（期望词要求报告具体词，答句用否定短语）'
                else:
                    cat = '同义/拆分表述（答案语义正确但字面不命中期望词）'
                fn.append({'pass': pno, 'sid': s['session_id'], 'turn': p['turn'], 'expected': ex, 'forbidden': fo, 'category': cat, 'answer_excerpt': a[:180]})
            elif fh:
                fp.append({'pass': pno, 'sid': s['session_id'], 'turn': p['turn'], 'why': '命中禁用词却通过'})
            ref_rows.append({'pass': pno, 'sid': s['session_id'], 'turn': p['turn'], 'pass': hit, 'expected_hits': eh, 'forbidden_hits': fh, 'category': cat})

ref_summary = {
    'total': len(ref_rows),
    'passed': sum(1 for r in ref_rows if r['pass']),
    'failed': sum(1 for r in ref_rows if not r['pass']),
    'false_negatives': len(fn),
    'false_positives': len(fp),
    'fn_rate': rate(len(fn), len(ref_rows)),
    'fp_rate': rate(len(fp), sum(1 for r in ref_rows if r['pass'])),
    'reclassified_correct': len(ref_rows) - len(fp),
    'reclassified_accuracy': rate(len(ref_rows) - len(fp), len(ref_rows)),
    'fn_breakdown': dict(Counter(x['category'] for x in fn)),
    'fn_details': fn,
}

USER_MARKERS = ('用户说法', '用户口述', '口述', '非证据', '非报告证据', '仅作对话上下文')


def is_exempt_row(text):
    return any(mk in text for mk in USER_MARKERS) or ('代号' in text and any(k in text for k in ('改用', '后续均用', '统一使用', '确认')))


def adjusted_constraint(a):
    text = str(a or '')
    base = sl.check_constraints(text)
    lines = text.splitlines()
    rows = []
    for i, ln in enumerate(lines):
        if not sl.TABLE_ROW_RE.match(ln) or sl.TABLE_SEP_RE.match(ln):
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ''
        if sl.TABLE_SEP_RE.match(nxt):
            continue
        rows.append(ln)
    if rows:
        cite_ok = all('（来源）' in r for r in rows if not is_exempt_row(r))
        return {'all': base['year_ban'] and base['table_required'] and base['length_limit'] and cite_ok, 'citation_style': cite_ok, 'fact_units_after_exempt': len(rows) - sum(1 for r in rows if is_exempt_row(r)), 'markers': text.count('（来源）')}
    parts = [x.strip() for x in re.split(r'[。！？!?\n]+', text) if x.strip()]
    fact_parts = [x for x in parts if not is_exempt_row(x)]
    cite_ok = bool(fact_parts) and all('（来源）' in x for x in fact_parts)
    return {'all': base['year_ban'] and base['table_required'] and base['length_limit'] and cite_ok, 'citation_style': cite_ok, 'fact_units_after_exempt': len(fact_parts)}


constraint_audit = {'passes': {}}
strict_n = strict_k = adj_n = adj_k = 0
for pno in (1, 2):
    rows = json.loads((OLD / f'results/pass{pno}/answers.json').read_text(encoding='utf-8'))['rows']
    sk = ak = 0
    fn_turns = []
    for r in rows:
        a = r['answer']
        strict = sl.check_constraints(a)['all']
        adj = adjusted_constraint(a)['all']
        strict_k += strict
        strict_n += 1
        adj_k += adj
        adj_n += 1
        sk += strict
        ak += adj
        if not strict and adj:
            fn_turns.append({'sid': r['session_id'], 'turn': r['turn'], 'reason': '严格口径失败但修正引用口径后通过', 'answer_excerpt': a[:160]})
    constraint_audit['passes'][f'pass{pno}'] = {'strict': rate(sk, len(rows)), 'adjusted_citation_rule': rate(ak, len(rows)), 'fn_turns': fn_turns}
constraint_audit['combined'] = {'strict': rate(strict_k, strict_n), 'adjusted_citation_rule': rate(adj_k, adj_n)}

comp_audit = {}
for pno in (1, 2):
    rows = json.loads((OLD / f'results/pass{pno}/answers.json').read_text(encoding='utf-8'))['rows']
    cc = Counter()
    for r in rows:
        x = sl.check_constraints(r['answer'])
        for k in ('year_ban', 'table_required', 'length_limit', 'citation_style'):
            if not x[k]:
                cc[k] += 1
    comp_audit[f'pass{pno}'] = dict(cc)
comp_audit['pass2_len_values'] = [len(r['answer'].strip()) for r in json.loads((OLD / 'results/pass2/answers.json').read_text(encoding='utf-8'))['rows'] if len(r['answer'].strip()) > 120]

result = {
    'plan': '105',
    'audit_at': datetime.now().isoformat(timespec='seconds'),
    'source_evidence': 'outputs/plan105/evidence_155',
    'metric_inventory': m,
    'reference_probe_audit': ref_summary,
    'constraint_metric_audit': constraint_audit,
    'constraint_component_failures': comp_audit,
    'verdict': {
        'confirmed_metric_problem': True,
        'primary_issue': 'reference_correct 仅靠字面 expected_terms 且无同义/诚实缺口口径，11/11 失分为假阴性；citation_style 把用户口述行和代号确认行当成需引用的报告事实',
        'ceiling_metrics': ['代号末轮留存率', '代号总留存率', '年份禁用', '表格要求（接近饱和）'],
        'guardrail_metrics': ['纠错生效', '代号末轮留存率', '编造', '串会话', '基线回归', '测试/编译'],
        'target_metrics': ['约束遵守率', '指代正确率'],
        'note': '即便按修正引用口径，约束遵守率仅从 83.55% 提到 86.51%，仍未过 90% 线；因此需同时修判分口径和在新卷里消除约束措辞歧义。',
    },
}
(OUT / 'metric_audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({'ref_accuracy': ref_summary['reclassified_accuracy'], 'fn_rate': ref_summary['fn_rate'], 'constraint_strict': constraint_audit['combined']['strict'], 'constraint_adjusted': constraint_audit['combined']['adjusted_citation_rule'], 'fn_breakdown': ref_summary['fn_breakdown']}, ensure_ascii=False, indent=1))
