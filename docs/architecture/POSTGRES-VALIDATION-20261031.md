# Validação PostgreSQL — escopo sintético

31/10/2026. Migração 001 executada no PostgreSQL16.15 Ubuntu, em pasta privada do aiops, sem serviço do sistema ou porta TCP. Fonte SQL SHA256 `4b9b00c9b5bd43855efd84281480bbefa5e2580e271c9a37cb5013c5b00b7df5` preservada.

Dez grupos de teste reais cobriram migração/rollback, replay, checks, disputa entre conexões, snapshots, CAS, expiração após espera por lock e recibos atômicos. Dois casos focais adicionais discriminaram tenant/versão incorretos em linhas elegíveis, seguidos de controles válidos. Revisão independente PASS após uma correção de cobertura.

O dump sintético foi restaurado em outra base do mesmo cluster isolado e conferido por chaves, contagens e hashes completos. A prova preserva1marker/5eventos/6intents/2receipts do snapshot anterior ao fix1; casos novos têm evidência separada. Servidor final parado, sem PID/socket. Nenhum Paperclip ou serviço existente foi alterado.

Recibo canônico: /home/aiops/workspace/ai-engineering-hostinger-goal-20261027/evidence/bioplatform-master-execution-20261031/M06A-PG-ACCEPTANCE.json. Report e harness privados são referenciados pelo recibo, fora do Git e dos dados empresariais.

Ainda pendem: roles runtime/RLS/imutabilidade de recibos; implementação real de reserva/ACK/dispatcher; autoridade nativa e HTTP; storage/powerloss/replicação e recuperação do Paperclip gerenciado. Integridade por FK não prova isolamento de tenant. A aceitação deste teste não libera esses gates.
