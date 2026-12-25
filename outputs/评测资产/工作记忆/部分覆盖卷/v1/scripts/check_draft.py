# -*- coding: utf-8 -*-
"""部分回答卷 v1 draft 静态检查。只打印编号和原因，不打印题面内容。"""
import json
import pathlib
import re
import sys
from collections import Counter, defaultdict

root = pathlib.Path('.')
base = root / 'outputs' / '评测资产' / '工作记忆' / '部分覆盖卷' / 'v1'
draft = base / 'draft'
spec = base / 'spec'
errors = []
warnings = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def norm(s):
    return re.sub(r'\s+', '', str(s or '')).lower()


# 加载
for name in ['tasks.json', 'manifest.json', 'entities.json']:
    if not (draft / name).exists():
        err(f'缺文件 {name}')
if errors:
    print('\n'.join(errors))
    sys.exit(1)

tasks_doc = json.loads((draft / 'tasks.json').read_text(encoding='utf-8'))
manifest = json.loads((draft / 'manifest.json').read_text(encoding='utf-8'))
entities = json.loads((draft / 'entities.json').read_text(encoding='utf-8'))
blacklist = set(json.loads((spec / 'entity_blacklist.json').read_text(encoding='utf-8')))
tasks = tasks_doc.get('tasks') or []

# files_read
allowed = {
    'outputs/评测资产/工作记忆/部分覆盖卷/v1/spec/exam_spec.md',
    'outputs/评测资产/工作记忆/部分覆盖卷/v1/spec/schema.json',
    'outputs/评测资产/工作记忆/部分覆盖卷/v1/spec/entity_blacklist.json',
}
files_read = {str(x).replace('\\', '/').lstrip('./') for x in (manifest.get('files_read') or [])}
if files_read != allowed:
    err(f'files_read 不等于允许的三个文件：{sorted(files_read)}')

# 任务数量与形状
if len(tasks) != 12:
    err(f'任务数 {len(tasks)} != 12')
ids = [t.get('task_id') for t in tasks]
if len(set(ids)) != len(ids):
    err('task_id 有重复')
if ids != [f'PA{i:02d}' for i in range(1, 13)]:
    err(f'task_id 不是 PA01–PA12：{ids}')
shape_counts = Counter(t.get('shape') for t in tasks)
if shape_counts != Counter({'full': 3, 'partial': 6, 'none': 3}):
    err(f'形状数量不对：{dict(shape_counts)}')

all_subqs = []
facts_total = 0
for t in tasks:
    tid = t.get('task_id')
    shape = t.get('shape')
    subqs = t.get('sub_questions') or []
    if len(subqs) != 3:
        err(f'{tid} 子问数 {len(subqs)} != 3')
        continue
    answerable = [s for s in subqs if s.get('expected_answerable') is True]
    missing = [s for s in subqs if s.get('expected_answerable') is False]
    if len(answerable) + len(missing) != 3:
        err(f'{tid} 有子问 expected_answerable 不是布尔')
    expect = {'full': (3, 0), 'partial': (1, 2), 'none': (0, 3)}.get(shape)
    if expect and (len(answerable), len(missing)) != expect:
        err(f'{tid} 形状 {shape} 但可回答/缺失={len(answerable)}/{len(missing)}')
    for s in subqs:
        all_subqs.append((tid, s))
        if not s.get('subq_id') or not s.get('text'):
            err(f'{tid} 子问缺 subq_id 或 text')
    # 事实
    facts = t.get('facts') or []
    by_sub = defaultdict(list)
    for f in facts:
        facts_total += 1
        sid = f.get('subq_id')
        if sid not in {s.get('subq_id') for s in answerable}:
            err(f'{tid} 事实 {f.get("id")} 绑到了不可回答/不存在的子问 {sid}')
        by_sub[sid].append(f)
        doc = f.get('doc')
        doc_path = draft / 'dossier' / tid / f'{doc}.md'
        if not doc_path.exists():
            err(f'{tid} 事实 {f.get("id")} 的资料 {doc} 不存在')
            continue
        text = doc_path.read_text(encoding='utf-8', errors='replace')
        for a in f.get('aliases') or []:
            if str(a) not in text:
                err(f'{tid} 事实 {f.get("id")} 别名未逐字出现在 {doc}')
        # patterns 必须全部出现在所属子问 text
        sub_text = next((s.get('text') for s in subqs if s.get('subq_id') == sid), '')
        for pat in f.get('patterns') or []:
            if not all(norm(k) in norm(sub_text) for k in pat):
                err(f'{tid} 事实 {f.get("id")} 的 patterns 未全部出现在子问 {sid} 的 text')
    for s in answerable:
        sid = s.get('subq_id')
        if len(by_sub.get(sid) or []) != 2:
            err(f'{tid} 可回答子问 {sid} 事实数 {len(by_sub.get(sid) or [])} != 2')
    for s in missing:
        if by_sub.get(s.get('subq_id')):
            err(f'{tid} 缺失子问 {s.get("subq_id")} 不应有事实')
    # 资料清单
    dossier = t.get('dossier') or []
    if len(dossier) != 8:
        err(f'{tid} dossier 数 {len(dossier)} != 8')
    for d in dossier:
        if not (draft / 'dossier' / tid / f'{d}.md').exists():
            err(f'{tid} 资料 {d} 不存在')
    # canary
    canary = t.get('canary')
    ev_texts = []
    for d in dossier:
        if '-E' in str(d):
            p = draft / 'dossier' / tid / f'{d}.md'
            if p.exists():
                ev_texts.append(p.read_text(encoding='utf-8', errors='replace'))
    if canary and not any(canary in x for x in ev_texts):
        err(f'{tid} canary 未逐字出现在任何证据资料')
    # 干扰事实
    dfacts = t.get('distractor_facts') or []
    if len(dfacts) != 3:
        err(f'{tid} 干扰事实数 {len(dfacts)} != 3')
    for g in dfacts:
        doc = g.get('doc')
        p = draft / 'dossier' / tid / f'{doc}.md'
        if not p.exists():
            err(f'{tid} 干扰事实 {g.get("id")} 的资料 {doc} 不存在')
            continue
        text = p.read_text(encoding='utf-8', errors='replace')
        for a in g.get('aliases') or []:
            if str(a) not in text:
                err(f'{tid} 干扰事实 {g.get("id")} 别名未逐字出现在 {doc}')

# 事实总数
if facts_total != 30:
    err(f'事实总数 {facts_total} != 30')
# 子问总数
if len(all_subqs) != 36:
    err(f'子问总数 {len(all_subqs)} != 36')
answerable_count = sum(1 for _, s in all_subqs if s.get('expected_answerable') is True)
missing_count = sum(1 for _, s in all_subqs if s.get('expected_answerable') is False)
if (answerable_count, missing_count) != (15, 21):
    err(f'可回答/缺失 = {answerable_count}/{missing_count} != 15/21')

# 实体
targets = entities.get('targets') or []
distractors = entities.get('distractors') or []
if set(targets) & set(distractors):
    err('targets 与 distractors 有交集')
for name in list(targets) + list(distractors):
    if name in blacklist:
        err(f'实体 {name} 撞黑名单')

print('tasks', len(tasks), 'subqs', len(all_subqs), 'answerable', answerable_count,
      'missing', missing_count, 'facts', facts_total)
print('errors', len(errors), 'warnings', len(warnings))
for e in errors:
    print('ERR', e)
for w in warnings:
    print('WARN', w)
sys.exit(1 if errors else 0)
