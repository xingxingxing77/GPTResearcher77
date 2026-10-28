"""P9 预置记录：向隔离 FastAPI(8100) POST 删除/布局验证用的测试报告（明确标注测试数据）。"""

import json
import urllib.request

BASE = "http://127.0.0.1:8100"

RECORDS = [
    {
        "id": "p9-del-1-test",
        "question": "p9-del-1 测试删除入口",
        "answer": "# p9-del-1\n\n删除验证用测试记录。",
        "orderedData": [{"type": "report_complete", "output": "# p9-del-1\n\n删除验证用测试记录。"}],
        "chatMessages": [],
        "report_type": "research_report",
    },
    {
        "id": "p9-del-2-test",
        "question": "p9-del-2 测试删除保留",
        "answer": "# p9-del-2\n\n删除保留验证用测试记录。",
        "orderedData": [{"type": "report_complete", "output": "# p9-del-2\n\n删除保留验证用测试记录。"}],
        "chatMessages": [],
        "report_type": "research_report",
    },
    {
        "id": "p9-layout-test",
        "question": "p9-layout 布局切换验证",
        "answer": "# P9 布局验证\n\n验证 copilot 与 research 两种布局的实测读数。",
        "orderedData": [
            {"type": "report_complete", "output": "# P9 布局验证\n\n验证 copilot 与 research 两种布局的实测读数。"},
            {
                "type": "path",
                "output": {
                    "pdf": "outputs/p9-export.pdf",
                    "docx": "outputs/p9-export.docx",
                    "md": "outputs/p9-export.md",
                },
            },
        ],
        "chatMessages": [],
        "report_type": "research_report",
    },
]

out = []
for record in RECORDS:
    request = urllib.request.Request(
        f"{BASE}/api/reports",
        data=json.dumps(record, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        out.append(f"POST {record['id']} -> {response.status} {response.read().decode('utf-8')[:120]}")

with urllib.request.urlopen(f"{BASE}/api/reports", timeout=10) as response:
    listing = json.loads(response.read())
    out.append(f"LIST raw={json.dumps(listing, ensure_ascii=False)[:400]}")

Path_result = "seed-records-result.txt"
with open(Path_result, "w", encoding="utf-8") as handle:
    handle.write("\n".join(out))
print("written to seed-records-result.txt")
