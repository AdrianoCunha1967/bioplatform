# Checklist para revisão independente do candidato broker–M06

Esta lista foi criada na etapa de preparação source-only. **Não é a revisão independente nem um aceite.** Verificar a versão e os hashes no `M06-CANDIDATE-MANIFEST-20261102.json` antes de revisar; o quadro atual e os resultados posteriores estão em `M06-BROKER-CAPTURE-ADAPTER.md`. A publicação é verificável pelo histórico Git/PR, separadamente dos gates de runtime.

## Revisão do fluxo e das fronteiras de confiança

- Confirmar que o broker só fornece IDs estáveis; autorização, identidade, política regional, transporte, ledger e sink são dependências de serviço confiáveis.
- Confirmar que o wiring regional não aceita política nula nem fallback genérico e que vincula identidade autorizada à instância exata do transporte.
- Avaliar se `transport_matches_region` exige prova suficiente de `allowedLocations` atual para a região autorizada e falha fechado para informação ausente, obsoleta ou ambígua.
- Conferir se nenhuma rota MCP ou resposta pública expõe bytes, Base64, conteúdo extraído, tokens, URL autenticada ou cabeçalhos.

## Ledger, publicação e recuperação

- Comparar os snapshots do adapter com `integrations/common/attempt_ledger.py`: `effect`, `head`, `attempt` e `receipts`; validar `head.active_attempt_id`, `head.effect_version` e o fence de versão em reserva, commit, finalização e reconciliação.
- Conferir a compatibilidade do recibo persistido com `_read()` e migrações 001/002, inclusive UUID, schema, tenant/intent/attempt/version, procedimento, estado e timestamps.
- Confirmar que a reserva ocorre antes de GET de mídia e que a mesma `attempt_id` chega ao sink e a qualquer readback.
- Verificar que toda negação pré-backend limpa o stage; depois do início do backend, timeout/exceção permanece desconhecido, sem abort, novo download ou resend.
- Confirmar que `reconcile` consulta apenas a chave idempotente do mesmo attempt e não trata snapshot de leitura como autorização para reenviar.
- Verificar sanitização de erros e conteúdo exato/fechado dos recibos e referências opacas.

## Casos de teste preparados (não executar antes da liberação da trava)

Conferir que os métodos relacionados no manifesto vigente em `tests/document_access/test_broker_capture_adapter.py` cobrem os requisitos discriminantes do handoff. Atenção aos casos adicionados de autorização canônica, divergência do head após reserva, drift antes do commit, revogação depois da reserva e mudança de revisão/ACL durante streaming. Avaliar se faltam cenários de concorrência entre processos, interrupção na fronteira backend/ledger ou falsificação de callbacks do provider. A contagem dos métodos e compilação não provam comportamento: execução continua vedada até liberação formal de `HEAVY-VPS.lock`.

## Limite do aceite

A revisão de código não qualifica providers reais de autoridade/IAM, ligação de localização ao transporte Google exato, storage privado durável, runtime de consumo, wiring MCP, serviços ou produção. Registrar findings por arquivo/linha e separar aceite do candidato offline de qualificação de runtime.
