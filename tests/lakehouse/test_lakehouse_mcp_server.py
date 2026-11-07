"""
test_lakehouse_mcp_server.py
============================
Testes unitários para o servidor MCP universal do Data Lakehouse.
"""

import json
import unittest
from unittest.mock import MagicMock, patch

from config.mcp_toolbox.lakehouse_mcp_server import handle_request, TOOLS_DEFINITIONS


class LakehouseMCPServerTests(unittest.TestCase):
    def test_initialize_protocol(self):
        req = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
        resp = handle_request(req)
        self.assertEqual(resp["id"], 1)
        self.assertEqual(resp["jsonrpc"], "2.0")
        self.assertIn("serverInfo", resp["result"])
        self.assertEqual(resp["result"]["serverInfo"]["name"], "biolaw-lakehouse-mcp")

    def test_tools_list_enumeration(self):
        req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        resp = handle_request(req)
        tools = resp["result"]["tools"]
        tool_names = [t["name"] for t in tools]
        self.assertIn("consultar_catalogo_lakehouse", tool_names)
        self.assertIn("auditar_conformidade_condicionantes", tool_names)
        self.assertIn("obter_metricas_deduplicacao", tool_names)
        self.assertIn("buscar_acervo_hibrido", tool_names)

    @patch("config.mcp_toolbox.lakehouse_mcp_server.get_bigquery_client")
    def test_tool_call_consultar_catalogo_mocked(self, mock_bq):
        mock_client = MagicMock()
        mock_job = MagicMock()
        mock_job.result.return_value = [
            {
                "sha256": "a" * 64,
                "target_gcs_uri": "gs://biolaw-acervo-lake-prd/by-sha256/" + "a" * 64 + ".pdf",
                "file_name": "licenca.pdf",
                "relative_path": "LP/licenca.pdf",
                "size_bytes": 1024,
                "source_tag": "test",
                "empreendimento": "EOL-RS-002",
                "condicionante": "COND-ESP-01",
                "ingested_at": "2026-11-06T12:00:00Z",
                "is_deduplicated": False,
                "upload_status": "UPLOADED",
            }
        ]
        mock_client.query.return_value = mock_job
        mock_bq.return_value = mock_client

        req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "consultar_catalogo_lakehouse",
                "arguments": {"empreendimento": "EOL-RS-002"},
            },
        }
        resp = handle_request(req)
        self.assertEqual(resp["id"], 3)
        self.assertIn("content", resp["result"])
        content_json = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(content_json["status"], "SUCCESS")
        self.assertEqual(content_json["total"], 1)

    def test_unknown_method_returns_error(self):
        req = {"jsonrpc": "2.0", "id": 99, "method": "non_existent_method"}
        resp = handle_request(req)
        self.assertEqual(resp["error"]["code"], -32601)

    def test_http_handler_health_check(self):
        import io
        from config.mcp_toolbox.lakehouse_mcp_server import MCPHTTPHandler

        handler = MCPHTTPHandler.__new__(MCPHTTPHandler)
        handler.path = "/health"
        handler.wfile = io.BytesIO()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()

        handler.do_GET()
        handler.send_response.assert_called_with(200)
        output = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertEqual(output["status"], "OK")
        self.assertEqual(output["server"], "biolaw-lakehouse-mcp")


if __name__ == "__main__":
    unittest.main()
