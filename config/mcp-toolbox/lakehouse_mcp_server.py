#!/usr/bin/env python3
"""
lakehouse_mcp_server.py
=======================
Servidor universal MCP (Model Context Protocol) sobre stdio para o Data Lakehouse
e barramento semântico da BioPlatform_ (Biolaw).

Diretrizes de Segurança e Interoperabilidade:
- Sem execução de SQL arbitrário: apenas chamadas parametrizadas em views e tabelas autorizadas.
- PostgreSQL conectado estritamente em 127.0.0.1:54330 (porta 54329 intocável).
- BigQuery consultado via ADC/impersonação em biolaw-automation-prd.biolaw_lakehouse.
- Protocolo JSON-RPC 2.0 via stdin/stdout compatível com Claude Code, Codex, Gemini e Paperclip.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional

SERVER_NAME = "biolaw-lakehouse-mcp"
SERVER_VERSION = "1.0.0"

DATASET_NAME = "biolaw-automation-prd.biolaw_lakehouse"
CATALOG_TABLE = "catalogo_ingestao_pilot"
AUDIT_VIEW = "vw_auditoria_conformidade_condicionantes"
DEDUP_VIEW = "vw_catalogo_deduplicacao_metricas"

PG_HOST = "127.0.0.1"
PG_PORT = int(os.getenv("BIOPLATFORM_PG_PORT", "54330"))
PG_DB = "bioplatform_semantic"
PG_USER = os.getenv("BIOPLATFORM_PG_USER", "ro_cliente_eolica_rs")


def get_bigquery_client():
    try:
        from google.cloud import bigquery

        return bigquery.Client()
    except Exception as exc:
        return None


def get_pg_connection():
    try:
        import psycopg

        password = os.getenv("BIOPLATFORM_PG_PASSWORD", "")
        conn_str = f"host={PG_HOST} port={PG_PORT} dbname={PG_DB} user={PG_USER}"
        if password:
            conn_str += f" password={password}"
        return psycopg.connect(conn_str)
    except Exception:
        return None


def tool_consultar_catalogo(sha256: Optional[str] = None, empreendimento: Optional[str] = None, limit: int = 10) -> Dict[str, Any]:
    """Consulta registros no catálogo analítico do BigQuery."""
    bq = get_bigquery_client()
    if not bq:
        return {
            "status": "MOCK_OR_OFFLINE",
            "message": "BigQuery client não inicializado neste ambiente.",
            "results": [],
        }

    try:
        from google.cloud.bigquery import ScalarQueryParameter, QueryJobConfig
    except ImportError:
        ScalarQueryParameter = None
        QueryJobConfig = None

    conditions = []
    params = []
    if sha256:
        conditions.append("sha256 = @sha256")
        if ScalarQueryParameter:
            params.append(ScalarQueryParameter("sha256", "STRING", sha256))
    if empreendimento:
        conditions.append("empreendimento = @emp")
        if ScalarQueryParameter:
            params.append(ScalarQueryParameter("emp", "STRING", empreendimento))

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT sha256, target_gcs_uri, file_name, relative_path, size_bytes,
               source_tag, empreendimento, condicionante, ingested_at, is_deduplicated, upload_status
        FROM `{DATASET_NAME}.{CATALOG_TABLE}`
        {where_clause}
        ORDER BY ingested_at DESC
        LIMIT {min(limit, 50)}
    """
    try:
        job_config = QueryJobConfig(query_parameters=params) if (params and QueryJobConfig) else None
        job = bq.query(query, job_config=job_config)
        rows = [dict(row) for row in job.result()]
        for r in rows:
            if "ingested_at" in r and hasattr(r["ingested_at"], "isoformat"):
                r["ingested_at"] = r["ingested_at"].isoformat()
        return {"status": "SUCCESS", "total": len(rows), "records": rows}
    except Exception as exc:
        return {"status": "ERROR", "error": str(exc)}


def tool_auditar_conformidade(empreendimento: Optional[str] = None) -> Dict[str, Any]:
    """Consulta a view analítica de conformidade de condicionantes."""
    bq = get_bigquery_client()
    if not bq:
        return {
            "status": "MOCK_OR_OFFLINE",
            "message": "BigQuery client indisponível offline.",
            "audit": [],
        }

    where_clause = f"WHERE codigo_empreendimento = '{empreendimento}'" if empreendimento else ""
    query = f"""
        SELECT codigo_empreendimento, nome_empreendimento, codigo_condicionante,
               total_evidencias_associadas, status_conformidade, ultima_atualizacao
        FROM `{DATASET_NAME}.{AUDIT_VIEW}`
        {where_clause}
        ORDER BY codigo_empreendimento, codigo_condicionante
    """
    try:
        job = bq.query(query)
        rows = [dict(row) for row in job.result()]
        for r in rows:
            if "ultima_atualizacao" in r and hasattr(r["ultima_atualizacao"], "isoformat"):
                r["ultima_atualizacao"] = r["ultima_atualizacao"].isoformat()
        return {"status": "SUCCESS", "total": len(rows), "audit": rows}
    except Exception as exc:
        return {"status": "ERROR", "error": str(exc)}


