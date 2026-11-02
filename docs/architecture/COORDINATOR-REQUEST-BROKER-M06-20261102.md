# Decisões de coordenação necessárias — adapter broker–M06

Pedido inicial de coordenação preservado. A M3 atual registra subtrilhas distintas para BROKER e LEDGER; o ACK de coordenação está no workspace de execução M3. A liberação da carga e o aceite de integração permanecem próprios. Este checkout mantém o candidato broker–M06 isolado, sem commit, e não modifica serviços ou o ledger compartilhado.

Para integrar sem conflito de ownership, o coordenador precisa registrar:

1. **ID único da tarefa:** o handoff preparado usa C1-14, identificador que o ledger atual já atribui a outra correção. Atribuir um ID livre; não reutilizar C1-14.
2. **Aceite ou findings:** revisar o manifesto e o diff local e registrar aceite do candidato, ou devolver findings específicos.
3. **Revisão independente:** nomear executor/revisor independente e manter a revisão distinta desta auto-revisão estática.
4. **Gates de validação:** registrar quando a trava `HEAVY-VPS.lock` for liberada antes de solicitar execução da suíte.

## Pacote atual

- Manifesto e hashes: `M06-CANDIDATE-MANIFEST-20261102.json`
- Código: `integrations/drive/broker_capture.py`
- Casos sintéticos preparados: `tests/document_access/test_broker_capture_adapter.py` (contagem vigente no manifesto; não executados)
- Contrato e fluxos: `M06-BROKER-CAPTURE-ADAPTER.md`
- Auto-revisão estática: `M06-BROKER-CAPTURE-STATIC-REVIEW-20261102.md`
- Detalhe da colisão: `C1-14-IDENTIFIER-COLLISION-20261102.md`

O candidato continua sem commit, PR, push ou alteração de runtime. Providers reais de autorização e região, storage durável e wiring/qualificação do consumidor seguem fora do que este checkout offline pode provar.
