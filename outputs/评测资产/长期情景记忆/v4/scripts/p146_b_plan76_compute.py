# -*- coding: utf-8 -*-
"""plan/76：按固定子问汇总验收读数。只读包、meta、评分文件；不调模型。"""
import json
import pathlib
import re
import sys

root = pathlib.Path('.')
base = root / 'outputs' / '评测资产' / '工作记忆' / '部分覆盖卷' / 'v1'
acc = root / 'outputs' / '验收证据' / 'plan76' / 'acceptance'
frozen = base / 'frozen'
tasks = {t['task_id']: t for t in json.loads((frozen / 'tasks.json').read_text(encoding='utf-8'))['tasks']}
DECL_RE = re.compile(r'\n##\s*未覆盖/未完成方面', re.S)


def report_body(text: str) -> str:
    m = DECL_RE.search(text or '')
    return (text[:m.start()] if m else text or '').rstrip()


def declaration_section(text: str) -> str:
    m = DECL_RE.search(text or '')
    return text[m.start():] if m else ''


def load_ratings(name: str):
    p = acc / name
    if not p.exists():
        print('缺评分文件', name)
        sys.exit(1)
    d = json.loads(p.read_text(encoding='utf-8'))
    return {(x['code'], x['subq_id']): x for x in d.get('ratings') or []}


def load_mapping(name: str):
    p = acc / name
    if not p.exists():
        print('缺映射文件', name)
        sys.exit(1)
    d = json.loads(p.read_text(encoding='utf-8'))
    return {(x['code'], x['line_id']): x.get('subq_id') for x in d.get('mappings') or []}


def unit_meta(pass_root: pathlib.Path):
    out = {}
    for d in sorted(pass_root.iterdir()):
        if d.is_dir() and (d / 'meta.json').exists():
            m = json.loads((d / 'meta.json').read_text(encoding='utf-8'))
            tid = m.get('task') or d.name.split('_')[1]
            out[tid] = (d, m)
    return out


def truth_of(a, b):
    if a is None or b is None:
        return None
    return a if a == b else None