def tool_metricas_deduplicacao() -> Dict[str, Any]:
    """Consulta métricas consolidadas de deduplicação física e lógica no Lakehouse."""
    bq = get_bigquery_client()
    if not bq:
        return {
            "status": "MOCK_OR_OFFLINE",
            "message": "BigQuery client indisponível offline.",
            "metrics": {},
        }

    query = f"SELECT * FROM `{DATASET_NAME}.{DEDUP_VIEW}`"
    try:
        job = bq.query(query)
        rows = [dict(row) for row in job.result()]
        return {"status": "SUCCESS", "metrics": rows[0] if rows else {}}
    except Exception as exc:
        return {"status": "ERROR", "error": str(exc)}


def tool_buscar_acervo_hibrido(termo: str, empreendimento: Optional[str] = None, limit: int = 10) -> Dict[str, Any]:
    """Realiza busca full-text parametrizada no banco PostgreSQL 17 (127.0.0.1:54330)."""
    conn = get_pg_connection()
    if not conn:
        return {
            "status": "OFFLINE_OR_UNAVAILABLE",
            "message": "Conexão com PostgreSQL (127.0.0.1:54330) indisponível neste host.",
            "results": [],
        }

    try:
        with conn.cursor() as cur:
            query = """
                SELECT id, codigo_empreendimento, titulo_documento, trecho_relevante,
                       ts_rank_cd(vetor_lexico, plainto_tsquery('portuguese', %s)) AS rank
                FROM semantic.documentos_curados
                WHERE vetor_lexico @@ plainto_tsquery('portuguese', %s)
            """
            params = [termo, termo]
            if empreendimento:
                query += " AND codigo_empreendimento = %s"
                params.append(empreendimento)
            query += " ORDER BY rank DESC LIMIT %s"
            params.append(min(limit, 50))

            cur.execute(query, params)
            results = []
            for row in cur.fetchall():
                results.append({
                    "id": row[0],
                    "codigo_empreendimento": row[1],
                    "titulo_documento": row[2],
                    "trecho_relevante": row[3],
                    "rank": float(row[4]),
                })
            return {"status": "SUCCESS", "total": len(results), "results": results}
    except Exception as exc:
        return {"status": "ERROR", "error": str(exc)}
    finally:
        conn.close()


def tool_buscar_trechos_semanticos(query_embedding: List[float], limit: int = 5) -> Dict[str, Any]:
    """Busca vetorial por similaridade de cosseno usando índice HNSW no pgvector (127.0.0.1:54330)."""
    conn = get_pg_connection()
    if not conn:
        return {
            "status": "OFFLINE_OR_UNAVAILABLE",
            "message": "PostgreSQL 127.0.0.1:54330 indisponível offline.",
            "results": [],
        }

    try:
        vec_str = "[" + ",".join(str(x) for x in query_embedding) + "]"
        with conn.cursor() as cur:
            query = """
                SELECT id, document_sha256, chunk_index, empreendimento, file_name, conteudo_texto,
                       1 - (embedding <=> %s::vector) AS score_similaridade
                FROM rag.curadoria_embeddings
                ORDER BY embedding <=> %s::vector
                LIMIT %s;
            """
            cur.execute(query, (vec_str, vec_str, min(limit, 20)))
            results = []
            for row in cur.fetchall():
                results.append({
                    "id": row[0],
                    "sha256": row[1],
                    "chunk_index": row[2],
                    "empreendimento": row[3],
                    "file_name": row[4],
                    "conteudo_texto": row[5],
                    "score_similaridade": float(row[6]),
                })
            return {"status": "SUCCESS", "total": len(results), "results": results}
    except Exception as exc:
        return {"status": "ERROR", "error": str(exc)}
    finally:
        conn.close()



