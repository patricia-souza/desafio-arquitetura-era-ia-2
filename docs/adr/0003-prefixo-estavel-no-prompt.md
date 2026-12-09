# 0003. Manter o prefixo do prompt estável: manual fixo primeiro, data e hora no fim

- Status: aceita
- Data: 2026-12-09
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

Desde 12/08 a data e a hora atuais, com microssegundos, eram a primeira linha do system prompt. O cache de prompt do provider é por prefixo: a partir de 1.024 tokens em comum com uma chamada dos últimos 5 minutos, a entrada repetida custa 10% do preço. Com o timestamp na frente, o prefixo comum entre duas chamadas parava em `Data e hora atual: 2026-...`, e `cached_tokens` era sempre 0.

O manual fixo tem 5.759 caracteres (~1.440 tokens) e se repete em toda chamada. As contas estão no [INC-04](../incidents/INC-04.md): com o prefixo aproveitado, uma chamada cai de ~US$ 0,0045 para ~US$ 0,0013 (3,4x), a mesma razão da fatura de agosto. A feature de 12/08 precisa continuar: o modelo recebe a data e a hora em toda chamada.

## Opções consideradas

1. Data e hora no fim do system prompt.
2. Data e hora na mensagem do usuário.
3. Arredondar o timestamp (para o dia ou a hora) e manter no começo.

## Decisão

Opção 1 (`app/assistant/prompt.py`, `system_prompt`): `MANUAL` primeiro e `Data e hora atual: <ISO, segundos>` na última linha do system prompt. A regra geral: tudo o que muda a cada chamada fica depois do que não muda.

A opção 2 funciona igual para o cache, mas mistura o que é instrução do sistema com o bloco de tarefa (`TASK/QUESTION/CONTEXT`) que o provider interpreta. A opção 3 só adia o problema: o prefixo ainda quebra uma vez por hora ou por dia, o aproveitamento fica refém de onde cai o arredondamento, e a hora perde precisão para perguntas de prazo.

## Consequências

- Chamadas seguidas leem 1.408 tokens do cache (o manual em blocos de 128) e ficam mais rápidas: a latência do provider cresce com a entrada não cacheada.
- O manual vira parte do contrato de custo: uma edição nele invalida o cache por até 5 minutos, e um texto dinâmico inserido antes dele faz o INC-04 voltar. O item `inc04-prefixo-no-cache-do-provider` vigia isso.
- O prefixo precisa continuar acima de 1.024 tokens. Encurtar o manual abaixo disso zera o aproveitamento.

## Evidência

- `inc04-prefixo-no-cache-do-provider`: a segunda chamada `answer` seguida tem `cached_tokens >= 1024`.
- `inc06-captura-de-conteudo-por-ambiente`, em `development`, confere `Data e hora atual` nas mensagens enviadas ao modelo. No trace, o span `chat gpt-fake-large` traz `gen_ai.usage.cache_read.input_tokens: 1408`.

```
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=4"    # answer 1641 tokens, cached_tokens 1408
```
