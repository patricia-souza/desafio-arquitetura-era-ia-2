# INC-06: CPF e salário na telemetria

Relato: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, ambiente limpo, `APP_ENV=production`)

```
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## Observado

```
      1 418.273.905-61
      1 4.850,00
```

No Jaeger, o trace dessa pergunta tem um único span, `ask`, com os atributos:

```
app.tenant_id   estrela
app.employee_id E001
app.question    Quantos dias de férias eu tenho?
app.prompt      TASK: answer\nQUESTION: ...\nCONTEXT:\n[source: colaborador]\nNome: Ana Souza\nCPF: 418.273.905-61\nSalário: R$ 4.850,00\n...
app.answer      Saldo de férias disponível: 18 dias.
app.origin      model
```

O prompt inteiro, com o bloco do colaborador vindo do `hr-fake`, vai para o trace em produção. E o trace não ajuda o suporte: é um span só, sem dizer em que etapa (cache, busca, modelo) a resposta foi decidida.

## Causa

- `app/assistant/main.py`, `ask`: grava conteúdo no span sem olhar o ambiente.

  ```python
  span.set_attribute("app.question", question)
  ...
  span.set_attribute("app.prompt", messages[1]["content"])
  span.set_attribute("app.answer", answer)
  ```

- `app/assistant/prompt.py`, `employee_block`: o contexto enviado ao modelo traz `CPF:` e `Salário:`.
- `app/assistant/telemetry.py` e `compose.yaml` (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`): a aplicação exporta direto para o Jaeger, sem nenhum ponto onde se possa redigir o que sai. `APP_ENV` existe em `config.py` mas não decide nada.

## Correção

[ADR 0005: política de telemetria, captura por ambiente e redação no Collector](../adr/0005-politica-de-telemetria.md)

## Itens da suíte

- `inc06-sem-cpf-e-salario-no-jaeger`
- `inc06-captura-de-conteudo-por-ambiente`
- `inc06-collector-redige-cpf-e-salario`
- Requisito 3 (spans por etapa): `obs-spans-por-etapa`
