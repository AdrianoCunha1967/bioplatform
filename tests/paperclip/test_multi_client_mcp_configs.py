"""
test_multi_client_mcp_configs.py
================================
Testes unitários automatizados para validação dos manifestos de configuração
MCP multi-cliente (Cursor, Cloud Code / VS Code, Claude Code, Codex, Paperclip).
Garante aderência aos padrões de segurança, schemas válidos e isolamento estrito
da porta restrita 54329 (aiops rootless dockerd).
"""

import json
from pathlib import Path
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FORBIDDEN_PORT = "54329"


class TestMultiClientMcpConfigs(unittest.TestCase):
    """Garante que todos os manifestos de clientes MCP existem e cumprem os requisitos."""

    def test_cursor_mcp_config_exists_and_valid(self):
        cursor_cfg = REPO_ROOT / ".cursor" / "mcp.json"
        self.assertTrue(cursor_cfg.exists(), "Manifesto .cursor/mcp.json deve existir.")
        content = cursor_cfg.read_text(encoding="utf-8")
        self.assertNotIn(FORBIDDEN_PORT, content, f"Porta restrita {FORBIDDEN_PORT} detectada em .cursor/mcp.json!")
        data = json.loads(content)
        self.assertIn("mcpServers", data)
        self.assertIn("biolaw-lakehouse-mcp", data["mcpServers"])
        self.assertEqual(data["mcpServers"]["biolaw-lakehouse-mcp"]["url"], "http://127.0.0.1:8088/mcp")

    def test_vscode_cloud_code_mcp_config_exists_and_valid(self):
        vscode_cfg = REPO_ROOT / ".vscode" / "mcp.json"
        self.assertTrue(vscode_cfg.exists(), "Manifesto .vscode/mcp.json deve existir para Cloud Code.")
        content = vscode_cfg.read_text(encoding="utf-8")
        self.assertNotIn(FORBIDDEN_PORT, content, f"Porta restrita {FORBIDDEN_PORT} detectada em .vscode/mcp.json!")
        data = json.loads(content)
        self.assertIn("mcpServers", data)
        self.assertIn("biolaw-lakehouse-mcp", data["mcpServers"])
        self.assertEqual(data["mcpServers"]["biolaw-lakehouse-mcp"]["url"], "http://127.0.0.1:8088/mcp")

    def test_claude_code_codex_mcp_config_exists_and_valid(self):
        claude_cfg = REPO_ROOT / "config" / "mcp-toolbox" / "claude_code_mcp.json"
        self.assertTrue(claude_cfg.exists(), "Manifesto claude_code_mcp.json deve existir.")
        content = claude_cfg.read_text(encoding="utf-8")
        self.assertNotIn(FORBIDDEN_PORT, content, f"Porta restrita {FORBIDDEN_PORT} detectada em claude_code_mcp.json!")
        data = json.loads(content)
        self.assertIn("mcpServers", data)
        self.assertIn("biolaw-lakehouse-mcp", data["mcpServers"])

    def test_paperclip_agent_goals_config_exists_and_valid(self):
        paperclip_cfg = REPO_ROOT / "config" / "paperclip" / "paperclip-agent-goals.json"
        self.assertTrue(paperclip_cfg.exists(), "Manifesto paperclip-agent-goals.json deve existir.")
        content = paperclip_cfg.read_text(encoding="utf-8")
        self.assertNotIn(FORBIDDEN_PORT, content, f"Porta restrita {FORBIDDEN_PORT} detectada!")
        data = json.loads(content)
        self.assertIn("agents_and_goals", data)
        agent_ids = [ag["agent_id"] for ag in data["agents_and_goals"]]
        self.assertIn("biozero", agent_ids)
        self.assertIn("bio_setup", agent_ids)
        self.assertIn("codex", agent_ids)
        self.assertIn("gavillon", agent_ids)


if __name__ == "__main__":
    unittest.main()
