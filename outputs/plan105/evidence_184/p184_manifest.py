import hashlib, json
from pathlib import Path
HERE=Path('E:/GPT Researcher/outputs/plan105/evidence_184')
rows=[]
for p in sorted(HERE.rglob('*')):
    if not p.is_file(): continue
    rel=p.relative_to(HERE)
    if '__pycache__' in rel.parts or p.name=='MANIFEST.json': continue
    rows.append({'path':rel.as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
manifest={'evidence_dir':'outputs/plan105/evidence_184','note':'计划105指标效度审计（只读复核 evidence_155，不改产品与判分器）','files':rows}
(HERE/'MANIFEST.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=1),encoding='utf-8')
print({'files':len(rows)})
