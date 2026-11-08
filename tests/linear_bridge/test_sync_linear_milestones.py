"""
test_sync_linear_milestones.py
==============================
Testes unitários do sincronizador de marcos com o Linear (scripts/sync_linear_milestones.py).
"""

import unittest

from scripts.sync_linear_milestones import MILESTONES_CATALOG, evaluate_repository_milestones


class SyncLinearMilestonesTests(unittest.TestCase):

    def test_milestones_evaluation_summary(self):
        report = evaluate_repository_milestones()
        summary = report["summary"]

        self.assertEqual(summary["total_milestones"], 17)
        self.assertGreaterEqual(summary["completed"], 16)
        self.assertGreaterEqual(summary["overall_progress_percent"], 90.0)
        self.assertIn("M01", report["milestones"])
        self.assertIn("M10", report["milestones"])
        self.assertIn("M17", report["milestones"])

    def test_milestones_status_integrity(self):
        for code, m in MILESTONES_CATALOG.items():
            self.assertIn(m["status"], ["COMPLETED", "IN_PROGRESS", "PLANNED"])
            self.assertGreaterEqual(m["progress"], 0.0)
            self.assertLessEqual(m["progress"], 1.0)


if __name__ == "__main__":
    unittest.main()
