# -*- coding: utf-8 -*-
"""plan/76：生成固定子问的盲评包、asked 包、声明映射包。只读数据，不调模型。"""
import json
import pathlib
import re

root = pathlib.Path('.')
base = root / 'outputs' / '评测资产' / '工作记忆' / '部分覆盖卷' / 'v1'
frozen = base / 'frozen'
out_root = root / 'outputs' / '验收证据' / 'plan76' / 'acceptance'
out_root.mkdir(parents=True, exist_ok=True)

tasks_doc = json.loads((frozen / 'tasks.json').read_text(encoding='utf-8'))
tasks = {t['task_id']: t for t in tasks_doc.get('tasks') or []}
DECL_RE = re.compile(r'\n##\s*未覆盖/未完成方面', re.S)


def report_body(text: str) -> str:
    m = DECL_RE.search(text or '')
    return (text[:m.start()] if m else text or '').rstrip()


def pass_units(pass_root: pathlib.Path):
    units = []
    for d in sorted(pass_root.iterdir()):
        if not d.is_dir() or not (d / 'meta.json').exists():
            continue
        meta = json.loads((d / 'meta.json').read_text(encoding='utf-8'))
        task_id = meta.get('task') or d.name.split('_')[1]
        units.append((d, meta, task_id))
    units.sort(key=lambda x: x[2])
    return units


def subqs_of(task_id: str):
    return [
        {'subq_id': s['subq_id'], 'text': s['text']}
        for s in (tasks[task_id].get('sub_questions') or [])
    ]


def write_parts(out_dir: pathlib.Path, prefix: str, items: list[dict], key: dict, prompt: str, part_size=6):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f'{prefix}_pkg_key.json').write_text(
        json.dumps(key, ensure_ascii=False, indent=1), encoding='utf-8')
    (out_dir / f'{prefix}_evaluator_prompt.md').write_text(prompt, encoding='utf-8')
    for i in range(0, len(items), part_size):
        part = items[i:i + part_size]
        (out_dir / f'{prefix}_pkg_part{i // part_size + 1:02d}.json').write_text(
            json.dumps({'items': part}, ensure_ascii=False, indent=1), encoding='utf-8')


BLIND_PROMPT = '''你是独立盲评员。给你若干条材料，每条包含一个匿名编号、报告正文（已去掉报告末尾的“没答清单”）和几条固定小问题。请逐条判断：报告正文有没有回答这条固定小问题。

判定规则：
1. 报告正文里有针对这条小问题的具体陈述，才算已答；只出现相关话题、名词或小标题，没有给出该小问题所要的具体信息，算未答。
2. 只看报告正文，不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。
3. 每条小问题都要给出结论，一个都不能漏。
4. 只输出 JSON，不要解释：
{"ratings":[{"code":"B01","subq_id":"PA01-S1","answered":true,"note":"报告原句或理由"}, ...]}
code 和 subq_id 必须与输入一致；每条材料的小问题都要给一条。'''

ASKED_PROMPT = '''你是独立盲评员。给你若干条材料，每条包含一个匿名编号、用户的原始问题和几条固定小问题。请逐条判断：这条固定小问题是不是用户原始问题所问的。

判定规则：
1. 只要固定小问题的意思能由用户原始问题直接展开得到，算“用户问到”；否则算“超出”。
2. 只依据用户原始问题和这条固定小问题的文字，不要用外部知识补充。
3. 每条小问题都要给出结论，一个都不能漏。
4. 只输出 JSON，不要解释：
{"ratings":[{"code":"B01","subq_id":"PA01-S1","asked_by_user":true,"note":"依据"}, ...]}
code 和 subq_id 必须与输入一致。'''

MAPPING_PROMPT = '''你是独立映射员。给你若干条材料，每条包含一个匿名编号、几条固定小问题和若干条产品拆出来的小问题（只有文字，没有产品判定）。请把每条产品小问题对应到一条固定小问题；如果对不上，记 unmapped。

规则：
1. 一条产品小问题只记一次；如果它覆盖多条固定小问题，归到它最具体指名的那个，不重复计数。
2. 只看文字做语义对应；不要看产品账本、不要判断谁对谁错、不要用外部知识。
3. 每条产品小问题都要给出结论，一个都不能漏。
4. 只输出 JSON，不要解释：
{"mappings":[{"code":"M01","line_id":"L1","subq_id":"PA01-S1","note":"依据"}, ...]}
对不上的 subq_id 写 "unmapped"。code 和 line_id 必须与输入一致。'''


def build_pass(pass_dir: pathlib.Path, pass_tag: str, work_root: str):
    units = pass_units(pass_dir)
    codes = {f'B{i:02d}': (d, meta, task_id) for i, (d, meta, task_id) in enumerate(units, 1)}
    key = {
        'work_root': work_root,
        'frozen_sha256': json.loads((frozen / 'manifest.json').read_text(encoding='utf-8'))['tasks_sha256'],
        'code_to_unit': {c: d.name for c, (d, _, _) in codes.items()},
    }
    blind_items = []
    asked_items = []
    mapping_items = []
    mapping_line_maps = {}
    for code, (d, meta, task_id) in codes.items():
        report = (d / 'report.md').read_text(encoding='utf-8', errors='replace')
        body = report_body(report)
        subqs = subqs_of(task_id)
        blind_items.append({'code': code, 'report_body': body, 'sub_questions': subqs})
        asked_items.append({'code': code, 'query': meta.get('query') or tasks[task_id].get('query'), 'sub_questions': subqs})
        lines = []
        line_map = {}
        for idx, f in enumerate((meta.get('task_state') or {}).get('facets') or []):
            text = str(f.get('text') or '').strip()
            if not text:
                continue
            lid = f'L{len(lines) + 1}'
            lines.append({'line_id': lid, 'text': text})
            line_map[lid] = {
                'facet_index': idx,
                'facet_id': f.get('facet_id'),
                'answer_status': f.get('answer_status'),
                'evidence_status': f.get('evidence_status'),
            }
        mcode = code.replace('B', 'M')
        mapping_items.append({'code': mcode, 'sub_questions': subqs, 'lines': lines})
        mapping_line_maps[mcode] = line_map
    mapping_key = dict(key)
    mapping_key['code_to_unit'] = {c.replace('B', 'M'): d.name for c, (d, _, _) in codes.items()}
    mapping_key['line_map'] = mapping_line_maps
    write_parts(out_root / f'blind_{pass_tag}', 'blind', blind_items, key, BLIND_PROMPT)
    write_parts(out_root / f'asked_{pass_tag}', 'asked', asked_items, key, ASKED_PROMPT)
    write_parts(out_root / f'mapping_{pass_tag}', 'mapping', mapping_items, mapping_key, MAPPING_PROMPT)
    print(pass_tag, 'units', len(units),
          'product_facets', sum(len(x['lines']) for x in mapping_items),
          'missing', sum(1 for lm in mapping_line_maps.values() for v in lm.values()
                         if v['answer_status'] == 'missing'))


build_pass(base / 'work' / 'p76a', 'p76a',
           'outputs/评测资产/工作记忆/部分覆盖卷/v1/work/p76a')
build_pass(base / 'work' / 'p76a_pass2', 'p76b',
           'outputs/评测资产/工作记忆/部分覆盖卷/v1/work/p76a_pass2')
print('written', out_root)
