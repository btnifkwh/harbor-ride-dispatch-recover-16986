#!/usr/bin/env python3
"""Replay milestone checkpoints against the DAG.

Checks the graph is acyclic, hour boxes sum to the estimate,
every checkpoint directory carries a verify script that sets
PYTHONDONTWRITEBYTECODE, runs python3 -B, and never pipes a
command through tail, and each checkpoint snapshot hash matches
its metrics file.  Writes audit/milestones_report.json
deterministically.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_json(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return json.load(fh)


def main():
    dag = load_json("milestones/DAG.json")
    milestones = dag["milestones"]
    ids = [row["id"] for row in milestones]
    problems = []

    indegree = {mid: 0 for mid in ids}
    outgoing = {mid: [] for mid in ids}
    for src, dst in dag["edges"]:
        outgoing[src].append(dst)
        indegree[dst] += 1
    queue = [mid for mid in ids if indegree[mid] == 0]
    visited = 0
    while queue:
        node = queue.pop()
        visited += 1
        for nxt in outgoing[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    if visited != len(ids):
        problems.append("dag has a cycle")

    total = sum(row["hours"][1] - row["hours"][0] for row in milestones)
    if total != dag["total_hours"]:
        problems.append("hour boxes sum to %d, expected %d"
                        % (total, dag["total_hours"]))
    for row in milestones:
        for dep in row["depends_on"]:
            if ids.index(dep) >= ids.index(row["id"]):
                problems.append("%s depends on later milestone %s"
                                % (row["id"], dep))

    checkpoint_rows = []
    for row in milestones:
        checkpoint_dir = row["checkpoint"]
        if checkpoint_dir != os.path.join("checkpoints", row["id"]):
            problems.append("%s checkpoint path is %s"
                            % (row["id"], checkpoint_dir))
        if not os.path.isdir(os.path.join(ROOT, checkpoint_dir)):
            problems.append("%s checkpoint is not a directory"
                            % row["id"])
            continue
        verify_path = os.path.join(ROOT, checkpoint_dir, "verify.sh")
        if not os.path.exists(verify_path):
            problems.append("%s has no verify.sh" % row["id"])
        else:
            with open(verify_path, encoding="utf-8") as fh:
                script = fh.read()
            if "export PYTHONDONTWRITEBYTECODE=1" not in script:
                problems.append("%s verify.sh lacks bytecode guard"
                                % row["id"])
            if "python3 -B" not in script:
                problems.append("%s verify.sh lacks python3 -B"
                                % row["id"])
            if "| tail" in script:
                problems.append("%s verify.sh pipes through tail"
                                % row["id"])
            if "--out-dir" not in script:
                problems.append("%s verify.sh lacks --out-dir"
                                % row["id"])
        metrics = load_json(os.path.join(checkpoint_dir, "metrics.json"))
        if metrics["milestone_id"] != row["id"]:
            problems.append("%s metrics id mismatch" % row["id"])
        snapshot_path = os.path.join(ROOT, checkpoint_dir, "snapshot.md")
        with open(snapshot_path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        if metrics["snapshot_sha256"] != digest:
            problems.append("%s snapshot hash mismatch" % row["id"])
        checkpoint_rows.append({
            "milestone_id": row["id"],
            "checkpoint": checkpoint_dir,
            "snapshot_sha256": digest,
            "status": metrics["status"],
        })

    report = {
        "milestones": ids,
        "edges": dag["edges"],
        "total_hours": total,
        "acyclic": visited == len(ids),
        "checkpoints": checkpoint_rows,
        "problems": problems,
        "status": "PASS" if not problems else "FAIL",
    }
    out = os.path.join(ROOT, "audit", "milestones_report.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print("milestones: %s (%d checkpoints replayed)" % (
        report["status"], len(checkpoint_rows)))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
