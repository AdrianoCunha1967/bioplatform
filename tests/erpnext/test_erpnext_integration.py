"""
test_erpnext_integration.py
============================
Testes unitários automatizados para a integração ERPNext (M16).
Valida a segregação de funções, criação de propostas financeiras imutáveis,
bloqueio de pagamentos automáticos por agentes e obrigatoriedade do aceite
humano no Linear Gate (M10) para reconciliação contábil.
"""

import json
from pathlib import Path
import unittest

from integrations.erpnext.client import ERPNextClient


class TestERPNextIntegration(unittest.TestCase):
    """Testes de conformidade e integridade da integração ERPNext."""

    def setUp(self):
        self.sent_requests = []

        def mock_poster(url, data, headers, timeout):
            self.sent_requests.append({
                "url": url,
                "data": data,
                "headers": headers,
                "timeout": timeout,
            })
            return {"success": True, "status_code": 200, "body": {"message": "ok"}, "error": None}

        self.client = ERPNextClient(
            base_url="http://127.0.0.1:8000",
            signing_secret="test-secret-key-123",
            http_poster=mock_poster,
        )

    def test_create_financial_proposal_success(self):
        items = [
            {"item_code": "CONSULTORIA-FEPAM", "qty": 10, "rate": 250.0},
            {"item_code": "CURADORIA-LAKEHOUSE", "qty": 5, "rate": 180.0},
        ]
        result = self.client.create_financial_proposal(
            actor_id="biozero",
            customer="Statkraft Energias Renováveis",
            empreendimento="EOL-RS-002",
            items=items,
            notes="Proposta de monitoramento de condicionantes",
        )

        self.assertEqual(result["status"], "PROPOSED")
        self.assertEqual(result["total_amount"], 3400.0)
        self.assertTrue(result["proposal_id"].startswith("prop_"))
        self.assertTrue(len(result["signature"]) == 64)

        self.assertEqual(len(self.sent_requests), 1)
        req = self.sent_requests[0]
        self.assertEqual(req["url"], "http://127.0.0.1:8000/api/resource/Financial Proposal")
        self.assertTrue(req["data"]["payment_blocked"])
        self.assertEqual(req["data"]["docstatus"], 0)
        self.assertEqual(req["headers"]["X-BioPlatform-Stage"], "PROPOSAL")

    def test_reconcile_blocked_without_linear_approval(self):
        result = self.client.reconcile_approved_invoice(
            proposal_id="prop_1234567890",
            linear_approval_id="",  # Vazio propositalmente
            authorizer_actor="guilherme",
            total_amount=3400.0,
            customer="Statkraft",
            empreendimento="EOL-RS-002",
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Ação negada", result["error"])
        self.assertEqual(len(self.sent_requests), 0)

    def test_reconcile_blocked_with_invalid_approval_prefix(self):
        result = self.client.reconcile_approved_invoice(
            proposal_id="prop_1234567890",
            linear_approval_id="INVALID-APPROVAL-123",
            authorizer_actor="guilherme",
            total_amount=3400.0,
            customer="Statkraft",
            empreendimento="EOL-RS-002",
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(len(self.sent_requests), 0)

    def test_reconcile_success_with_valid_linear_approval(self):
        result = self.client.reconcile_approved_invoice(
            proposal_id="prop_1234567890",
            linear_approval_id="LIN-APP-9842",
            authorizer_actor="guilherme",
            total_amount=3400.0,
            customer="Statkraft",
            empreendimento="EOL-RS-002",
        )

        self.assertEqual(result["status"], "RECONCILED")
        self.assertTrue(result["reconciliation_id"].startswith("rec_"))
        self.assertEqual(len(self.sent_requests), 1)

        req = self.sent_requests[0]
        self.assertEqual(req["url"], "http://127.0.0.1:8000/api/resource/Sales Invoice")
        self.assertEqual(req["data"]["linear_approval_id"], "LIN-APP-9842")
        self.assertEqual(req["headers"]["X-BioPlatform-Approval-Ref"], "LIN-APP-9842")


if __name__ == "__main__":
    unittest.main()
