"""
notifier.py
===========
Hub determinístico de despacho de eventos e notificações da BioPlatform_.
Suporta despacho multicanal: Webhooks (Slack/Discord), Linear Bridge e auditoria.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
import sys
import urllib.request
from typing import Any, Callable, Dict, List, Optional


@dataclass
class PlatformEvent:
    event_id: str
    event_type: str  # ex: LAKEHOUSE_INGESTION_COMPLETED, CONDICIONANTE_ALERT, PIPELINE_FAILED
    severity: str    # INFO, WARNING, CRITICAL, SUCCESS
    timestamp_utc: str
    empreendimento: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def create(
        cls,
        event_type: str,
        severity: str = "INFO",
        empreendimento: str = "CANONICAL",
        payload: Optional[Dict[str, Any]] = None,
    ) -> "PlatformEvent":
        now_iso = datetime.now(timezone.utc).isoformat()
        digest = hashlib.sha256(f"{event_type}:{empreendimento}:{now_iso}".encode("utf-8")).hexdigest()[:12]
        return cls(
            event_id=f"evt_{digest}",
            event_type=event_type,
            severity=severity.upper(),
            timestamp_utc=now_iso,
            empreendimento=empreendimento,
            payload=payload or {},
        )


class EventDispatcher:
    """
    Despachante canônico de eventos.
    Gerencia envio para Webhook externo, integração com Linear e histórico local.
    """

    def __init__(
        self,
        webhook_url: Optional[str] = None,
        n8n_bridge: Optional[Any] = None,
        http_poster: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    ):
        self.webhook_url = webhook_url or os.getenv("BIOPLATFORM_ALERT_WEBHOOK_URL")
        self.n8n_bridge = n8n_bridge
        self.http_poster = http_poster or self._default_http_post
        self.event_history: List[Dict[str, Any]] = []

    def _default_http_post(self, url: str, data: Dict[str, Any]) -> bool:
        """Post HTTP padrão com timeout seguro e sem vazamento de segredos."""
        try:
            req_data = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=req_data,
                headers={"Content-Type": "application/json", "User-Agent": "BioPlatform-Notifier/1.0"},
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status in (200, 201, 204)
        except Exception as exc:
            sys.stderr.write(f"Aviso: Falha ao enviar webhook ({url}): {exc}\n")
            return False

    def format_slack_payload(self, event: PlatformEvent) -> Dict[str, Any]:
        """Formata evento para layout compatível com Incoming Webhooks do Slack."""
        color = "#10B981" if event.severity in ("INFO", "SUCCESS") else ("#F59E0B" if event.severity == "WARNING" else "#EF4444")
        return {
            "text": f"[{event.severity}] BioPlatform_ Evento: {event.event_type} ({event.empreendimento})",
            "attachments": [
                {
                    "color": color,
                    "title": f"Evento {event.event_type}",
                    "fields": [
                        {"title": "ID", "value": event.event_id, "short": True},
                        {"title": "Empreendimento", "value": event.empreendimento, "short": True},
                        {"title": "Timestamp UTC", "value": event.timestamp_utc, "short": True},
                        {"title": "Severidade", "value": event.severity, "short": True},
                    ],
                    "text": json.dumps(event.payload, indent=2, ensure_ascii=False) if event.payload else "Sem payload adicional",
                }
            ],
        }

    def format_linear_comment(self, event: PlatformEvent) -> str:
        """Gera comentário markdown pronto para anexar a issues do Linear."""
        return (
            f"### 🤖 BioPlatform_ Evento: `{event.event_type}`\n"
            f"- **ID**: `{event.event_id}`\n"
            f"- **Severidade**: `{event.severity}`\n"
            f"- **Empreendimento**: `{event.empreendimento}`\n"
            f"- **Data/Hora UTC**: `{event.timestamp_utc}`\n\n"
            f"```json\n{json.dumps(event.payload, indent=2, ensure_ascii=False)}\n```"
        )

    def dispatch(self, event: PlatformEvent) -> Dict[str, Any]:
        """
        Despacha o evento para todos os canais configurados e armazena recibo no histórico.
        """
        event_dict = event.to_dict()
        receipt = {
            "event_id": event.event_id,
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
            "webhook_sent": False,
            "event": event_dict,
        }

        if self.webhook_url:
            slack_payload = self.format_slack_payload(event)
            receipt["webhook_sent"] = self.http_poster(self.webhook_url, slack_payload)
        else:
            receipt["webhook_sent"] = False
            receipt["notice"] = "BIOPLATFORM_ALERT_WEBHOOK_URL não configurada; evento registrado localmente."

        if self.n8n_bridge:
            try:
                receipt["n8n_receipt"] = self.n8n_bridge.dispatch_event(event)
            except Exception as exc:
                receipt["n8n_receipt"] = {"delivered": False, "error": type(exc).__name__}

        self.event_history.append(receipt)
        return receipt
