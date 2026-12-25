# -*- coding: utf-8 -*-
"""plan/76：规则直测对表——核对函数状态 × 两位评估员真值。"""
import json
import pathlib

root = pathlib.Path('.')
rep = root / 'outputs/验收证据/plan76/replay'
acc = root / 'outputs/验收证据/plan76/acceptance'

results = {r['fixture_id']: r for r in json.loads((rep / 'replay_results.json').read_text(encoding='utf-8'))['results']}


def load(name):
    p = acc / name
    if not p.exists():
        raise SystemExit(f'缺 {name}')
    d = json.loads(p.read_text(encoding='utf-8'))
    return {x['code']: x.get('answered') for x in d.get('ratings') or []}


A = load('ratings_A_replay.json')
B = load('ratings_B_replay.json')
rows = []
for code, r in sorted(results.items()):
    a, b = A.get(code), B.get(code)
    truth = a if (a is not None and a == b) else None
    rows.append({
        'fixture_id': code,
        'rule_status': r['status'],
        'a': a, 'b': b, 'truth': truth,
        'rule_missing': r['status'] == 'missing',
        'false_declaration': r['status'] == 'missing' and truth is True,
        'true_missing': r['status'] == 'missing' and truth is False,
        'under_declaration': r['status'] == 'answered' and truth is False,
    })

denom = [r for r in rows if r['rule_missing'] and r['truth'] is not None]
true_missing = [r for r in denom if r['truth'] is False]
false_decl = [r for r in denom if r['truth'] is True]
disputed = [r for r in rows if r['truth'] is None]
summary = {
    'fixtures': len(rows),
    'rule_status_counts': {s: sum(1 for r in rows if r['rule_status'] == s)
                           for s in {r['rule_status'] for r in rows}},
    'rule_missing_denom': len(denom),
    'true_missing': len(true_missing),
    'false_declaration': len(false_decl),
    'accuracy': round(len(true_missing) / len(denom), 4) if denom else None,
    'pass': (len(denom) >= 10 and len(true_missing) / len(denom) >= 0.80) if denom else False,
    'under_declaration': sum(1 for r in rows if r['under_declaration']),
    'disputed': len(disputed),
    'rows': rows,
}
(rep / 'replay_acceptance.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({k: v for k, v in summary.items() if k != 'rows'}, ensure_ascii=False, indent=1))
