import json, re, sys
from pathlib import Path
from datetime import datetime
sys.path.insert(0,'E:/GPT Researcher/outputs/plan105/evidence_155')
import p105_scorelib as sl
here=Path('E:/GPT Researcher/outputs/plan105/evidence_155')

def visible_chars(text):
    t=str(text or '')
    t=re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', t)
    lines=[ln for ln in t.splitlines() if not sl.TABLE_SEP_RE.match(ln)]
    t='\n'.join(lines)
    return len(re.sub(r'[\s|`*_#]', '', t))

USER_MARKERS=('用户说法','用户口述','口述','非证据','非报告证据','仅作对话上下文')
def is_exempt(row):
    if any(m in row for m in USER_MARKERS): return True
    if '代号' in row and any(k in row for k in ('改用','后续均用','统一使用','已确认','确认，')): return True
    return False

def data_rows(text):
    lines=str(text or '').splitlines(); rows=[]
    for i,ln in enumerate(lines):
        if not sl.TABLE_ROW_RE.match(ln) or sl.TABLE_SEP_RE.match(ln): continue
        nxt=lines[i+1] if i+1<len(lines) else ''
        if sl.TABLE_SEP_RE.match(nxt): continue
        rows.append(ln)
    return rows

def adjusted_cite(text):
    rows=data_rows(text)
    if rows:
        return all('（来源）' in r for r in rows if not is_exempt(r))
    parts=[x.strip() for x in re.split(r'[。！？!?\n]+',text) if x.strip()]
    facts=[x for x in parts if not is_exempt(x)]
    return bool(facts) and all('（来源）' in x for x in facts)

def adj(a):
    b=sl.check_constraints(a)
    return {'year_ban':b['year_ban'],'table_required':b['table_required'],'length_limit':visible_chars(a)<=120,'citation_style':adjusted_cite(a),'all':b['year_ban'] and b['table_required'] and visible_chars(a)<=120 and adjusted_cite(a)}

res={'strict':[0,0],'cite_adjusted':[0,0],'length_adjusted':[0,0],'both_adjusted':[0,0],'by_pass':{}}
for pno in (1,2):
    rows=json.loads((here/f'results/pass{pno}/answers.json').read_text(encoding='utf-8'))['rows']
    s=res['by_pass'].setdefault(f'pass{pno}',{'strict':[0,0],'cite_adjusted':[0,0],'length_adjusted':[0,0],'both_adjusted':[0,0]})
    for r in rows:
        a=r['answer']; b=sl.check_constraints(a); x=adj(a)
        res['strict'][0]+=b['all']; res['strict'][1]+=1; s['strict'][0]+=b['all']; s['strict'][1]+=1
        c=b['year_ban'] and b['table_required'] and b['length_limit'] and adjusted_cite(a)
        l=b['year_ban'] and b['table_required'] and visible_chars(a)<=120 and b['citation_style']
        res['cite_adjusted'][0]+=c; res['cite_adjusted'][1]+=1; s['cite_adjusted'][0]+=c; s['cite_adjusted'][1]+=1
        res['length_adjusted'][0]+=l; res['length_adjusted'][1]+=1; s['length_adjusted'][0]+=l; s['length_adjusted'][1]+=1
        res['both_adjusted'][0]+=x['all']; res['both_adjusted'][1]+=1; s['both_adjusted'][0]+=x['all']; s['both_adjusted'][1]+=1
for k,v in res.items():
    if isinstance(v,list):
        res[k]={'k':v[0],'n':v[1],'rate':round(v[0]/v[1],4) if v[1] else None}
for pn,sv in res['by_pass'].items():
    for k,v in list(sv.items()):
        sv[k]={'k':v[0],'n':v[1],'rate':round(v[0]/v[1],4) if v[1] else None}
res['note']='Sensitivity only: adjusted_cite exempts user-statement/user-quote rows and code-confirmation rows, requires literal （来源） on remaining report-fact rows; length_adjusted strips links/separators/markdown symbols/whitespace (visible characters); not the pre-registered criterion.'
(Path('E:/GPT Researcher/outputs/plan105/evidence_184/sensitivity.json')).write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding='utf-8')
print(json.dumps(res,ensure_ascii=False,indent=1))
