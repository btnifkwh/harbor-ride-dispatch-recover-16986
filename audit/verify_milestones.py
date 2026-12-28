"""Replay M1 to M4 checkpoints and validate the milestone DAG."""
import hashlib
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from environment.seed_dispatch import build_dataset


def load_snapshot(path):
    spec = importlib.util.spec_from_file_location("snapshot_" + path.parent.name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in dag["nodes"]}
    # Kahn topological check proves the dependency graph is acyclic.
    indegree = {nid: 0 for nid in nodes}
    for edge in dag["edges"]:
        indegree[edge["to"]] += 1
    queue = [nid for nid, deg in indegree.items() if deg == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for edge in dag["edges"]:
            if edge["from"] == node:
                indegree[edge["to"]] -= 1
                if indegree[edge["to"]] == 0:
                    queue.append(edge["to"])
    acyclic = seen == len(nodes)
    dataset = build_dataset()
    checkpoints = []
    for nid in ("m1", "m2", "m3", "m4"):
        folder = ROOT / "checkpoints" / nid
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        snapshot = folder / "recovery.py"
        digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        module = load_snapshot(snapshot)
        metrics = module.run_recovery(dataset)
        summary = {k: metrics[k] for k in ("ghost_offers", "lag", "dlq_count",
                                           "fare_mismatches", "drift_cents",
                                           "ledger_unchanged")}
        checkpoints.append({"id": nid, "sha256": digest,
                            "sha_matches_state": digest == state["recovery_sha256"],
                            "metrics": summary})
    m = {c["id"]: c["metrics"] for c in checkpoints}
    expectations = {
        "m1_all_faults_present": m["m1"]["ghost_offers"] > 0 and m["m1"]["lag"] > 0
            and m["m1"]["fare_mismatches"] > 0 and not m["m1"]["ledger_unchanged"],
        "m2_ghost_fixed_only": m["m2"]["ghost_offers"] == 0 and m["m2"]["lag"] > 0,
        "m3_telemetry_fixed": m["m3"]["ghost_offers"] == 0 and m["m3"]["lag"] == 0
            and m["m3"]["dlq_count"] == 38 and m["m3"]["fare_mismatches"] > 0,
        "m4_all_slos": m["m4"]["ghost_offers"] == 0 and m["m4"]["lag"] == 0
            and m["m4"]["fare_mismatches"] == 0 and m["m4"]["drift_cents"] == 0
            and m["m4"]["ledger_unchanged"],
    }
    trace = [json.loads(ln) for ln in
             (ROOT / "milestones" / "trace.jsonl").read_text(encoding="utf-8").splitlines()
             if ln.strip()]
    trace_ok = all(all(k in row for k in ("ts", "milestone", "step",
                                          "duration_ms", "tokens_estimate"))
                   for row in trace) and len(trace) >= 8
    report = {"dag_acyclic": acyclic, "nodes": sorted(nodes),
              "checkpoints": checkpoints, "expectations": expectations,
              "trace_rows": len(trace), "trace_fields_ok": trace_ok}
    (ROOT / "audit" / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    ok = (acyclic and trace_ok and all(expectations.values())
          and all(c["sha_matches_state"] for c in checkpoints))
    print(json.dumps({"dag_acyclic": acyclic, "expectations": expectations,
                      "trace_rows": len(trace), "ok": ok}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
