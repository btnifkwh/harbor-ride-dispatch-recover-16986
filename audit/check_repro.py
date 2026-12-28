"""Reproducibility check: two clean seed builds must hash identically."""
import hashlib
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from environment.seed_dispatch import dataset_hash


def main():
    first = dataset_hash()
    second = dataset_hash()
    incident = ROOT / "environment" / "logs" / "incident_dump.jsonl"
    incident_hash = hashlib.sha256(incident.read_bytes()).hexdigest()
    lines = ["seed=416986",
             "dataset_sha256_run1=" + first,
             "dataset_sha256_run2=" + second,
             "dataset_identical=" + str(first == second).lower(),
             "incident_dump_sha256=" + incident_hash]
    (ROOT / "audit" / "repro_hashes.txt").write_text("\n".join(lines) + "\n",
                                                     encoding="utf-8")
    print("\n".join(lines))
    return 0 if first == second else 1


if __name__ == "__main__":
    sys.exit(main())
