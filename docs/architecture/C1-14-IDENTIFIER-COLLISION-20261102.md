# Colisão de identificador do handoff M06 — 2026-11-02

## Observação

O handoff em `/home/aiops/scratch/correcoes-20261101/m06-broker-adapter/HANDOFF-20261101.md` e o recibo de ACK do writer identificam o candidato broker–M06 como `C1-14`.

O ledger de execução atual, `evidence/bioplatform-correcoes-c1-20261101/activation/EXECUTION-C1.json`, também usa `C1-14`, mas para a correção da interrupção de commit do attempt ledger. O estado registrado para esse item é `attempt-ledger_commit-interruption-fix_synthetic_pg_offline_and_independent_review_passed_unpublished_runtime_gates_open_baseline_vs_current_evidence_reconciled_no_runtime_acceptance`.

## Consequência

Há dois escopos diferentes com o mesmo identificador. Isso pode fazer progresso, aceite, bloqueios e evidências do adapter serem atribuídos à correção do ledger ou vice-versa. A colisão não muda o escopo técnico aprovado do checkout isolado e não justifica escrever no ledger compartilhado.

## Resolução necessária

O coordenador deve atribuir um identificador único ao candidato broker–M06 e atualizar o handoff/registro de coordenação correspondente. Até essa decisão, este checkout permanece candidato local e não deve ser marcado como conclusão de `C1-14` no ledger compartilhado. Nenhum arquivo do registry/ledger compartilhado foi alterado.

## Evidência local

- Handoff: `/home/aiops/scratch/correcoes-20261101/m06-broker-adapter/HANDOFF-20261101.md`
- ACK do writer: `evidence/bioplatform-correcoes-c1-20261101/activation/m06-writer-ack-v1/RECEIPT.json`
- Identificador no ledger: `evidence/bioplatform-correcoes-c1-20261101/activation/EXECUTION-C1.json`
