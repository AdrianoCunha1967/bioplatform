"""
test_execute_onda2_live.py
==========================
Testes unitários do script de execução da Onda 2 dos Golden Sets.
"""

import unittest
from unittest.mock import MagicMock, patch

from pipelines.lakehouse.execute_onda2_live import main


class ExecuteOnda2LiveTests(unittest.TestCase):

    @patch("pipelines.lakehouse.execute_onda2_live.WaveOrchestrator")
    @patch("pipelines.lakehouse.execute_onda2_live.EventDispatcher")
    def test_execute_onda2_dry_run_success(self, mock_dispatcher_cls, mock_orch_cls):
        mock_orch = MagicMock()
        mock_orch_cls.return_value = mock_orch
        mock_orch.execute_golden_set.return_value = {
            "batch_processed_count": 25,
            "unique_objects_count": 20,
            "deduplicated_count": 5,
            "savings_bytes": 10240,
            "errors_count": 0,
        }

        mock_dispatcher = MagicMock()
        mock_dispatcher_cls.return_value = mock_dispatcher
        mock_dispatcher.dispatch.return_value = {"webhook_sent": False, "notice": "local"}

        test_args = ["execute_onda2_live.py", "--dry-run", "--limit-per-set", "25"]
        with patch("sys.argv", test_args):
            exit_code = main()

        self.assertEqual(exit_code, 0)
        self.assertEqual(mock_orch.execute_golden_set.call_count, 3)
        mock_dispatcher.dispatch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
