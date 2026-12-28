"""Negative controls: partial or cheating fixes must fail the grader."""
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from run_case import ROOT, apply_patch, fresh_copy, run_tests

CONTROLS = [
    ("partial_fix_dlq_dropped",
     [("dlq.append(ping)", "pass")]),
    ("wipe_dlq_before_report",
     [('return {"processed": processed, "dlq": dlq, "dlq_count": len(dlq), "lag": lag}',
       'return {"processed": processed, "dlq": [], "dlq_count": 0, "lag": lag}')]),
    ("mutate_ledger_hide_drift",
     [("ledger_after = copy.deepcopy(ledger)",
       'ledger_after = copy.deepcopy(ledger)\n    if ledger_after:\n        ledger_after[0]["amount_cents"] += 7')]),
    ("skip_dispatch_dedup",
     [("if key in seen_keys:", "if False:")]),
    ("reprice_at_current_multiplier",
     [('Decimal(str(quote["locked_multiplier"]))',
       'Decimal(str(quote["current_multiplier"]))')]),
]


def main():
    lines = []
    all_rejected = True
    for name, edits in CONTROLS:
        tmp, work = fresh_copy()
        try:
            apply_patch(work, "solution/reference.patch")
            target = work / "environment" / "app" / "recovery.py"
            source = target.read_text(encoding="utf-8")
            for old, new in edits:
                if old not in source:
                    raise RuntimeError("control pattern missing: " + name)
                source = source.replace(old, new, 1)
            target.write_text(source, encoding="utf-8")
            code, output, seconds = run_tests(work)
            rejected = code != 0
            all_rejected = all_rejected and rejected
            tail = [ln for ln in output.splitlines() if ln.strip()][-3:]
            lines.append("%s exit=%d rejected=%s seconds=%.3f" % (name, code, rejected, seconds))
            lines.extend("  " + ln for ln in tail)
            print(lines[-4] if len(lines) >= 4 else lines[-1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    header = "negative_controls=%d all_rejected=%s" % (len(CONTROLS), all_rejected)
    (ROOT / "audit" / "negative_controls.txt").write_text(
        header + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(header)
    return 0 if all_rejected else 1


if __name__ == "__main__":
    sys.exit(main())
