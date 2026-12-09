# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## Observado

`/admin/calls`, resumido (`task input_tokens cached_tokens cost_usd`):

```
answer 1645 0 0.0044625
embed     9 0 1.8e-07
answer 1643 0 0.0045175
embed    12 0 2.4e-07
```

Duas chamadas `answer` seguidas, com mais de 1.600 tokens de entrada cada, e `cached_tokens: 0` nas duas. O system prompt (`MANUAL`) tem 5.759 caracteres, cerca de 1.440 tokens, igual em toda chamada: deveria ser lido do cache de prompt do provider a 10% do preço.

A conta bate com o relato. Com 1.408 tokens lidos do cache (os ~1.440 do prefixo, em blocos de 128) numa entrada de 1.645, a entrada de uma chamada cai de 1.645 × US$ 2,50/1M = US$ 0,0041 para 237 × 2,50/1M + 1.408 × 0,25/1M = US$ 0,0009; somando os ~35 tokens de saída (US$ 0,00035), a chamada vai de US$ 0,0045 para US$ 0,0013. A razão, ~3,4x, é a da fatura antes e depois de 12/08 (US$ 5,43 / US$ 1,59 = 3,4 por dia, com o mesmo volume).

## Causa

`app/assistant/prompt.py`: a data e a hora atuais, com microssegundos, são a **primeira** linha do system prompt.

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache de prompt do provider é por prefixo: o primeiro caractere diferente zera o aproveitamento dali em diante. Como o timestamp muda a cada chamada, o prefixo comum entre duas chamadas para em `<|system|>\nData e hora atual: 2026-..`, muito abaixo dos 1.024 tokens. O `app/CHANGELOG.md` registra a mudança em 2026-08-12, a data em que a fatura mudou de patamar.

## Correção

[ADR 0003: prefixo estável no prompt, data e hora no fim](../adr/0003-prefixo-estavel-no-prompt.md)

## Itens da suíte

- `inc04-prefixo-no-cache-do-provider`
- `inc06-captura-de-conteudo-por-ambiente`, rodado em `development`, confere que a data e a hora continuam nas mensagens enviadas ao modelo
