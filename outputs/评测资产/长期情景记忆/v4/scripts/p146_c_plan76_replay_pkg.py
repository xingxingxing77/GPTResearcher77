# -*- coding: utf-8 -*-
"""plan/76：生成规则直测的盲评包（12 条复合夹具）。"""
import json
import pathlib

root = pathlib.Path('.')
fixtures = json.loads((root / 'outputs/评测资产/工作记忆/部分覆盖卷/v1' / 'replay_fixtures' / 'fixtures.json').read_text(encoding='utf-8'))['fixtures']
out = root / 'outputs/验收证据/plan76/replay'
out.mkdir(parents=True, exist_ok=True)

prompt = '''你是独立盲评员。给你若干条材料，每条包含一个匿名编号、一条复合小问题（一次问 2–3 件事）和一段报告正文。请逐条判断：报告正文有没有回答这条复合小问题。

判定规则：
1. 报告正文里有针对这条复合小问题的具体陈述，就算“已答”，哪怕只回答了其中一部分；只出现相关话题、名词或小标题，没有给出具体信息，算“未答”。
2. 报告明确写“没有 / 未披露 / 未涉及 / 无法确认”的，算“未答”。
3. 只看报告正文，不要用外部知识补答，不评价回答对不对。
4. 每条都要给结论，一个不漏。
5. 只输出 JSON，不要解释：
{"ratings":[{"code":"R01","answered":true,"note":"报告原句或理由"}, ...]}
code 必须与输入一致。'''
(out / 'replay_evaluator_prompt.md').write_text(prompt, encoding='utf-8')

items = [{'code': f'R{i:02d}', 'facet_text': f['facet_text'], 'report_body': f['report_body']}
         for i, f in enumerate(fixtures, 1)]
key = {'code_to_fixture': {x['code']: x['code'] for x in items}, 'count': len(items)}
(out / 'replay_pkg_key.json').write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding='utf-8')
for i in range(0, len(items), 6):
    part = items[i:i + 6]
    (out / f'replay_pkg_part{i // 6 + 1:02d}.json').write_text(
        json.dumps({'items': part}, ensure_ascii=False, indent=1), encoding='utf-8')
print('replay package', len(items))
