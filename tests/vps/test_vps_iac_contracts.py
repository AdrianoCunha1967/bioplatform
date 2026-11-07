"""Testes de conformidade e contratos de Infraestrutura como Código (IaC) da VPS."""

import os
import unittest
from pathlib import Path


class VpsIacContractsTests(unittest.TestCase):
    def setUp(self):
        self.repo_root = Path(__file__).resolve().parent.parent.parent

    def test_docker_compose_does_not_use_forbidden_aiops_port(self):
        compose_path = self.repo_root / "deploy" / "vps" / "docker-compose.yml"
        self.assertTrue(compose_path.exists(), "docker-compose.yml deve existir")
        content = compose_path.read_text(encoding="utf-8")

        # A porta 54329 pertence ao rootless dockerd de aiops e nunca deve ser mapeada
        self.assertNotIn('"54329:', content)
        self.assertNotIn("'54329:", content)
        self.assertNotIn("54329:5432", content)

        # O container bioplatform deve estar estritamente na 54330 com bind em 127.0.0.1
        self.assertIn("127.0.0.1:54330:5432", content)

    def test_mcp_toolbox_config_points_to_correct_vps_port_and_db(self):
        tools_path = self.repo_root / "config" / "mcp-toolbox" / "eolica-rs.tools.yaml"
        self.assertTrue(tools_path.exists(), "eolica-rs.tools.yaml deve existir")
        content = tools_path.read_text(encoding="utf-8")

        # Verifica correção da porta: deve ser 54330 e não 54329
        self.assertIn("port: 54330", content)
        self.assertNotIn("port: 54329", content)

        # Verifica database: deve ser bioplatform_semantic
        self.assertIn("database: bioplatform_semantic", content)

        # Sem SQL genérico perigoso
        self.assertNotIn("run_query", content)
        self.assertNotIn("execute_sql", content)

    def test_pg_hba_conf_rejects_external_access(self):
        hba_path = self.repo_root / "deploy" / "vps" / "config" / "postgres" / "pg_hba.conf"
        self.assertTrue(hba_path.exists(), "pg_hba.conf deve existir")
        content = hba_path.read_text(encoding="utf-8")

        # Deve conter rejeição para todas as outras origens
        self.assertIn("host    all             all             all                     reject", content)
        # Deve permitir local 127.0.0.1/32
        self.assertIn("host    all             all             127.0.0.1/32", content)

    def test_n8n_docker_compose_and_rbac_contracts(self):
        compose_n8n = self.repo_root / "deploy" / "vps" / "docker-compose.n8n.yml"
        self.assertTrue(compose_n8n.exists(), "docker-compose.n8n.yml deve existir")
        content = compose_n8n.read_text(encoding="utf-8")

        # Não mapeia a porta proibida 54329
        self.assertNotIn('"54329:', content)
        self.assertNotIn("'54329:", content)
        self.assertNotIn("54329:5678", content)
        self.assertNotIn("54329:5432", content)
        # Bind estrito em loopback 127.0.0.1:5678
        self.assertIn("127.0.0.1:5678:5678", content)
        # Aponta para MCP na 8088
        self.assertIn("8088", content)

        # RBAC SQL
        sql_path = self.repo_root / "deploy" / "vps" / "sql" / "004_create_n8n_roles.sql"
        self.assertTrue(sql_path.exists(), "004_create_n8n_roles.sql deve existir")
        sql_content = sql_path.read_text(encoding="utf-8")
        self.assertIn("ro_n8n_integrator", sql_content)
        self.assertIn("NOSUPERUSER", sql_content)
        self.assertIn("REVOKE INSERT, UPDATE, DELETE", sql_content)


if __name__ == "__main__":
    unittest.main()
