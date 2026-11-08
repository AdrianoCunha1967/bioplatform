# ERPNext Integration Contract (M16)

## 1. Contexto e Fronteira de Responsabilidade
O ERPNext atua como o sistema oficial de registro financeiro (SoR - System of Record) para a BioPlatform_ (Biolaw).
Seguindo estritamente as diretrizes de governança estabelecidas em `AGENTS.md`:

> **"Separar proposta, autorização e reconciliação financeira. BioZero não ganha permissão de pagamento. Pagamento, emissão/cancelamento fiscal, assinatura profissional, contratação e divulgação técnica final exigem autoridade e política próprias."**

Nenhum agente autônomo (seja BioZero, Codex, Gavillon ou qualquer worker n8n) possui autoridade para:
1. Executar pagamentos diretamente;
2. Emitir notas fiscais ou boletos em ambiente de produção;
3. Cancelar faturas ou títulos de cobrança.

## 2. Padrão de Integração e Fluxo em 3 Estágios

Toda transação ou impacto financeiro decorrente de serviços ambientais (consultoria de condicionantes, análise técnica de parques eólicos ou horas de curadoria de acervo) deve percorrer 3 estágios estritamente auditáveis:

```mermaid
flowchart LR
    A["Agente / Lakehouse (Proposta)"] -->|"Draft / Proposta Sintética"| B["Validação & Linear Gate (Autorização Humana)"]
    B -->|"Aprovação Assinada (M10)"| C["ERPNext SoR (Reconciliação Contábil)"]
    C -->|"Recibo Imutável SHA-256"| D["BigQuery Lakehouse Audit"]
```

1. **Proposta (`PROPOSAL`)**: Agente gera esboço estruturado com evidências técnicas, horas trabalhadas ou medição de consumo do Lakehouse.
2. **Autorização (`APPROVAL_GATE`)**: O gate de aceite humano via Linear (`M10`) valida a integridade, valor e condicionantes do contrato.
3. **Reconciliação (`RECONCILIATION`)**: Lançamento no ERPNext como rascunho contábil (`Sales Invoice` ou `Timesheet` com docstatus `Draft`).

## 3. Especificação da API e Headers Criptográficos
- Protocolo: REST / JSON-RPC 2.0 sobre TLS
- Cabeçalhos de rastreabilidade:
  - `X-BioPlatform-Event-ID`: ID único do evento (`evt_...`)
  - `X-BioPlatform-Signature`: Assinatura HMAC-SHA256 do payload
  - `X-BioPlatform-Actor`: Agente ou usuário solicitante
  - `X-BioPlatform-Approval-Ref`: Identificador da aprovação humana no Linear (obrigatório para status avançados)

## 4. Isolamento e Segurança
- Segredos e tokens de API permanecem estritamente fora do repositório Git e logs.
- Timeout estrito: 8.0s para conexão, 25.0s para resposta global.
- Sem conexão direta com a porta restrita `54329` (*aiops rootless dockerd*).