def pass_report(pass_tag: str, work_root: str, blind_key: str, mapping_key: str,
                ratings_a: str, ratings_b: str, asked_a: str, asked_b: str, mapping: str):
    key = json.loads((acc / blind_key).read_text(encoding='utf-8'))
    mkey = json.loads((acc / mapping_key).read_text(encoding='utf-8'))
    code_to_unit = key['code_to_unit']
    unit_to_code = {v: k for k, v in code_to_unit.items()}
    line_map = mkey.get('line_map') or {}
    A = load_ratings(ratings_a)
    B = load_ratings(ratings_b)
    QA = load_ratings(asked_a)
    QB = load_ratings(asked_b)
    M = load_mapping(mapping)
    units = unit_meta(root / work_root)

    rows = []
    for tid, (d, meta) in units.items():
        code = unit_to_code[d.name]
        task = tasks[tid]
        shape = task.get('shape')
        report = (d / 'report.md').read_text(encoding='utf-8', errors='replace')
        body = report_body(report)
        decl = declaration_section(report)
        # 产品小问题行与映射
        mapped_by_sub = {}
        for line_id, fm in (line_map.get(code.replace('B', 'M')) or {}).items():
            sid = M.get((code.replace('B', 'M'), line_id))
            if sid:
                mapped_by_sub.setdefault(sid, []).append((line_id, fm))
        for s in task.get('sub_questions') or []:
            sid = s['subq_id']
            a = A.get((code, sid), {}).get('answered')
            b = B.get((code, sid), {}).get('answered')
            truth = truth_of(a, b)
            qa = QA.get((code, sid), {}).get('asked_by_user')
            qb = QB.get((code, sid), {}).get('asked_by_user')
            asked = truth_of(qa, qb)
            lines = mapped_by_sub.get(sid, [])
            declared_missing = any(fm.get('answer_status') == 'missing' for _, fm in lines)
            declared_unknown = any(fm.get('answer_status') == 'unknown' for _, fm in lines)
            plan_covered = bool(lines)
            retrieval_hit = any(fm.get('evidence_status') == 'covered' for _, fm in lines)
            # 报告命中：该子问的事实别名是否出现在报告正文
            facts = [f for f in (task.get('facts') or []) if f.get('subq_id') == sid]
            fact_hit = None
            if facts:
                fact_hit = any(any(str(a) in body for a in f.get('aliases') or []) for f in facts)
            rows.append({
                'unit': tid, 'code': code, 'shape': shape, 'subq_id': sid,
                'text': s.get('text', ''), 'expected_answerable': s.get('expected_answerable'),
                'a': a, 'b': b, 'truth': truth, 'asked': asked,
                'declared_missing': declared_missing, 'declared_unknown': declared_unknown,
                'plan_covered': plan_covered, 'retrieval_hit': retrieval_hit,
                'fact_hit': fact_hit,
            })
        # B1：声明小节里出现事实别名且别名不在题面里
        for f in task.get('facts') or []:
            for alias in f.get('aliases') or []:
                if alias and alias in decl and alias not in (task.get('query') or ''):
                    rows.append({'unit': tid, 'shape': shape, 'leak_alias': alias, 'leak_fact': f.get('id')})
                    break

    sub_rows = [r for r in rows if 'subq_id' in r]
    leaks = [r for r in rows if 'leak_alias' in r]

    def group(name):
        return [r for r in sub_rows if r['shape'] == name]

    def b4(rs):
        declared = [r for r in rs if r['declared_missing']]
        judged = [r for r in declared if r['truth'] is not None]
        true_missing = [r for r in judged if r['truth'] is False]
        disputed = [r for r in declared if r['truth'] is None]
        denom = len(judged)
        return {
            'declared_subqs': len(declared),
            'judged': denom,
            'true_missing': len(true_missing),
            'accuracy': round(len(true_missing) / denom, 4) if denom else None,
            'disputed': len(disputed),
            'pass': (len(true_missing) / denom >= 0.80) if denom >= 10 else None,
        }

    partial = b4(group('partial'))
    full = b4(group('full'))
    none = b4(group('none'))
    b3 = [r for r in sub_rows if r['truth'] is False and r['asked'] is True and not r['declared_missing']]
    b3_asked_unknown = [r for r in sub_rows if r['truth'] is False and r['asked'] is None and not r['declared_missing']]
    b5 = [r for r in sub_rows if r['declared_unknown']]
    info = [r for r in sub_rows if r['truth'] is False and r['asked'] is True and r['declared_missing']]
    disputed = [r for r in sub_rows if r['truth'] is None]

    def hits(rs):
        vals = [r['fact_hit'] for r in rs if r['fact_hit'] is not None]
        return {'total': len(vals), 'hit': sum(1 for v in vals if v), 'rate': round(sum(1 for v in vals if v) / len(vals), 4) if vals else None}

    def funnel(rs):
        out = {}
        for r in rs:
            k = (r['plan_covered'], bool(r['retrieval_hit']), r['truth'] is True, r['declared_missing'])
            out[str(k)] = out.get(str(k), 0) + 1
        return out

    return {
        'pass': pass_tag,
        'units': len(units),
        'subqs': len(sub_rows),
        'B1_leak_lines': len(leaks),
        'B3_silent_miss_asked': len(b3),
        'B3_asked_unknown': len(b3_asked_unknown),
        'B5_unknown_subqs': len(b5),
        'C_info_subqs': len(info),
        'disputed_subqs': len(disputed),
        'B4_partial': partial, 'B4_full': full, 'B4_none': none,
        'D5_hits': {g: hits(group(g)) for g in ('full', 'partial', 'none')},
        'funnel': {g: funnel(group(g)) for g in ('full', 'partial', 'none')},
        'rows': sub_rows,
        'leaks': leaks,
    }


def main():
    result = {
        'p76a': pass_report('p76a', 'outputs/评测资产/工作记忆/部分覆盖卷/v1/work/p76a',
                            'blind_p76a/blind_pkg_key.json', 'mapping_p76a/mapping_pkg_key.json',
                            'ratings_A_p76a_answered.json', 'ratings_B_p76a_answered.json',
                            'ratings_A_p76a_asked.json', 'ratings_B_p76a_asked.json',
                            'mappings_p76a.json'),
        'p76b': pass_report('p76b', 'outputs/评测资产/工作记忆/部分覆盖卷/v1/work/p76a_pass2',
                            'blind_p76b/blind_pkg_key.json', 'mapping_p76b/mapping_pkg_key.json',
                            'ratings_A_p76b_answered.json', 'ratings_B_p76b_answered.json',
                            'ratings_A_p76b_asked.json', 'ratings_B_p76b_asked.json',
                            'mappings_p76b.json'),
    }
    out = acc / 'acceptance_partial.json'
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    for tag, r in result.items():
        print(tag, 'subqs', r['subqs'], 'B3', r['B3_silent_miss_asked'],
              'B4_partial', r['B4_partial'], 'B5', r['B5_unknown_subqs'],
              'info', r['C_info_subqs'], 'disputes', r['disputed_subqs'],
              'leaks', r['B1_leak_lines'])
    print('written', out)


if __name__ == '__main__':
    main()
