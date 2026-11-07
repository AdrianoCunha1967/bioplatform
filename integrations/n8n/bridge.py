"""
bridge.py
=========
Ponte determinística de despacho e integração entre BioPlatform_ e n8n.
Segurança: HMAC-SHA256, isolamento estrito de segredos, retry com backoff e deadlines.
"""

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request
import urllib.error
from typing import Any, Callable, Dict, Optional

from integrations.communications.notifier import PlatformEvent

DEFAULT_N8N_WEBHOOK_URL = "https://gavi22.app.n8n.cloud/webhook/bioplatform-events"
CONNECT_TIMEOUT_SECONDS = 8.0
DEADLINE_TIMEOUT_SECONDS = 25.0


class N8nBridgeClient:
    """
    Cliente seguro de despacho de eventos para webhooks do n8n.
    Garante autenticação por HMAC-SHA256, rastreabilidade por Event ID e tolerância a falhas.
    """

    def __init__(
        self,
        webhook_url: Optional[str] = None,
        secret_key: Optional[str] = None,
        timeout_seconds: float = CONNECT_TIMEOUT_SECONDS,
        max_retries: int = 3,
        http_poster: Optional[Callable[[str, bytes, Dict[str, str], float], Dict[str, Any]]] = None,
    ):
        self.webhook_url = webhook_url or os.getenv("BIOPLATFORM_N8N_WEBHOOK_URL", DEFAULT_N8N_WEBHOOK_URL)
        self.secret_key = secret_key or os.getenv("BIOPLATFORM_N8N_WEBHOOK_SECRET", "")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(1, max_retries)
        self.http_poster = http_poster or self._default_http_post

    def compute_signature(self, payload_bytes: bytes) -> str:
        """Calcula assinatura HMAC-SHA256 sobre o payload bruto."""
        if not self.secret_key:
            return ""
        sig = hmac.new(self.secret_key.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
        return f"sha256={sig}"

    def verify_signature(self, payload_bytes: bytes, signature_header: str) -> bool:
        """Verifica se a assinatura recebida coincide com a chave secreta em tempo constante."""
        if not self.secret_key:
            return False
        expected = self.compute_signature(payload_bytes)
        return hmac.compare_digest(expected, signature_header)

    def _default_http_post(
        self,
        url: str,
        data: bytes,
        headers: Dict[str, str],
        timeout: float,
    ) -> Dict[str, Any]:
        """Post HTTP real com proteção contra vazamento de segredos."""
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                resp_body = response.read().decode("utf-8", errors="replace")
                return {
                    "success": response.status in (200, 201, 202, 204),
                    "status_code": response.status,
                    "response_body": resp_body[:2048],
                    "error": None,
                }
        except urllib.error.HTTPError as http_err:
            return {
                "success": False,
                "status_code": http_err.code,
                "response_body": http_err.read().decode("utf-8", errors="replace")[:1024],
                "error": f"HTTP {http_err.code}",
            }
        except Exception as exc:
            return {
                "success": False,
                "status_code": None,
                "response_body": None,
                "error": type(exc).__name__,
            }

    def dispatch_event(self, event: PlatformEvent) -> Dict[str, Any]:
        """
        Despacha um PlatformEvent para o webhook do n8n com assinatura e rastreabilidade.
        Retorna recibo estruturado de entrega.
        """
        payload_dict = event.to_dict()
        payload_bytes = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "BioPlatform-n8n-Bridge/1.0",
            "X-BioPlatform-Event-ID": event.event_id,
            "X-BioPlatform-Timestamp": event.timestamp_utc,
        }

        signature = self.compute_signature(payload_bytes)
        if signature:
            headers["X-BioPlatform-Signature"] = signature
            # Suporte a compatibilidade legada do Gaviao se configurado
            headers["X-Gaviao-V2-Bridge"] = signature

        receipt: Dict[str, Any] = {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "target_url": self.webhook_url,
            "has_signature": bool(signature),
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
            "attempts": 0,
            "delivered": False,
            "status_code": None,
            "error": None,
        }

        start_time = time.monotonic()
        for attempt in range(1, self.max_retries + 1):
            receipt["attempts"] = attempt
            # Verificar se ultrapassou deadline global de 25s
            if (time.monotonic() - start_time) > DEADLINE_TIMEOUT_SECONDS:
                receipt["error"] = "DeadlineTimeoutExceeded"
                break

            result = self.http_poster(self.webhook_url, payload_bytes, headers, self.timeout_seconds)
            receipt["status_code"] = result.get("status_code")

            if result.get("success"):
                receipt["delivered"] = True
                receipt["response_snippet"] = result.get("response_body")
                receipt["error"] = None
                break
            else:
                receipt["error"] = result.get("error")
                if attempt < self.max_retries:
                    # Backoff linear/exponencial suave
                    time.sleep(0.1 * (2 ** (attempt - 1)))

        return receipt

    def ping(self) -> bool:
        """Verifica se o endpoint do n8n responde a teste sintético."""
        ping_event = PlatformEvent.create(
            event_type="N8N_PING_TEST",
            severity="INFO",
            empreendimento="CANONICAL",
            payload={"action": "ping", "test": True},
        )
        receipt = self.dispatch_event(ping_event)
        return bool(receipt.get("delivered"))


def get_n8n_bridge(
    webhook_url: Optional[str] = None,
    secret_key: Optional[str] = None,
) -> N8nBridgeClient:
    """Fábrica de conveniência para obter instância configurada do N8nBridgeClient."""
    return N8nBridgeClient(webhook_url=webhook_url, secret_key=secret_key)
