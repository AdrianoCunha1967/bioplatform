#!/usr/bin/env python3
"""
scripts/test_live_notification_dispatch.py
==========================================
Script de teste e validação ao vivo do loop de despacho de eventos multicanal:
- Gera evento tipado da plataforma (PlatformEvent)
- Assina com HMAC-SHA256
- Tenta entrega para webhook configurado com fallback determinístico
- Emite recibo de auditoria com garantia de segredos mascarados
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from integrations.communications.notifier import EventDispatcher, PlatformEvent
from integrations.n8n.bridge import N8nBridgeClient, get_n8n_bridge


def main():
    print("=== [1/3] Inicializando Hub de Despacho de Eventos ===")
    webhook_url = os.getenv("BIOPLATFORM_ALERT_WEBHOOK_URL", "")
    n8n_secret = os.getenv("BIOPLATFORM_N8N_WEBHOOK_SECRET", "synthetic-staging-secret-20261107")

    # Instanciar ponte n8n
    n8n_bridge = get_n8n_bridge(
        webhook_url=os.getenv("BIOPLATFORM_N8N_WEBHOOK_URL", "https://gavi22.app.n8n.cloud/webhook/bioplatform-events"),
        secret_key=n8n_secret,
    )

    dispatcher = EventDispatcher(webhook_url=webhook_url or None, n8n_bridge=n8n_bridge)

    print(f"✔ Notifier configurado.")
    print(f"  - Webhook convencional: {'Configurado' if webhook_url else 'Modo local/audit (BIOPLATFORM_ALERT_WEBHOOK_URL ausente)'}")
    print(f"  - n8n Bridge Target: {n8n_bridge.webhook_url}")
    print(f"  - HMAC-SHA256 Secret: {'Presente (Protegido)' if n8n_secret else 'Ausente'}")

    print("\n=== [2/3] Criando Evento de Notificação: LAKEHOUSE_V1_RELEASE_DEPLOYED ===")
    event = PlatformEvent.create(
        event_type="LAKEHOUSE_V1_RELEASE_DEPLOYED",
        severity="SUCCESS",
        empreendimento="CANONICAL",
        payload={
            "release": "v1.0.0",
            "merge_commit": "5d3ba0dcd7416341c04338be603497bc0aa9ac79",
            "golden_sets_status": "Onda 1 Concluída, Onda 2 Pronta",
            "mcp_server": "127.0.0.1:8088",
            "pgvector_port": 54330,
            "unit_tests_passed": 363,
        },
    )
    print(f"✔ Evento gerado:")
    print(f"  - ID: {event.event_id}")
    print(f"  - Tipo: {event.event_type}")
    print(f"  - Timestamp UTC: {event.timestamp_utc}")
    print(f"  - Severidade: {event.severity}")

    print("\n=== [3/3] Despachando Evento ===")
    receipt = dispatcher.dispatch(event)

    print("✔ Recibo de Despacho Gerado:")
    print(json.dumps(receipt, indent=2, ensure_ascii=False))

    # Teste de conformidade de segredos: garantir que nenhum segredo vazou no recibo
    receipt_str = json.dumps(receipt)
    assert n8n_secret not in receipt_str, "ALERTA: Segredo detectado no recibo de despacho!"
    print("\n✔ Validação de Segurança Concluída: 0 segredos vazados no recibo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
