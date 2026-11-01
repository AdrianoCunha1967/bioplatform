# Snapshot sintético: geração de fonte e admissão

Estes arquivos são evidência de um ensaio sintético PostgreSQL; **não são uma migration, serviço ou implementação liberada**. As extensões `.txt` mantêm o runner e o SQL inertes no checkout. Não executar diretamente no repositório.

O ensaio anterior usou cluster descartável, dados sintéticos e oito verificações; ele só testou escritores cooperativos no mesmo banco. Uma alteração externa no Drive pode ocorrer sem atualizar a geração registrada, e o commit do banco não comprova um efeito externo. Identidade, autorização por tenant, restauração, ABA e entrega real seguem pendentes. `dispatched` neste fixture significa admissão interna, não entrega ao provedor.

O runner histórico calcula o lock a partir do diretório pai: copiá-lo ou executá-lo aqui usaria um lock diferente do lock de produção coordenado. Repetições requerem revisão de dependências, snapshot separado, ambiente e lock global corretos, janela coordenada e reconciliação de qualquer resultado desconhecido. O teste normal de CI confere a integridade dos artefatos e sua compatibilidade com a migration de referência; ele **não executa PostgreSQL** nem valida concorrência.
