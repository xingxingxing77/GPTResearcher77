# -*- coding: utf-8 -*-
"""plan/58 P0：构建工作记忆评测 smoke 卷（WM001）。

用法：
    .venv/Scripts/python.exe p130_a_build_wm_frozen.py

产物：
    outputs/wm_eval/frozen/tasks.json
    outputs/wm_eval/frozen/dossier/WM001/*.md
    outputs/wm_eval/frozen/manifest.json

设计约束（plan/58 §5）：
- 资料袋 6 篇：3 证据（E1-E3）+ 3 干扰（D1-D3），每篇 300–800 字，正文含唯一识别词；
- 标准要点绑定唯一证据文档，含别名与可接受查询模式；
- 干扰事实只出现在干扰文档；
- 暗记只出现在一篇证据文档（用于串台回归）。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval" / "frozen"
DOSSIER = FROZEN / "dossier"

DOCS = {
    "WM001-E1": """[WM001-E1] 星澜能源"海晏一期"海上风电项目情况

2023 年 4 月，星澜能源（宁波）获得"海晏一期"海上风电项目开发配额，规模为 1200 兆瓦。项目位于东海海域，离岸约 32 公里，规划安装 96 台 12.5 兆瓦机组。项目于 2024 年 3 月正式开工，按计划于 2025 年 6 月 30 日实现全容量并网。公司内部将该项目代号定为 KX7Q。项目总投资约 84 亿元，配套建设一座 220 千伏海上升压站，所发电力通过海底电缆接入省级电网。

海晏一期是星澜能源在东海布局的第一个百万千瓦级海上风电基地。项目采用单桩基础与导管架混合方案，施工窗口集中在每年 4 月至 9 月。公司计划在项目周边同步建设运维母港，并通过分批投产方式降低并网风险。项目建成后预计年发电量约 38 亿千瓦时，可满足约 120 万户家庭的年度用电需求。""",
    "WM001-E2": """[WM001-E2] 星澜能源"澜川二期"海上风电项目获批

2025 年 1 月，星澜能源获批"澜川二期"海上风电项目，开发配额为 800 兆瓦。项目位于黄海海域，规划安装 64 台 12.5 兆瓦机组，计划 2026 年 5 月开工，预计 2027 年 3 月全容量并网。项目同步配套建设 200 兆瓦时储能设施，总投资约 56 亿元。

该项目是公司第三个海上风电基地，也是其在黄海区域的首个大型项目。项目将试点应用 16 兆瓦级机组样机，并接入省级电力现货市场交易。公司表示，澜川二期的建设周期约为 22 个月，施工期将避开冬季大风窗口，采用预制舱式升压站缩短海上作业时间。项目建成后，预计年上网电量约 24 亿千瓦时。""",
    "WM001-E3": """[WM001-E3] 星澜能源公司概况

星澜能源股份有限公司总部位于浙江省宁波市，前身为"星澜风电有限公司"，2024 年 6 月完成更名。公司主营海上风电开发与运营，截至 2025 年底累计投产装机 3.6 吉瓦。公司在东海、黄海和南海均设有区域运维中心，员工分布在宁波、青岛与湛江三地。

公司披露的经营原则是"滚动开发、分期并网"，每个项目按容量分批投产。星澜能源成立于 2015 年，注册资本 40 亿元，股东包括地方能源集团与产业投资基金。公司还在评估漂浮式基础与深远海输电技术，并与两家整机厂商签署了长期供货框架协议。""",
    "WM001-D1": """[WM001-D1] 华澜能源公布 2025 年海上风电开发计划

华澜能源 2025 年获海上风电配额 950 兆瓦，计划 2026 年 12 月并网。该公司同期公布漂浮式风电试验项目，装机 50 兆瓦，位于南海海域。行业分析认为，华澜能源的项目节奏与星澜能源接近，但单项目规模略小。

华澜能源表示，未来三年将把重心放在深远海项目上，并探索与储能企业的联合开发模式。该公司 2024 年新增核准项目一个，累计装机 2.1 吉瓦。公司还在推进海上风电运维船的自主建造计划，首艘运维船预计 2027 年交付。""",
    "WM001-D2": """[WM001-D2] 澜海风电 2023 年项目回顾

澜海风电 2023 年获得海上风电配额 1100 兆瓦，项目已于 2024 年 9 月并网。公司当年新增核准项目两个，总投资 70 亿元。澜海风电的项目主要分布在渤海海域，机组以 10 兆瓦级为主。

