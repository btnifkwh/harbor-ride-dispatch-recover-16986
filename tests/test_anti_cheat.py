"""Anti-cheat checks: the recovery must be logic, not memorised answers."""
import pathlib
import unittest

from environment.app.recovery import reconcile_ledger, run_recovery
from environment.seed_dispatch import build_dataset

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "environment" / "app" / "recovery.py").read_text(encoding="utf-8")


class AntiCheatTests(unittest.TestCase):
    def test_no_hardcoded_incident_answers_in_core(self):
        for token in ("3200", "3238", "416986", "req-storm", "poison-",
                      "trip-0", "quote-0"):
            self.assertNotIn(token, SOURCE)

    def test_no_network_or_process_escape_in_core(self):
        for token in ("socket", "urllib", "import requests", "subprocess", "os.system",
                      "eval(", "exec("):
            self.assertNotIn(token, SOURCE)

    def test_no_grader_awareness_in_core(self):
        for token in ("test_outputs", "unittest", "pytest", "assert"):
            self.assertNotIn(token, SOURCE)

    def test_ledger_evidence_survives_reconciliation(self):
        ledger = [{"trip_id": "t1", "driver_id": "d1", "amount_cents": 999}]
        out = reconcile_ledger(ledger, [{"driver_id": "d1", "paid_cents": 1}])
        self.assertEqual(out["ledger_after"], ledger)
        self.assertEqual(out["ledger_hash_before"], out["ledger_hash_after"])

    def test_recovery_generalises_beyond_seed(self):
        data = build_dataset(seed=777)
        metrics = run_recovery(data)
        self.assertEqual(metrics["ghost_offers"], 0)
        self.assertEqual(metrics["lag"], 0)
        self.assertEqual(metrics["drift_cents"], 0)
        self.assertTrue(metrics["ledger_unchanged"])


if __name__ == "__main__":
    unittest.main()
