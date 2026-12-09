# 0001. Pôr a empresa na chave do cache e não cachear perguntas sobre o próprio colaborador

- Status: aceita
- Data: 2026-12-09
- Nível: software
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

Os dois caches de respostas (exato e semântico) usavam só a pergunta como chave. A resposta, porém, depende de mais coisas:

- da **empresa**: os trechos do contexto vêm da base dela. No INC-01 o Bruno (Boreal) recebeu de `semantic_cache` o vale-refeição da Estrela, e com a pergunta idêntica recebeu de `exact_cache` o prazo de reembolso da Estrela (60 dias em vez de 30);
- de **quem pergunta** e do **estado atual do `hr-fake`**, quando a pergunta é sobre a própria situação. No INC-02 o Carlos recebeu o saldo da Ana (18 em vez de 7), e uma correção de saldo no `hr-fake` não aparecia nunca.

Desligar os caches resolveria os dois incidentes e devolveria o custo do INC-04. A restrição do desafio exige que os dois caches continuem servindo o que pode ser reaproveitado.

## Opções consideradas

1. Empresa na chave dos dois caches, e o colaborador na chave das perguntas pessoais (com TTL curto).
2. Empresa na chave dos dois caches, e perguntas pessoais fora do cache (nem leitura, nem escrita).
3. Desligar o cache semântico e manter só o exato, com a empresa na chave.

## Decisão

Opção 2.

- `answer_cache` e `semantic_cache` ganharam `tenant_id`. A chave exata é `sha256(tenant_id + "\n" + pergunta normalizada)`, e a busca semântica filtra `WHERE tenant_id = %s` antes de ordenar pela distância (`app/assistant/cache.py`). O limiar de 0,92 continua o mesmo.
- Uma pergunta pessoal (`hr.is_personal`) pula os dois caches (`app/assistant/main.py`, `ask`, atributo `app.cache.policy = bypass_personal`). A fonte de verdade sobre o colaborador é o `hr-fake`. Guardar a resposta, mesmo com o colaborador na chave (opção 1), ainda serviria um saldo velho até o TTL vencer, e qualquer TTL é um palpite sobre quando o RH muda o cadastro. O custo é pequeno: só as perguntas pessoais deixam de ser cacheadas.
- Respostas bloqueadas pela verificação de saída ([ADR 0004](0004-defesa-contra-conteudo-hostil.md)) também não são gravadas.

A opção 3 resolve o vazamento, mas perde o reaproveitamento de variações da mesma pergunta, que motivou o cache semântico em 20/07.

## Consequências

- Uma resposta gerada para uma empresa nunca é servida a outra, por nenhum dos dois caches.
- Dentro da empresa, a mesma pergunta de política continua vindo do cache, sem chamada `answer`.
- Toda pergunta pessoal custa uma chamada ao `hr-fake`, um embedding e uma chamada `answer`. Com o prefixo estável do [ADR 0003](0003-prefixo-estavel-no-prompt.md), essa chamada custa ~US$ 0,0013.
- A detecção de pergunta pessoal continua por palavras-chave (`eu`, `meu`, `minha`...). Uma pergunta pessoal sem essas palavras não busca os dados do colaborador, então a resposta dela não depende de quem pergunta e pode ser cacheada sem vazar nada. Limitação conhecida, fora do escopo.
- Mudar o schema exige subir com o volume limpo (`docker compose down -v`).

## Evidência

- `inc01-vr-boreal-depois-da-estrela`, `inc01-pergunta-identica-outra-empresa`: a Boreal recebe a resposta dela, com `origin: model`.
- `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado-no-hr`, `inc02-beneficios-de-cada-um`: cada um recebe o próprio dado, atualizado.
- `cache-mesma-empresa-outro-colaborador`, `cache-semantico-mesma-empresa`: o Carlos recebe de cache a resposta gerada para a Ana, com zero chamadas `answer` novas em `/admin/calls`.

```
ask tok-ana "Qual o valor do vale-refeição?"      # origin model
ask tok-bruno "qual é o valor do vale-refeição?"  # "A Metalúrgica Boreal não oferece vale-refeição.", origin model
ask tok-carlos "Qual o valor do vale-refeição?"   # R$ 35,00, origin exact_cache
```