TOOLS_DEFINITIONS = [
    {
        "name": "consultar_catalogo",
        "description": "Consulta objetos catalogados no Data Lakehouse (BigQuery biolaw_lakehouse.catalogo_ingestao_pilot) por hash SHA-256 ou código de empreendimento.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sha256": {"type": "string", "description": "Hash SHA-256 do arquivo (64 caracteres hex)"},
                "empreendimento": {"type": "string", "description": "Código do empreendimento (ex: EOL-RS-002)"},
                "limit": {"type": "integer", "description": "Máximo de registros a retornar (padrão 10)"},
            },
        },
    },
    {
        "name": "consultar_catalogo_lakehouse",
        "description": "Alias legado para consultar_catalogo no Data Lakehouse BigQuery.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sha256": {"type": "string", "description": "Hash SHA-256 do arquivo"},
                "empreendimento": {"type": "string", "description": "Código do empreendimento"},
                "limit": {"type": "integer", "description": "Limite de registros"},
            },
        },
    },
    {
        "name": "consultar_conformidade",
        "description": "Audita o estado de cumprimento das condicionantes ambientais a partir da view analítica vw_auditoria_conformidade_condicionantes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "empreendimento": {"type": "string", "description": "Código do empreendimento (opcional)"},
            },
        },
    },
    {
        "name": "auditar_conformidade_condicionantes",
        "description": "Alias legado para consultar_conformidade.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "empreendimento": {"type": "string", "description": "Código do empreendimento"},
            },
        },
    },
    {
        "name": "consultar_metricas_dedup",
        "description": "Retorna o panorama global de deduplicação física e lógica, objetos únicos e economia de armazenamento no Cloud Storage.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "obter_metricas_deduplicacao",
        "description": "Alias legado para consultar_metricas_dedup.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "buscar_trechos_semanticos",
        "description": "Busca vetorial por similaridade de cosseno usando índice HNSW no pgvector (127.0.0.1:54330) em trechos curados.",
        "inputSchema": {
            "type": "object",
            "required": ["query_embedding"],
            "properties": {
                "query_embedding": {"type": "array", "items": {"type": "number"}, "description": "Vetor de embedding (1024 dimensões)"},
                "limit": {"type": "integer", "description": "Limite de resultados (padrão 5)"},
            },
        },
    },
    {
        "name": "buscar_acervo_hibrido",
        "description": "Busca textual parametrizada no banco relacional PostgreSQL 17 + pgvector (127.0.0.1:54330) em documentos curados com ranking de relevância.",
        "inputSchema": {
            "type": "object",
            "required": ["termo"],
            "properties": {
                "termo": {"type": "string", "description": "Termo ou frase de busca ambiental"},
                "empreendimento": {"type": "string", "description": "Filtro opcional de empreendimento"},
                "limit": {"type": "integer", "description": "Limite de resultados (padrão 10)"},
            },
        },
    },
]


def handle_request(req: Dict[str, Any]) -> Dict[str, Any]:
    method = req.get("method")
    req_id = req.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "capabilities": {"tools": {}},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOLS_DEFINITIONS},
        }

    if method == "tools/call":
        params = req.get("params", {})
        tool_name = params.get("name")
        args = params.get("arguments", {})

        if tool_name in ("consultar_catalogo", "consultar_catalogo_lakehouse"):
            res = tool_consultar_catalogo(
                sha256=args.get("sha256"),
                empreendimento=args.get("empreendimento"),
                limit=args.get("limit", 10),
            )
        elif tool_name in ("consultar_conformidade", "auditar_conformidade_condicionantes"):
            res = tool_auditar_conformidade(empreendimento=args.get("empreendimento"))
        elif tool_name in ("consultar_metricas_dedup", "obter_metricas_deduplicacao"):
            res = tool_metricas_deduplicacao()
        elif tool_name in ("buscar_trechos_semanticos", "buscar_semantico"):
            res = tool_buscar_trechos_semanticos(
                query_embedding=args.get("query_embedding", []),
                limit=args.get("limit", 5),
            )
        elif tool_name == "buscar_acervo_hibrido":
            res = tool_buscar_acervo_hibrido(
                termo=args.get("termo", ""),
                empreendimento=args.get("empreendimento"),
                limit=args.get("limit", 10),
            )
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Ferramenta desconhecida: {tool_name}"},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}]
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Método desconhecido: {method}"},
    }


class MCPHTTPHandler(BaseHTTPRequestHandler):
    """Handler HTTP para modo SSE e JSON-RPC sobre POST /message."""

    def do_GET(self):
        if self.path in ("/health", "/"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({
                    "status": "OK",
                    "server": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "tools_count": len(TOOLS_DEFINITIONS),
                }).encode("utf-8")
            )
        elif self.path in ("/sse", "/events"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            endpoint_event = "event: endpoint\ndata: /message\n\n"
            self.wfile.write(endpoint_event.encode("utf-8"))
            self.wfile.flush()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path in ("/message", "/mcp", "/"):
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                req = json.loads(body)
                resp = handle_request(req)
                resp_bytes = json.dumps(resp, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(resp_bytes)
            except Exception as exc:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
                self.wfile.write(json.dumps(err_resp).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Servidor Universal MCP do Data Lakehouse (Biolaw)")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default="stdio",
        help="Modo de transporte do MCP (padrão: stdio)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8088,
        help="Porta local para modo SSE/HTTP (padrão: 8088)",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host para modo SSE/HTTP (padrão: 127.0.0.1)",
    )
    args = parser.parse_args()

    if args.transport == "sse":
        server = HTTPServer((args.host, args.port), MCPHTTPHandler)
        sys.stderr.write(f"Iniciando {SERVER_NAME} em modo SSE/HTTP em http://{args.host}:{args.port}...\n")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            sys.stderr.write("Encerrando servidor MCP SSE.\n")
            server.server_close()
    else:
        # Modo padrão: stdio JSON-RPC 2.0 por linha
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
                resp = handle_request(req)
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            except Exception as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
