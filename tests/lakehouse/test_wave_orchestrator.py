"""
test_wave_orchestrator.py
=========================
Testes unitários para o orquestrador de ondas do Data Lakehouse.
"""

import unittest
from unittest.mock import MagicMock, patch

from pipelines.lakehouse.wave_orchestrator import WaveOrchestrator


class WaveOrchestratorTests(unittest.TestCase):
    @patch("pipelines.lakehouse.wave_orchestrator.LakehouseIngestor")
    def test_execute_golden_set_orchestration(self, mock_ingestor_cls):
        mock_ingestor = MagicMock()
        mock_ingestor.run_batch.return_value = {
            "summary": {
                "batch_processed_count": 10,
                "unique_objects_count": 8,
                "deduplicated_count": 2,
                "savings_bytes": 1024,
                "errors_count": 0,
            },
            "records": [],
        }
        mock_ingestor_cls.return_value = mock_ingestor

        mock_dispatcher = MagicMock()
        orchestrator = WaveOrchestrator(dry_run=True, dispatcher=mock_dispatcher)

        summary = orchestrator.execute_golden_set("GS-01", limit=10)

        self.assertEqual(summary["batch_processed_count"], 10)
        self.assertEqual(summary["errors_count"], 0)
        mock_dispatcher.dispatch.assert_called_once()
        self.assertEqual(orchestrator.session_summary["total_files_processed"], 10)

    @patch("pipelines.lakehouse.wave_orchestrator.LakehouseIngestor")
    def test_run_wave1_pilot(self, mock_ingestor_cls):
        mock_ingestor = MagicMock()
        mock_ingestor.run_batch.return_value = {
            "summary": {
                "batch_processed_count": 100,
                "unique_objects_count": 85,
                "deduplicated_count": 15,
                "savings_bytes": 50000,
                "errors_count": 0,
            },
            "records": [],
        }
        mock_ingestor_cls.return_value = mock_ingestor

        orchestrator = WaveOrchestrator(dry_run=True)
        success = orchestrator.run_wave1_pilot()

        self.assertTrue(success)
        self.assertEqual(len(orchestrator.session_summary["waves_executed"]), 1)


if __name__ == "__main__":
    unittest.main()
