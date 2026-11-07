"""
test_notifier.py
================
Testes unitários para o despachante de eventos e notificações da BioPlatform_.
"""

import unittest
from unittest.mock import MagicMock

from integrations.communications.notifier import EventDispatcher, PlatformEvent


class EventNotifierTests(unittest.TestCase):
    def test_create_platform_event(self):
        evt = PlatformEvent.create(
            event_type="LAKEHOUSE_INGESTION_COMPLETED",
            severity="SUCCESS",
            empreendimento="EOL-RS-002",
            payload={"files_count": 100, "deduplicated_count": 35},
        )
        self.assertTrue(evt.event_id.startswith("evt_"))
        self.assertEqual(evt.event_type, "LAKEHOUSE_INGESTION_COMPLETED")
        self.assertEqual(evt.severity, "SUCCESS")
        self.assertEqual(evt.empreendimento, "EOL-RS-002")
        self.assertEqual(evt.payload["files_count"], 100)

    def test_format_slack_payload(self):
        evt = PlatformEvent.create(
            event_type="CONDICIONANTE_ALERT",
            severity="WARNING",
            empreendimento="EOL-RS-003",
            payload={"condicionante": "COND-ESP-02", "dias_restantes": 5},
        )
        dispatcher = EventDispatcher()
        slack_dict = dispatcher.format_slack_payload(evt)

        self.assertIn("[WARNING] BioPlatform_ Evento", slack_dict["text"])
        attachments = slack_dict["attachments"]
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["color"], "#F59E0B")

    def test_format_linear_comment(self):
        evt = PlatformEvent.create(
            event_type="PIPELINE_FAILED",
            severity="CRITICAL",
            empreendimento="PCH-RS-001",
            payload={"error": "Storage quota limit exceeded"},
        )
        dispatcher = EventDispatcher()
        comment = dispatcher.format_linear_comment(evt)

        self.assertIn("### 🤖 BioPlatform_ Evento: `PIPELINE_FAILED`", comment)
        self.assertIn("CRITICAL", comment)
        self.assertIn("Storage quota limit exceeded", comment)

    def test_dispatch_without_webhook_falls_back_gracefully(self):
        evt = PlatformEvent.create("INFO_EVENT", severity="INFO")
        dispatcher = EventDispatcher(webhook_url=None)
        receipt = dispatcher.dispatch(evt)

        self.assertFalse(receipt["webhook_sent"])
        self.assertIn("notice", receipt)
        self.assertEqual(len(dispatcher.event_history), 1)

    def test_dispatch_with_mock_http_poster(self):
        mock_poster = MagicMock(return_value=True)
        dispatcher = EventDispatcher(
            webhook_url="https://hooks.slack.com/services/TEST/MOCK",
            http_poster=mock_poster,
        )

        evt = PlatformEvent.create("BATCH_DONE", severity="SUCCESS")
        receipt = dispatcher.dispatch(evt)

        self.assertTrue(receipt["webhook_sent"])
        mock_poster.assert_called_once()


if __name__ == "__main__":
    unittest.main()
