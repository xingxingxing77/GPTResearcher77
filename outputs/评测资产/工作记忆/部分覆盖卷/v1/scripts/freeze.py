# -*- coding: utf-8 -*-
"""把 draft 冻结成 frozen，并写全文件清单与 SHA。"""
import hashlib
import json
import pathlib
import shutil
import sys
from datetime import datetime

root = pathlib.Path('.')
base = root / 'outputs' / '评测资产' / '工作记忆' / '部分覆盖卷' / 'v1'
draft = base / 'draft'
frozen = base / 'frozen'

if not draft.exists():
    print('draft 不存在')
    sys.exit(1)
if frozen.exists():
    print('frozen 已存在，拒绝覆盖；如需重冻先人工确认删除')
    sys.exit(1)


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


shutil.copytree(draft, frozen)
files = []
for p in sorted(frozen.rglob('*')):
    if p.is_file():
        files.append({
            'path': p.relative_to(frozen).as_posix(),
            'sha256': sha256_file(p),
            'bytes': p.stat().st_size,
        })

tasks_path = frozen / 'tasks.json'
tasks_sha = sha256_file(tasks_path)
source_manifest = json.loads((frozen / 'manifest.json').read_text(encoding='utf-8'))
manifest = {
    'volume': 'partial_answer_v1',
    'frozen_at': datetime.now().isoformat(timespec='seconds'),
    'source_draft': draft.as_posix(),
    'tasks_sha256': tasks_sha,
    'model_self_report': source_manifest.get('model_self_report', ''),
    'files_read': source_manifest.get('files_read', []),
    'file_count': len(files),
    'files': files,
}
(frozen / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps({'frozen': frozen.as_posix(), 'tasks_sha256': tasks_sha, 'file_count': len(files)},
                 ensure_ascii=False))
