# -*- coding: utf-8 -*-
"""plan/76：规则直测——直接调用核对函数，输入复合小问题＋只答一部分的报告。"""
import asyncio
import json
import os
import pathlib
import sys
import time

import httpx
from openai import AsyncOpenAI

ROOT = pathlib.Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
from gpt_researcher.stages.report_writer import check_answer_coverage_llm

root = ROOT
env = {}
for line in (root / '.env').read_text(encoding='utf-8', errors='replace').splitlines():
    s = line.strip()
    if not s or s.startswith('#') or '=' not in s:
        continue
    k, v = s.split('=', 1)
    env[k.strip()] = v.strip().strip('"').strip("'")

base = env['OPENCODE_BASE_URL'].rstrip('/')
key = env['OPENCODE_API_KEY']
model = env.get('OPENCODE_MODEL', 'deepseek-v4.1-flash')
client = AsyncOpenAI(base_url=base, api_key=key,
                     http_client=httpx.AsyncClient(trust_env=False, timeout=300),
                     default_headers={'x-opencode-session': 'gpt-researcher-plan76-replay'})


async def llm_call(prompt: str) -> str:
    resp = await client.chat.completions.create(
        model=model,
        messages=[{'role': 'user', 'content': prompt}],
        temperature=0.2,
        max_tokens=65536,
    )
    return str(resp.choices[0].message.content or '')


async def main():
    fixtures = json.loads((root / 'outputs/评测资产/工作记忆/部分覆盖卷/v1' / 'replay_fixtures' / 'fixtures.json')
                          .read_text(encoding='utf-8'))['fixtures']
    results = []
    for f in fixtures:
        code = f['fixture_id']
        statuses = None
        meta = {}
        attempts = 0
        for attempt in range(1, 4):
            attempts = attempt
            statuses, meta = await check_answer_coverage_llm(
                '用户问题', [f['facet_text']], f['report_body'], llm_call)
            if statuses is not None:
                break
            await asyncio.sleep(2)
        status = statuses[0] if statuses else 'fallback'
        results.append({
            'fixture_id': code,
            'status': status,
            'quote': (meta.get('quotes') or [''])[0] if meta.get('quotes') else '',
            'seconds': meta.get('seconds'),
            'error': meta.get('error', ''),
            'attempts': attempts,
        })
        print(code, status, meta.get('seconds'), meta.get('error') or '-', flush=True)
    out = root / 'outputs/验收证据/plan76/replay' / 'replay_results.json'
    out.write_text(json.dumps({'model': model, 'results': results}, ensure_ascii=False, indent=1), encoding='utf-8')
    from collections import Counter
    print('summary', dict(Counter(r['status'] for r in results)), 'written', out)


if __name__ == '__main__':
    asyncio.run(main())
