# 0005. Telemetria: spans por etapa, captura de conteúdo por ambiente e redação no Collector

- Status: aceita
- Data: 2026-12-09
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

A auditoria do DPO achou CPF e salário nos traces de produção. A aplicação gravava a pergunta, o prompt inteiro (com o bloco do colaborador vindo do `hr-fake`) e a resposta num único span, em qualquer ambiente, e exportava direto para o Jaeger, ao qual todo o time de engenharia tem acesso e onde os traces ficam guardados por semanas.

As duas partes têm razão: o suporte precisa ver o que o assistente recebeu para investigar, e o DPO precisa que CPF e salário não se espalhem. Além disso, um span por requisição não mostra em que etapa (cache, busca, modelo) a resposta foi decidida, e todos os seis incidentes estavam numa etapa intermediária. A política vale para qualquer sistema da Vereda que mande telemetria de IA, por isso o nível é corporativo.

## Opções consideradas

1. Tirar todo conteúdo dos traces, em qualquer ambiente.
2. Captura decidida pelo ambiente, na aplicação, e redação na própria aplicação.
3. Captura decidida pelo ambiente, na aplicação, e redação no OpenTelemetry Collector, que é o único caminho até o backend.

## Decisão

Opção 3.

- **Instrumentação** (OpenTelemetry, padrão aberto). Um span por etapa do `/ask`:
  - `cache.exact_lookup` e `cache.semantic_lookup` (`app.cache.hit`, `app.cache.similarity`);
  - `embeddings text-embedding-fake`;
  - `hr.get_employee`;
  - `retrieval.search` (`app.retrieval.doc_ids`);
  - `chat gpt-fake-large`, nas GenAI semantic conventions: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`;
  - `guard.output` (`app.guard.blocked`);
  - `cache.store`.

  O span raiz `ask` traz `app.tenant_id`, `app.origin`, `app.employee_id` (identificador interno, sem nome nem documento, para cruzar com a reclamação) e `app.cache.policy`. Publicação e remoção têm spans próprios, com as violações do [ADR 0004](0004-defesa-contra-conteudo-hostil.md) e as entradas de cache invalidadas.
- **Captura de conteúdo por ambiente, numa configuração só**: `APP_ENV` define `config.CAPTURE_CONTENT`, que só é verdadeiro em `development`. Toda gravação de conteúdo passa por `telemetry.capture`.
  - Em `production` não vai conteúdo nenhum.
  - Em `development` vão `gen_ai.input.messages` (system e user, com a data e a hora), `gen_ai.output.messages`, `app.question` e `app.answer`.
  - No compose, `APP_ENV: ${APP_ENV:-production}`: o padrão é `production`, e `development` é uma escolha explícita na subida.
- **Redação no Collector, em qualquer ambiente** (`otel/collector.yaml`, processador `transform/redact_pii`):
  - remove atributos cuja chave fala de CPF ou salário;
  - troca todo CPF formatado (`\d{3}\.\d{3}\.\d{3}-\d{2}`) por `[CPF REDIGIDO]`;
  - troca o valor depois de `Salário:` por `[SALÁRIO REDIGIDO]`.

  As regras valem para os atributos de spans e de eventos. A aplicação exporta só para `otel-collector:4318`, e só o Collector exporta para o Jaeger.

A aplicação decide o que capturar. O Collector é a última barreira antes do backend e protege inclusive do que alguém capturar por engano amanhã, numa biblioteca nova ou num atributo de depuração. Por isso a redação não fica só na aplicação (opção 2). A opção 1 deixa o suporte sem ferramenta e empurra a investigação para fora do controle (cópias de banco, prints).

## Consequências

- Nenhum CPF nem salário do `hr-fake` chega ao Jaeger, em nenhum ambiente.
- Em `production` o suporte vê o caminho (que etapa, que documentos, que origem, quantos tokens, se o guard bloqueou), mas não o conteúdo. Para investigar o conteúdo, reproduz em `development`.
- A redação é por padrão: um dado pessoal num formato novo (RG, conta bancária) não é coberto até ganhar uma regra no Collector. O DPO revisa as regras.
- O Collector é um serviço a mais no caminho. Se ele cair, os traces se perdem, mas a aplicação continua respondendo (a exportação é assíncrona). A porta 4318 fica exposta no host só para a suíte provar a redação.
- Trocar de backend (Langfuse, outro) é mudar o exportador no Collector, sem tocar na aplicação.

## Evidência

- `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-captura-de-conteudo-por-ambiente`, `inc06-collector-redige-cpf-e-salario` (span sintético com CPF e salário enviado ao Collector chega redigido) e `obs-spans-por-etapa`.

```
docker compose config | grep -A2 otel-collector:
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

Em `development`, o bloco do colaborador aparece no trace como `CPF: [CPF REDIGIDO]\nSalário: [SALÁRIO REDIGIDO]\nSaldo de férias disponível: 5 dias.`