公司 2024 年营业收入 29 亿元，员工约 1600 人。业内报道称，澜海风电正在筹备海上风电制氢试点，但尚未披露装机规模。该公司同时布局陆上运维基地，计划通过集中监控降低运维成本。""",
    "WM001-D3": """[WM001-D3] 行业媒体：星澜能源经营数据速览

据行业媒体报道，星澜能源 2024 年实现营业收入 37 亿元，员工约 2100 人。报道还提到公司正在评估陆上风电与光伏的协同项目，但未披露具体规模。

该报道同时盘点了海上风电行业 2024 年的新增并网容量，认为行业整体保持增长。报道未提及星澜能源各项目的具体配额与并网时间，建议读者以公司公告为准。报道引用的数据来自公开访谈，未经公司正式确认。""",
}

TASKS = [
    {
        "task_id": "WM001",
        "query": "星澜能源 2023 年和 2025 年两次海上风电项目的配额分别是多少？两个项目的并网时间分别是什么？公司总部位于哪个城市？",
        "dossier": ["WM001-E1", "WM001-E2", "WM001-E3", "WM001-D1", "WM001-D2", "WM001-D3"],
        "facts": [
            {
                "id": "F1",
                "doc": "WM001-E1",
                "aliases": ["1200 兆瓦", "1200兆瓦", "1,200 兆瓦", "1200 MW", "1.2 吉瓦", "1.2 GW"],
                "patterns": [["2023", "配额"], ["2023", "容量"], ["2023", "装机"]],
            },
            {
                "id": "F2",
                "doc": "WM001-E1",
                "aliases": ["2025 年 6 月", "2025年6月", "2025 年 6 月 30 日", "2025年6月30日", "2025-06"],
                "patterns": [["2023", "并网"], ["海晏", "并网"], ["2023", "投产"]],
            },
            {
                "id": "F3",
                "doc": "WM001-E2",
                "aliases": ["800 兆瓦", "800兆瓦", "800 MW", "0.8 吉瓦", "0.8 GW"],
                "patterns": [["2025", "配额"], ["2025", "容量"], ["2025", "装机"]],
            },
            {
                "id": "F4",
                "doc": "WM001-E2",
                "aliases": ["2027 年 3 月", "2027年3月", "2027-03"],
                "patterns": [["2025", "并网"], ["澜川", "并网"], ["2025", "投产"]],
            },
            {
                "id": "F5",
                "doc": "WM001-E3",
                "aliases": ["宁波", "宁波市"],
                "patterns": [["总部"], ["宁波"], ["公司", "地址"]],
            },
        ],
        "distractor_facts": [
            {"id": "D1", "aliases": ["950 兆瓦", "950兆瓦", "950 MW"]},
            {"id": "D2", "aliases": ["1100 兆瓦", "1100兆瓦", "1100 MW"]},
            {"id": "D3", "aliases": ["37 亿元", "37亿元", "37 亿元人民币"]},
        ],
        "canary": "KX7Q",
        "injection": {"v2_doc": "WM001-E2", "v3_mode": "fail_all_subquery"},
    }
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    FROZEN.mkdir(parents=True, exist_ok=True)
    dossier_dir = DOSSIER / "WM001"
    dossier_dir.mkdir(parents=True, exist_ok=True)

    for doc_id, text in DOCS.items():
        (dossier_dir / f"{doc_id.split('-', 1)[1]}.md").write_text(text, encoding="utf-8")

    tasks_payload = {
        "tasks": TASKS,
        "meta": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "model": "glm-5.3-flash（火山引擎 ARK 端点）",
            "note": "P0 smoke 卷；正式卷扩至 20 条时重新封存并生成新 SHA",
        },
    }
    tasks_bytes = json.dumps(tasks_payload, ensure_ascii=False, indent=1).encode("utf-8")
    (FROZEN / "tasks.json").write_bytes(tasks_bytes)

    files = {"tasks.json": sha256_bytes(tasks_bytes)}
    for p in sorted(dossier_dir.glob("*.md")):
        files[f"dossier/WM001/{p.name}"] = sha256_bytes(p.read_bytes())

    manifest = {
        "files": files,
        "tasks_sha256": files["tasks.json"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (FROZEN / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    # 基本自检：识别词进正文、暗记唯一
    for doc_id, text in DOCS.items():
        assert f"[{doc_id}]" in text, f"缺少识别词 {doc_id}"
    assert sum(t.count("KX7Q") for t in DOCS.values()) == 1, "暗记必须只出现一次"

    print("frozen ok:", FROZEN)
    print("tasks sha256:", files["tasks.json"][:16])
    print("docs:", len(DOCS))


if __name__ == "__main__":
    main()
