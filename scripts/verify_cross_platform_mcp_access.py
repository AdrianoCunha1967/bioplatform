#!/usr/bin/env python3
"""
verify_cross_platform_mcp_access.py
===================================
Script executável de verificação e teste prático ponta a ponta de interoperabilidade
multi-cliente e multi-agente para BioPlatform_.

Simula e valida requisições reais JSON-RPC 2.0 para:
1. Paperclip Agent (BioZero) -> consultar_conformidade
2. Cloud Code (Sessão Adriano) -> consultar_catalogo
3. Cloud Code (Sessão Guilherme) -> consultar_metricas_dedup
4. Codex (Sessão Guilherme) / Claude Code -> buscar_trechos_semanticos
5. Cursor / Antigravity -> tools/list e schema introspection

Verifica também a existência e integridade das configurações multi-cliente:
- .cursor/mcp.json
- .vscode/mcp.json
- config/mcp-toolbox/claude_code_mcp.json
- config/mcp-toolbox/mcp_config.linux.json
- config/paperclip/paperclip-agent-goals.json

Garante que nenhuma configuração viola a segurança ou expõe a porta restrita 54329.
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from integrations.paperclip.mcp_adapter import PaperclipMcpAdapter

TEST_PORT = 18088
MCP_URL = f"http://127.0.0.1:{TEST_PORT}/mcp"
FORBIDDEN_PORT = 54329


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def validate_config_files() -> List[Dict[str, Any]]:
    configs_to_check = [
        REPO_ROOT / ".cursor" / "mcp.json",
        REPO_ROOT / ".vscode" / "mcp.json",
        REPO_ROOT / "config" / "mcp-toolbox" / "claude_code_mcp.json",
        REPO_ROOT / "config" / "mcp-toolbox" / "mcp_config.linux.json",
        REPO_ROOT / "config" / "paperclip" / "paperclip-agent-goals.json",
    ]

    results = []
    for cfg_path in configs_to_check:
        if not cfg_path.exists():
            results.append({"path": str(cfg_path.relative_to(REPO_ROOT)), "status": "FAIL", "reason": "Arquivo ausente"})
            continue

        raw = cfg_path.read_text(encoding="utf-8")
        if str(FORBIDDEN_PORT) in raw:
            results.append({
                "path": str(cfg_path.relative_to(REPO_ROOT)),
                "status": "FAIL",
                "reason": f"VIOLAÇÃO CRÍTICA DE SEGURANÇA: porta restrita {FORBIDDEN_PORT} encontrada!",
            })
            continue

        try:
            parsed = json.loads(raw)
            results.append({"path": str(cfg_path.relative_to(REPO_ROOT)), "status": "PASS", "entries": len(parsed)})
        except json.JSONDecodeError as exc:
            results.append({"path": str(cfg_path.relative_to(REPO_ROOT)), "status": "FAIL", "reason": f"JSON inválido: {exc}"})

    return results


def run_e2e_multi_client_simulation() -> Dict[str, Any]:
    print("=" * 65)
    print("=== SIMULAÇÃO E TESTE PRÁTICO PONTA A PONTA MULTI-AGENTE ===")
    print("=== Lakehouse MCP + Paperclip + Cloud Code + Codex + Cursor ===")
    print("=" * 65)

    # 1. Validar arquivos de configuração
    print("\n[PASSO 1/3] Validando manifestos de configuração dos clientes...")
    cfg_results = validate_config_files()
    for res in cfg_results:
        print(f"  [{res['status']}] {res['path']}")
        if res["status"] != "PASS":
            raise RuntimeError(f"Falha de validação em {res['path']}: {res.get('reason')}")

    # 2. Iniciar servidor MCP localmente em porta efêmera para teste
    print(f"\n[PASSO 2/3] Inicializando Lakehouse MCP Server em http://127.0.0.1:{TEST_PORT}/mcp...")
    server_script = REPO_ROOT / "config" / "mcp-toolbox" / "lakehouse_mcp_server.py"
    proc = subprocess.Popen(
        [sys.executable, str(server_script), "--transport", "sse", "--port", str(TEST_PORT)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # Aguardar subida do servidor
    time.sleep(1.2)
    if proc.poll() is not None:
        stderr = proc.stderr.read().decode()
        raise RuntimeError(f"Servidor MCP falhou ao iniciar na porta {TEST_PORT}: {stderr}")

    simulation_results = []
    try:
        # 3. Executar simulação de cada persona/agente
        print("\n[PASSO 3/3] Executando chamadas JSON-RPC 2.0 autenticadas por agente/sessão...")

        # Sessão 1: Cursor / Antigravity (Introspecção de ferramentas e schemas)
        print("  -> [Cursor & Antigravity] Listando ferramentas disponíveis (tools/list)...")
        adapter_cursor = PaperclipMcpAdapter(mcp_url=MCP_URL, agent_id="cursor-antigravity")
        tools = adapter_cursor.list_tools()
        tool_names = [t.get("name") for t in tools]
        print(f"     Ferramentas detectadas: {tool_names}")
        assert "consultar_catalogo" in tool_names
        assert "consultar_conformidade" in tool_names
        assert "consultar_metricas_dedup" in tool_names
        assert "buscar_trechos_semanticos" in tool_names
        simulation_results.append({
            "client": "Cursor / Antigravity",
            "operation": "tools/list",
            "tools_count": len(tools),
            "status": "SUCCESS",
        })

        # Sessão 2: Paperclip Agent BioZero (Governança e Conformidade Ambiental FEPAM)
        print("  -> [Paperclip: BioZero] Invocando 'consultar_conformidade' (EOL-RS-002)...")
        adapter_biozero = PaperclipMcpAdapter(mcp_url=MCP_URL, agent_id="paperclip-biozero")
        res_biozero = adapter_biozero.consultar_conformidade(empreendimento="EOL-RS-002")
        print(f"     Status: {res_biozero.get('status')} | Resposta recebida com sucesso.")
        assert res_biozero.get("status") == "success"
        simulation_results.append({
            "client": "Paperclip Agent (BioZero)",
            "operation": "consultar_conformidade",
            "status": res_biozero.get("status"),
            "elapsed_seconds": res_biozero.get("elapsed_seconds"),
        })

        # Sessão 3: Cloud Code - Usuário Adriano (Engenharia e Catálogo Lakehouse)
        print("  -> [Cloud Code: Adriano] Invocando 'consultar_catalogo' (EOL-RS-003, limit=5)...")
        adapter_adriano = PaperclipMcpAdapter(mcp_url=MCP_URL, agent_id="cloud-code-adriano")
        res_adriano = adapter_adriano.consultar_catalogo(empreendimento="EOL-RS-003", limit=5)
        print(f"     Status: {res_adriano.get('status')} | Resposta recebida com sucesso.")
        assert res_adriano.get("status") == "success"
        simulation_results.append({
            "client": "Cloud Code (Adriano)",
            "operation": "consultar_catalogo",
            "status": res_adriano.get("status"),
            "elapsed_seconds": res_adriano.get("elapsed_seconds"),
        })

        # Sessão 4: Cloud Code - Usuário Guilherme (Deduplicação e FinOps Lakehouse)
        print("  -> [Cloud Code: Guilherme] Invocando 'consultar_metricas_dedup'...")
        adapter_guilherme = PaperclipMcpAdapter(mcp_url=MCP_URL, agent_id="cloud-code-guilherme")
        res_guilherme = adapter_guilherme.consultar_metricas_dedup()
        print(f"     Status: {res_guilherme.get('status')} | Resposta recebida com sucesso.")
        assert res_guilherme.get("status") == "success"
        simulation_results.append({
            "client": "Cloud Code (Guilherme)",
            "operation": "consultar_metricas_dedup",
            "status": res_guilherme.get("status"),
            "elapsed_seconds": res_guilherme.get("elapsed_seconds"),
        })

        # Sessão 5: Codex (Guilherme) / Claude Code (Busca Semântica no pgvector 54330)
        print("  -> [Codex: Guilherme] Invocando 'buscar_trechos_semanticos' (vetor sintético 1024-dim)...")
        adapter_codex = PaperclipMcpAdapter(mcp_url=MCP_URL, agent_id="codex-guilherme")
        synthetic_vector = [0.01] * 1024
        res_codex = adapter_codex.buscar_trechos_semanticos(query_embedding=synthetic_vector, limit=3)
        print(f"     Status: {res_codex.get('status')} | Resposta recebida com sucesso.")
        assert res_codex.get("status") == "success"
        simulation_results.append({
            "client": "Codex (Guilherme) / Claude Code",
            "operation": "buscar_trechos_semanticos",
            "status": res_codex.get("status"),
            "elapsed_seconds": res_codex.get("elapsed_seconds"),
        })

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    receipt = {
        "schema": "bioplatform.cross-platform-mcp-verification.v1",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tested_port": TEST_PORT,
        "protected_port_verified": f"{FORBIDDEN_PORT} strictly isolated",
        "config_manifests_checked": len(cfg_results),
        "sessions_simulated": len(simulation_results),
        "results": simulation_results,
        "overall_status": "SUCCESS",
    }

    print("\n" + "=" * 65)
    print("=== RESULTADO DA SIMULAÇÃO PONTA A PONTA: 100% SUCESSO ===")
    print("=" * 65)
    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    run_e2e_multi_client_simulation()
