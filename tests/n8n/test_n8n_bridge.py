"""
test_n8n_bridge.py
==================
Testes unitários da ponte de integração n8n, HMAC, despacho de eventos e isolamento de segredos.
"""

import json
import os
import unittest
from unittest.mock import MagicMock, patch

from integrations.communications.notifier import EventDispatcher, PlatformEvent
from integrations.n8n.bridge import N8nBridgeClient, get_n8n_bridge


class N8nBridgeTests(unittest.TestCase):

    def setUp(self):
        self.secret = "test-secret-key-12345"
        # Domínio reservado (RFC 2606): nunca resolve, nunca atinge o n8n de produção.
        self.webhook_url = "https://n8n.invalid/webhook/test-events"

        # Bloqueio de rede: qualquer tentativa de HTTP real faz o teste falhar.
        urlopen_patcher = patch(
            "integrations.n8n.bridge.urllib.request.urlopen",
            side_effect=AssertionError("Teste tentou fazer requisição HTTP real ao n8n"),
        )
        urlopen_patcher.start()
        self.addCleanup(urlopen_patcher.stop)

        # Poster falso padrão: registra as chamadas e simula entrega bem-sucedida.
        self.posted_calls = []

        def fake_poster(url, data, headers, timeout):
            self.posted_calls.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
            return {"success": True, "status_code": 200, "response_body": '{"status": "ok"}', "error": None}

        self.client = N8nBridgeClient(
            webhook_url=self.webhook_url,
            secret_key=self.secret,
            timeout_seconds=2.0,
            max_retries=3,
            http_poster=fake_poster,
        )

    def test_compute_and_verify_signature(self):
        payload = b'{"event_id": "evt_test", "severity": "INFO"}'
        sig = self.client.compute_signature(payload)
        self.assertTrue(sig.startswith("sha256="))
        self.assertTrue(self.client.verify_signature(payload, sig))

        # Assinatura adulterada deve falhar
        tampered_sig = sig[:-4] + "ffff"
        self.assertFalse(self.client.verify_signature(payload, tampered_sig))

        # Payload adulterado deve falhar
        self.assertFalse(self.client.verify_signature(b'{"tampered": true}', sig))

    def test_empty_secret_produces_no_signature(self):
        client_no_secret = N8nBridgeClient(webhook_url=self.webhook_url, secret_key="")
        sig = client_no_secret.compute_signature(b"data")
        self.assertEqual(sig, "")
        self.assertFalse(client_no_secret.verify_signature(b"data", "sha256=123"))

    def test_dispatch_event_success_on_first_attempt(self):
        recorded_calls = []

        def mock_poster(url, data, headers, timeout):
            recorded_calls.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
            return {"success": True, "status_code": 200, "response_body": '{"status": "ok"}', "error": None}

        self.client.http_poster = mock_poster

        event = PlatformEvent.create(
            event_type="LAKEHOUSE_INGESTION_COMPLETED",
            severity="INFO",
            empreendimento="EOL-RS-002",
            payload={"processed": 42},
        )

        receipt = self.client.dispatch_event(event)

        self.assertEqual(len(recorded_calls), 1)
        self.assertTrue(receipt["delivered"])
        self.assertEqual(receipt["attempts"], 1)
        self.assertEqual(receipt["status_code"], 200)
        self.assertEqual(receipt["event_id"], event.event_id)
        self.assertTrue(receipt["has_signature"])

        # Verificar cabeçalhos enviados
        sent_headers = recorded_calls[0]["headers"]
        self.assertEqual(sent_headers["X-BioPlatform-Event-ID"], event.event_id)
        self.assertIn("X-BioPlatform-Signature", sent_headers)
        self.assertTrue(sent_headers["X-BioPlatform-Signature"].startswith("sha256="))

    def test_dispatch_event_retry_recovers(self):
        attempts_count = 0

        def failing_then_succeeding_poster(url, data, headers, timeout):
            nonlocal attempts_count
            attempts_count += 1
            if attempts_count == 1:
                return {"success": False, "status_code": 503, "response_body": None, "error": "HTTP 503"}
            return {"success": True, "status_code": 200, "response_body": '{"ack": true}', "error": None}

        self.client.http_poster = failing_then_succeeding_poster

        event = PlatformEvent.create("PIPELINE_RETRY_TEST", "WARNING", "EOL-RS-003")
        receipt = self.client.dispatch_event(event)

        self.assertTrue(receipt["delivered"])
        self.assertEqual(receipt["attempts"], 2)
        self.assertEqual(receipt["status_code"], 200)
        self.assertIsNone(receipt["error"])

    def test_dispatch_event_fails_after_max_retries(self):
        def always_failing_poster(url, data, headers, timeout):
            return {"success": False, "status_code": 500, "response_body": None, "error": "HTTP 500"}

        self.client.http_poster = always_failing_poster

        event = PlatformEvent.create("FAILURE_TEST", "CRITICAL", "CANONICAL")
        receipt = self.client.dispatch_event(event)

        self.assertFalse(receipt["delivered"])
        self.assertEqual(receipt["attempts"], 3)
        self.assertEqual(receipt["status_code"], 500)
        self.assertEqual(receipt["error"], "HTTP 500")

    def test_event_dispatcher_integrates_n8n_bridge(self):
        mock_bridge = MagicMock()
        mock_bridge.dispatch_event.return_value = {
            "delivered": True,
            "status_code": 200,
            "event_id": "evt_mock",
        }

        dispatcher = EventDispatcher(
            webhook_url="https://hooks.slack.com/services/test",
            n8n_bridge=mock_bridge,
            http_poster=lambda url, data: True,
        )

        event = PlatformEvent.create("MULTI_CHANNEL_TEST", "INFO", "EOL-RS-002")
        receipt = dispatcher.dispatch(event)

        self.assertTrue(receipt["webhook_sent"])
        self.assertIn("n8n_receipt", receipt)
        self.assertTrue(receipt["n8n_receipt"]["delivered"])
        mock_bridge.dispatch_event.assert_called_once_with(event)

    def test_secrets_hygiene_no_leaks_in_receipts(self):
        event = PlatformEvent.create("SECURITY_HYGIENE_TEST", "INFO", "EOL-RS-002")
        receipt = self.client.dispatch_event(event)
        receipt_str = json.dumps(receipt)

        # O despacho passou pelo poster falso, sem rede real
        self.assertEqual(len(self.posted_calls), 1)
        self.assertEqual(self.posted_calls[0]["url"], self.webhook_url)
        self.assertTrue(receipt["delivered"])
        self.assertTrue(receipt["has_signature"])

        # O segredo em texto puro NUNCA deve estar no recibo nem nos cabeçalhos enviados
        self.assertNotIn(self.secret, receipt_str)
        self.assertNotIn(self.secret, json.dumps(self.posted_calls[0]["headers"]))

    def test_n8n_workflow_template_schema(self):
        template_path = os.path.join(
            os.path.dirname(__file__),
            "../../integrations/n8n/workflows/bioplatform-lakehouse-event-handler.json",
        )
        self.assertTrue(os.path.exists(template_path), f"Arquivo não encontrado: {template_path}")

        with open(template_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertIn("name", data)
        self.assertIn("nodes", data)
        self.assertIn("connections", data)
        self.assertGreaterEqual(len(data["nodes"]), 4)

        # Confirmar nós críticos
        node_names = [n["name"] for n in data["nodes"]]
        self.assertIn("BioPlatform Event Webhook", node_names)
        self.assertIn("Verify Payload & Headers", node_names)
        self.assertIn("Route by Severity", node_names)


if __name__ == "__main__":
    unittest.main()
