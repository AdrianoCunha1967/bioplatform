# M06 e broker: candidata de transporte com RAB nativo

**Rascunho de integração offline. Não instalar, não habilitar e não usar com credenciais reais a partir deste diretório.** O broker existente permanece ativo e não foi modificado. A integração real e o setup completo continuam pendentes.

## O que avançou

A versão anterior recusava a classe de credencial usada pelo broker. Esta candidata mantém essa recusa como padrão, mas permite um opt-in explícito de `RegionalPolicy` para uma credencial nova da classe `service_account.Credentials`, de identidade exata e configuração restrita. O objeto de política é uma entrada de um chamador confiável: **não é prova de autorização, identidade, permissão ou política efetiva**.

Com signatário e respostas fictícios, a classe real do `google-auth` da release renovou uma credencial isolada, realizou o lookup regional e transmitiu o cabeçalho regional validado ao consumidor M06 real. Sem um valor regional válido e coerente, o transporte nega a leitura Drive. Resposta IAM ausente, inválida, negada ou redirecionada não é tratada como ausência de política. O token solicitado pelo clone usa `drive.readonly`; um escopo retornado mais amplo é recusado, mas um campo de escopo omitido não comprova o escopo efetivamente emitido.

O experimento fixa `google-auth 2.62.0`, `requests 2.34.2` e `urllib3 2.8.0`, e consulta internamente o snapshot RAB e o worker privados dessas versões. Requer requalificação integral em mudança de versão. Ele exige credencial nova sem RAB previamente em cache, sem delegação, claims adicionais, self-signed JWT ou quota project. O clone ainda pode compartilhar o signer da credencial de origem; essa concorrência e a custódia não foram qualificadas.

## Limites técnicos e de operação

- O lookup nativo é assíncrono. O adapter espera por um valor válido antes de chamar Drive, compara valor e expiração do mesmo snapshot e revalida o snapshot e o cabeçalho antes de `send`. A comparação não é atômica com o envio ou com mudanças no Google. A política regional efetiva e a adequação da localização de execução continuam desconhecidas.
- OAuth e IAM são endpoints distintos. O callback de IAM usa sessão própria, destino fixo derivado da identidade validada, sem redirects ou leitura de corpo de erro, limite de bytes e timeout por operação. Falha local é normalizada para um **sinal interno de erro**, não para um status atribuído ao Google. A biblioteca pode registrar uma mensagem genérica sobre falha HTTP/retries mesmo se não houve envio; não usá-la como evidência de tentativa ou resposta do provedor.
- O timeout por socket e a espera do lookup **não constituem prazo global**. O fechamento tenta encerrar as sessões e aguardar o worker; timeout ou erro de limpeza são reportados, mas isso não prova que um recurso com falha foi fechado. O runtime precisa de processo isolado, prazo externo forte e reconciliação da mesma tentativa antes de qualquer repetição.
- A candidata recusa algumas condições de ambiente inseguro antes de copiar e enviar, mas o processo precisa manter ambiente e código estáveis. Telemetria que capture variáveis locais em exceções síncronas pode capturar assertion ou token; isso precisa ser desativado e verificado no runtime. Quando o chamador já está dentro de outro `except`, uma interrupção de limpeza pode conservar a exceção externa em `__context__`, mesmo com a cadeia suprimida no traceback padrão. Telemetria que percorre cadeias de exceções também requer qualificação. Os testes de logs e limpeza são pontuais, não garantia universal de sigilo.
- Scope do token não substitui ACL Drive nem fronteira por projeto. Ainda faltam identidade e permissões reais, política IAM/RAB, egress, signer/concorrência, prazo global, guarda de atalhos/rotas legadas, autoridade de projeto, catálogo/invalidação duráveis e consumidores Paperclip/n8n. Nenhuma dessas condições foi qualificada pela fixture.

## Evidência reproduzível

Na VPS, 67 testes RAB e do adapter passaram com sockets e DNS bloqueados, sem arquivo de credencial, conta, Google ou serviço reais, usando o M06 da main privada `bf6ed6fda098a6d3bc7a64728c185e84c1c46fd2`. Mais três testes de compatibilidade passaram contra o snapshot aceito anterior. A revisão independente e os hashes exatos são registrados no recibo que acompanha este handoff.

O responsável deve comparar este snapshot com os handoffs anteriores, obter o resultado da leitura IAM já coordenada, definir a política e a janela do runtime, e revisar novamente a cadeia de credenciais e as condições acima antes de qualquer teste real. Não copiar segredos para o repositório nem remover o interlock por simples aprovação do objeto de política.
