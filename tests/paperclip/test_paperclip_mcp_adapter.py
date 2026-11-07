"""
test_paperclip_mcp_adapter.py
=============================
Testes unitários do adaptador Paperclip para o Lakehouse MCP Server (porta 8088).
Valida isolamento contra SQL arbitrário, formato JSON-RPC 2.0 e tratamento de erros.
"""

import json
import os
import unittest
from unittest.mock import MagicMock

from integrations.paperclip.mcp_adapter import (
    ALLOWED_TOOLS,
    PaperclipMcpAdapter,
    get_paperclip_adapter,
)


class PaperclipMcpAdapterTests(unittest.TestCase):

    def setUp(self):
        self.mock_poster = MagicMock()
        self.adapter = PaperclipMcpAdapter(
            mcp_url="http://127.0.0.1:8088/mcp",
            agent_id="test-agent-biozero",
            timeout_seconds=2.0,
            http_poster=self.mock_poster,
        )

    def test_call_tool_unauthorized_tool_rejected_immediately(self):
        # Tentativa de executar comando arbitrário deve ser barrada antes de qualquer chamada de rede
        res = self.adapter.call_tool("execute_arbitrary_sql", {"sql": "DROP TABLE users;"})
        self.assertEqual(res["status"], "error")
        self.assertIn("Ferramenta não autorizada", res["message"])
        self.mock_poster.assert_not_called()

    def test_consultar_conformidade_success(self):
        fake_mcp_response = {
            "jsonrpc": "2.0",
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps({
                            "status": "success",
                            "empreendimento": "EOL-RS-002",
                            "total": 42,
                            "conformes": 40,
                            "pendentes": 2,
                        }),
                    }
                ]
            },
            "id": "req-123",
        }

        self.mock_poster.return_value = {
            "success": True,
            "status_code": 200,
            "body": fake_mcp_response,
            "error": None,
        }

        res = self.adapter.consultar_conformidade(empreendimento="EOL-RS-002")

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["tool"], "consultar_conformidade")
        self.assertEqual(res["data"]["empreendimento"], "EOL-RS-002")
        self.assertEqual(res["data"]["total"], 42)

        # Verificar se o payload RPC enviado seguiu rigorosamente o padrão
        call_args = self.mock_poster.call_args[0]
        rpc_sent = call_args[1]
        self.assertEqual(rpc_sent["jsonrpc"], "2.0")
        self.assertEqual(rpc_sent["method"], "tools/call")
        self.assertEqual(rpc_sent["params"]["name"], "consultar_conformidade")
        self.assertEqual(rpc_sent["params"]["arguments"]["empreendimento"], "EOL-RS-002")

    def test_consultar_catalogo_parameters_and_limit_clamping(self):
        self.mock_poster.return_value = {
            "success": True,
            "status_code": 200,
            "body": {
                "jsonrpc": "2.0",
                "result": {"content": [{"type": "text", "text": '{"total_found": 5}'}]},
                "id": "req-456",
            },
            "error": None,
        }

        # Teste com limit excessivo (deve ser limitado a 50)
        res = self.adapter.consultar_catalogo(empreendimento="EOL-RS-003", limit=999)
        self.assertEqual(res["status"], "success")

        call_args = self.mock_poster.call_args[0]
        rpc_sent = call_args[1]
        self.assertEqual(rpc_sent["params"]["arguments"]["limit"], 50)
        self.assertEqual(rpc_sent["params"]["arguments"]["empreendimento"], "EOL-RS-003")

    def test_buscar_trechos_semanticos_vector_call(self):
        fake_vector = [0.123] * 1024
        self.mock_poster.return_value = {
            "success": True,
            "status_code": 200,
            "body": {
                "jsonrpc": "2.0",
                "result": {"content": [{"type": "text", "text": '{"matches": [{"id": 1, "score": 0.94}]}'}]},
                "id": "req-789",
            },
            "error": None,
        }

        res = self.adapter.buscar_trechos_semanticos(query_embedding=fake_vector, limit=3)
        self.assertEqual(res["status"], "success")
        self.assertIn("matches", res["data"])

        call_args = self.mock_poster.call_args[0]
        rpc_sent = call_args[1]
        self.assertEqual(rpc_sent["params"]["name"], "buscar_trechos_semanticos")
        self.assertEqual(len(rpc_sent["params"]["arguments"]["query_embedding"]), 1024)
        self.assertEqual(rpc_sent["params"]["arguments"]["limit"], 3)

    def test_network_failure_handling(self):
        self.mock_poster.return_value = {
            "success": False,
            "status_code": 504,
            "body": None,
            "error": "GatewayTimeout",
        }

        res = self.adapter.consultar_metricas_dedup()
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["error"], "GatewayTimeout")
        self.assertEqual(res["status_code"], 504)

    def test_tools_manifest_consistency(self):
        manifest_path = os.path.join(
            os.path.dirname(__file__),
            "../../config/paperclip/paperclip-tools-manifest.json",
        )
        self.assertTrue(os.path.exists(manifest_path), f"Arquivo não encontrado: {manifest_path}")

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        manifest_tool_names = {t["name"] for t in manifest.get("tools", [])}
        for tool in ALLOWED_TOOLS:
            self.assertIn(tool, manifest_tool_names, f"Ferramenta {tool} deve estar documentada no manifesto")


if __name__ == "__main__":
    unittest.main()
