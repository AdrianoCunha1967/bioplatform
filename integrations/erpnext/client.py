"""
client.py
=========
Cliente oficial para integração e reconciliação financeira entre BioPlatform_ e ERPNext.
Garante segregação estrita entre proposta técnica, aprovação humana e reconciliação contábil.
Em conformidade com AGENTS.md e M16.
"""

import hashlib
import hmac
import json
import os
import time
import urllib.request
import urllib.error
import uuid
from typing import Any, Callable, Dict, List, Optional

ERP_DEFAULT_URL = "http://127.0.0.1:8000"
CONNECT_TIMEOUT_SECONDS = 8.0
DEADLINE_TIMEOUT_SECONDS = 25.0


class ERPNextClient:
    """
    Cliente REST desacoplado para integração com ERPNext.
    Não permite pagamentos automáticos nem emissão direta sem token de autorização humana.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        signing_secret: Optional[str] = None,
        timeout: float = CONNECT_TIMEOUT_SECONDS,
        http_poster: Optional[Callable[[str, Dict[str, Any], Dict[str, str], float], Dict[str, Any]]] = None,
    ):
        self.base_url = (base_url or os.getenv("ERPNEXT_BASE_URL", ERP_DEFAULT_URL)).rstrip("/")
        self.api_key = api_key or os.getenv("ERPNEXT_API_KEY", "")
        self.api_secret = api_secret or os.getenv("ERPNEXT_API_SECRET", "")
        self.signing_secret = signing_secret or os.getenv("BIOPLATFORM_ERP_SIGNING_SECRET", "synthetic-dev-signing-secret")
        self.timeout = timeout
        self.http_poster = http_poster or self._default_http_post

    def _default_http_post(
        self,
        url: str,
        data: Dict[str, Any],
        headers: Dict[str, str],
        timeout: float,
    ) -> Dict[str, Any]:
        req_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=req_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp_data = resp.read()
                return {
                    "success": True,
                    "status_code": resp.status,
                    "body": json.loads(resp_data.decode("utf-8")),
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

    def _generate_signature(self, payload_str: str) -> str:
        return hmac.new(self.signing_secret.encode("utf-8"), payload_str.encode("utf-8"), hashlib.sha256).hexdigest()

    def create_financial_proposal(
        self,
        actor_id: str,
        customer: str,
        empreendimento: str,
        items: List[Dict[str, Any]],
        notes: str = "",
    ) -> Dict[str, Any]:
        """
        Cria uma proposta financeira técnica (Draft Proposal).
        Não gera débito nem autoriza pagamento.
        """
        proposal_id = f"prop_{uuid.uuid4().hex[:10]}"
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        total_amount = sum(float(item.get("rate", 0.0)) * float(item.get("qty", 1)) for item in items)

        payload = {
            "proposal_id": proposal_id,
            "stage": "PROPOSAL",
            "actor_id": actor_id,
            "customer": customer,
            "empreendimento": empreendimento,
            "total_amount": round(total_amount, 2),
            "items": items,
            "notes": notes,
            "created_at_utc": timestamp,
            "docstatus": 0,  # Draft imutável
            "payment_blocked": True,
        }

        payload_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        signature = self._generate_signature(payload_bytes)

        headers = {
            "Content-Type": "application/json",
            "X-BioPlatform-Event-ID": proposal_id,
            "X-BioPlatform-Signature": signature,
            "X-BioPlatform-Actor": actor_id,
            "X-BioPlatform-Stage": "PROPOSAL",
        }

        target_url = f"{self.base_url}/api/resource/Financial Proposal"
        resp = self.http_poster(target_url, payload, headers, self.timeout)

        return {
            "status": "PROPOSED",
            "proposal_id": proposal_id,
            "total_amount": round(total_amount, 2),
            "signature": signature,
            "response": resp,
        }

    def reconcile_approved_invoice(
        self,
        proposal_id: str,
        linear_approval_id: str,
        authorizer_actor: str,
        total_amount: float,
        customer: str,
        empreendimento: str,
    ) -> Dict[str, Any]:
        """
        Reconcilia uma fatura contábil no ERPNext após validação e autorização humana via Linear Gate (M10).
        Sem o linear_approval_id válido, a reconciliação é bloqueada por segurança.
        """
        if not linear_approval_id or not linear_approval_id.startswith("LIN-APP-"):
            return {
                "status": "BLOCKED",
                "error": "Ação negada: linear_approval_id ausente ou inválido. Exige autorização humana do Linear Gate.",
            }

        reconciliation_id = f"rec_{uuid.uuid4().hex[:10]}"
        timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        payload = {
            "reconciliation_id": reconciliation_id,
            "proposal_ref": proposal_id,
            "linear_approval_id": linear_approval_id,
            "authorized_by": authorizer_actor,
            "customer": customer,
            "empreendimento": empreendimento,
            "amount": total_amount,
            "reconciled_at_utc": timestamp,
            "status": "RECONCILED_DRAFT",
        }

        payload_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        signature = self._generate_signature(payload_bytes)

        headers = {
            "Content-Type": "application/json",
            "X-BioPlatform-Event-ID": reconciliation_id,
            "X-BioPlatform-Signature": signature,
            "X-BioPlatform-Actor": authorizer_actor,
            "X-BioPlatform-Approval-Ref": linear_approval_id,
        }

        target_url = f"{self.base_url}/api/resource/Sales Invoice"
        resp = self.http_poster(target_url, payload, headers, self.timeout)

        return {
            "status": "RECONCILED",
            "reconciliation_id": reconciliation_id,
            "proposal_ref": proposal_id,
            "linear_approval_id": linear_approval_id,
            "signature": signature,
            "response": resp,
        }
