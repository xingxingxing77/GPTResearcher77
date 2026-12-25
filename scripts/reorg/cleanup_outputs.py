# -*- coding: utf-8 -*-
"""Phase 2 for outputs/: build delete list by fingerprint, back up, delete clutter.

Dry-run by default; pass --apply to execute.
"""
import os
import json
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "outputs")

KEEP_COMPLETE_GROUPS = {
    "task_1798207895_4f8080a570",
    "task_1798212658_4f8080a570",
    "task_1798212808_27018cd8ea",
}
KEEP_SINGLE_GROUPS = {
    "task_1798218642_60ee349d8c",
    "task_1798218642_69a6a24d95",
}
KEEP_RUN = "run_1797871593_AI 是否处于炒作周期？"


def build():
    with open(os.path.join(OUT, "归档", "指纹清单_重构前.json"), encoding="utf-8") as f:
        manifest = json.load(f)["files"]
    evid = {v["sha256"] for k, v in manifest.items()
            if k.startswith("plan") or k.startswith("unified_") or k.startswith("coexist")}
    top = [f for f in os.listdir(OUT) if os.path.isfile(os.path.join(OUT, f))]
    task = [f for f in top if f.startswith("task_")]
    deletes_files = []
    kept_task = []
    for f in task:
        base = f[: f.rfind(".")]
        keep = base in KEEP_COMPLETE_GROUPS or base in KEEP_SINGLE_GROUPS
        if keep:
            kept_task.append(f)
        else:
            deletes_files.append(f)
    # sha duplicates summary
    dup_task = [f for f in task if manifest.get(f, {}).get("sha256") in evid]
    # run dirs
    run_dirs = sorted(d for d in os.listdir(OUT)
                      if d.startswith("run_") and os.path.isdir(os.path.join(OUT, d)))
    delete_runs = [d for d in run_dirs if d != KEEP_RUN]
    # clutter files
    delete_logs = [f for f in top if f in ("plan105_gate1.log", "plan105_tsc.log")]
    archive_moves = [f for f in top if f.startswith("reorg_") or
                     f in ("build_career_report.py", "career_report_preview.pdf")]
    return {
        "deletes_files": deletes_files,
        "kept_task": kept_task,
        "dup_task_with_evidence": dup_task,
        "delete_runs": delete_runs,
        "kept_run": KEEP_RUN,
        "delete_logs": delete_logs,
        "archive_moves": archive_moves,
    }


def main():
    plan = build()
    print("delete task files:", len(plan["deletes_files"]), "(dup with evidence among all task:",
          len(plan["dup_task_with_evidence"]), ")")
    print("kept task files:", len(plan["kept_task"]))
    print("delete run dirs:", len(plan["delete_runs"]), "kept run:", plan["kept_run"])
    print("delete logs:", len(plan["delete_logs"]))
    print("archive moves:", len(plan["archive_moves"]))
    outjson = os.path.join(OUT, "归档", "删除与留档清单.json")
    with open(outjson, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)

    if "--apply" not in sys.argv:
        print("dry-run; pass --apply")
        sys.exit(0)

    # 1) backup all untracked deletion targets
    listfile = os.path.join(ROOT, ".tmp", "delete_backup_list.txt")
    with open(listfile, "w", encoding="utf-8", newline="\n") as f:
        for name in plan["deletes_files"] + plan["delete_logs"]:
            f.write(name + "\n")
        for d in plan["delete_runs"]:
            f.write(d + "\n")
    back = os.path.join(OUT, "归档", "未入库删除前备份_2026-12-26.tar.gz")
    if not os.path.exists(back):
        r = subprocess.run([ "tar", "-czf", back, "-C", OUT, "-T", listfile ], capture_output=True)
        if r.returncode != 0:
            print("TAR FAIL", r.returncode, getattr(r, "stdout", ""), getattr(r, "stder", ""))
            sys.exit(1)
    print("backup:", back, os.stat(back).st_size)

    # 2) delete
    n = 0
    for name in plan["deletes_files"] + plan["delete_logs"]:
        os.unlink(os.path.join(OUT, name))
        n += 1
    for d in plan["delete_runs"]:
        full = os.path.join(OUT, d)
        for dp, dn, fn in os.walk(full, topdown=False):
            for x in fn:
                os.unlink(os.path.join(dp, x))
            for x in dn:
                os.rmdir(os.path.join(dp, x))
        os.rmdir(full)
        n += 1
    print("deleted:", n)

    # 3) move archive-worthy one-off tools
    arch = os.path.join(OUT, "归档", "历史整理工具_2026-12-07")
    os.makedirs(arch, exist_ok=True)
    for name in plan["archive_moves"]:
        os.renames(os.path.join(OUT, name), os.path.join(arch, name))
        print("moved to archive:", name)


main()
