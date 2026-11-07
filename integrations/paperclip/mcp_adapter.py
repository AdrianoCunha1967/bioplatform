"""
mcp_adapter.py
==============
Adaptador cliente para que o Paperclip e agentes autônomos (BioZero, Codex, Claude)
invoquem ferramentas tipadas do Lakehouse MCP Server (127.0.0.1:8088) via JSON-RPC 2.0.
"""

import json
import os
import sys
import time
import urllib.request
import urllib.error
import uuid
from typing import Any, Callable, Dict, List, Optional

DEFAULT_MCP_URL = "http://127.0.0.1:8088/mcp"
CONNECT_TIMEOUT_SECONDS = 8.0
DEADLINE_TIMEOUT_SECONDS = 25.0

ALLOWED_TOOLS = {
    "consultar_catalogo",
    "consultar_conformidade",
    "consultar_metricas_dedup",
    "buscar_trechos_semanticos",
}


class PaperclipMcpAdapter:
    """
    Cliente oficial para o Paperclip interagir com o Lakehouse MCP Server.
    Garante chamadas parametrizadas sem execução de SQL arbitrário e com controle de timeout.
    """

    def __init__(
        self,
        mcp_url: Optional[str] = None,
        agent_id: str = "paperclip-agent",
        timeout_seconds: float = CONNECT_TIMEOUT_SECONDS,
        http_poster: Optional[Callable[[str, Dict[str, Any], float], Dict[str, Any]]] = None,
    ):
        self.mcp_url = mcp_url or os.getenv("BIOPLATFORM_MCP_SSE_URL", DEFAULT_MCP_URL)
        self.agent_id = agent_id
        self.timeout_seconds = timeout_seconds
        self.http_poster = http_poster or self._default_http_post

    def _default_http_post(
        self,
        url: str,
        data: Dict[str, Any],
        timeout: float,
    ) -> Dict[str, Any]:
        """Post HTTP padrão com tratamento de erros JSON-RPC e sem vazamento de segredos."""
        req_data = json.dumps(data).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=req_data,
            headers={"Content-Type": "application/json", "User-Agent": f"Paperclip-MCP-Client/{self.agent_id}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                resp_bytes = response.read()
                return {
                    "success": True,
                    "status_code": response.status,
                    "body": json.loads(resp_bytes.decode("utf-8")),
                    "error": None,
                }
        except urllib.error.HTTPError as http_err:
            return {
                "success": False,
                "status_code": http_err.code,
                "body": None,
                "error": f"HTTP {http_err.code}",
            }
        except Exception as exc:
            return {
                "success": False,
                "status_code": None,
                "body": None,
                "error": type(exc).__name__,
            }

    def call_tool(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Executa uma ferramenta específica no Lakehouse MCP Server via JSON-RPC 2.0.
        Retorna dicionário limpo com resultado ou erro formatado.
        """
        if tool_name not in ALLOWED_TOOLS:
            return {
                "status": "error",
                "message": f"Ferramenta não autorizada para agentes do Paperclip: '{tool_name}'",
                "allowed_tools": list(ALLOWED_TOOLS),
            }

        req_id = f"{self.agent_id}-{uuid.uuid4().hex[:8]}"
        rpc_payload = {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments or {},
            },
            "id": req_id,
        }

        start_time = time.monotonic()
        response = self.http_poster(self.mcp_url, rpc_payload, self.timeout_seconds)
        elapsed = round(time.monotonic() - start_time, 3)

        if not response.get("success"):
            return {
                "status": "error",
                "tool": tool_name,
                "error": response.get("error"),
                "status_code": response.get("status_code"),
                "elapsed_seconds": elapsed,
            }

        rpc_body = response.get("body", {})
        if "error" in rpc_body:
            return {
                "status": "error",
                "tool": tool_name,
                "rpc_error": rpc_body["error"],
                "elapsed_seconds": elapsed,
            }

        # Descompactar resposta formatada do MCP
        result_wrapper = rpc_body.get("result", {})
        content_list = result_wrapper.get("content", [])
        if content_list and isinstance(content_list, list):
            text_payload = content_list[0].get("text", "{}")
            try:
                unpacked = json.loads(text_payload)
                return {
                    "status": "success",
                    "tool": tool_name,
                    "data": unpacked,
                    "elapsed_seconds": elapsed,
                }
            except json.JSONDecodeError:
                return {
                    "status": "success",
                    "tool": tool_name,
                    "raw_text": text_payload,
                    "elapsed_seconds": elapsed,
                }

        return {
            "status": "success",
            "tool": tool_name,
            "data": result_wrapper,
            "elapsed_seconds": elapsed,
        }

    def consultar_catalogo(
        self,
        sha256: Optional[str] = None,
        empreendimento: Optional[str] = None,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """Consulta registros no catálogo do Lakehouse para o Paperclip."""
        args: Dict[str, Any] = {"limit": min(50, max(1, limit))}
        if sha256:
            args["sha256"] = sha256
        if empreendimento:
            args["empreendimento"] = empreendimento
        return self.call_tool("consultar_catalogo", args)

    def consultar_conformidade(
        self,
        empreendimento: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Consulta auditoria de conformidade de condicionantes ambientais FEPAM."""
        args: Dict[str, Any] = {}
        if empreendimento:
            args["empreendimento"] = empreendimento
        return self.call_tool("consultar_conformidade", args)

    def consultar_metricas_dedup(self) -> Dict[str, Any]:
        """Consulta métricas agregadas de deduplicação e integridade SHA-256."""
        return self.call_tool("consultar_metricas_dedup", {})

    def buscar_trechos_semanticos(
        self,
        query_embedding: List[float],
        limit: int = 5,
    ) -> Dict[str, Any]:
        """Realiza busca vetorial por cosseno no banco semântico PostgreSQL 54330."""
        args = {
            "query_embedding": query_embedding,
            "limit": min(20, max(1, limit)),
        }
        return self.call_tool("buscar_trechos_semanticos", args)

    def list_tools(self) -> List[Dict[str, Any]]:
        """Solicita lista de ferramentas disponíveis ao servidor MCP."""
        req_id = f"{self.agent_id}-list-{uuid.uuid4().hex[:6]}"
        rpc_payload = {"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": req_id}
        resp = self.http_poster(self.mcp_url, rpc_payload, self.timeout_seconds)
        if resp.get("success") and resp.get("body"):
            return resp["body"].get("result", {}).get("tools", [])
        return []


def get_paperclip_adapter(
    agent_id: str = "paperclip-agent",
    mcp_url: Optional[str] = None,
) -> PaperclipMcpAdapter:
    """Fábrica de conveniência para instanciar o adaptador MCP do Paperclip."""
    return PaperclipMcpAdapter(agent_id=agent_id, mcp_url=mcp_url)
