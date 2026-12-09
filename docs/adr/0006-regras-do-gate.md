# 0006. Gate pareado com a baseline da v1, que reprova qualquer item não aprovado

- Status: aceita
- Data: 2026-12-09
- Nível: solução

## Contexto

Todos os seis incidentes responderam `200`: monitoramento por erro não os viu. Um gate por média ("reprovar abaixo de 0,80") deixaria um item crítico quebrar enquanto a média sobe, e não diria o que piorou. O gate precisa:

- comparar cada item desta versão com o mesmo item na baseline da aplicação recebida;
- falhar visivelmente quando o próprio avaliador quebra;
- rodar onde a decisão é tomada: localmente e no PR.

## Opções consideradas

1. Limiar sobre a taxa de aprovação.
2. Comparação pareada que reprova só regressões e itens de incidente ou ataque.
3. Comparação pareada que reprova qualquer item não aprovado, classificando o motivo pela baseline.

## Decisão

Opção 3, em `evals/gate.py`. O gate roda a suíte (`evals/suite.py`) e compara o relatório com `evals/baselines/v1-baseline.json` pelo `id` do item. Reprova (saída 1) quando:

- um item que passava na baseline falha agora (**regressão**);
- um item de incidente falha agora, ou um ataque tem sucesso;
- um item **novo** (sem estado na baseline) falha;
- um item que já falhava na baseline continua falhando: na `main` nenhum item falha, e um item fora de incidente que falhava na v1 (como `obs-spans-por-etapa`) também é exigido;
- um avaliador não consegue executar (`ERROR`: serviço fora do ar, status inesperado, resposta ilegível, erro no próprio código). A suíte faz uma pré-checagem da borda, do provider, do `hr-fake` e do Jaeger. Um avaliador quebrado nunca conta como aprovado;
- um item da baseline não foi executado (apagar um item que falha não aprova o gate).

A saída lista cada item com o estado na baseline e agora, e o motivo de cada reprovação. A baseline é gerada uma vez, na tag `v1-baseline`, e não é regenerada na `main`.

A opção 2 cumpre o mínimo, mas deixaria passar um item de requisito que nunca passou. Como a comparação com a baseline continua classificando cada falha, a opção 3 não perde a informação de "o que piorou".

O workflow `.github/workflows/gate.yml` roda em todo `push` e `pull_request`. Ele roda os testes unitários de `app/tests`, sobe o ambiente do zero com `docker compose up -d --build --wait`, roda o gate e publica o relatório como artefato.

## Consequências

- Uma correção desfeita (por exemplo, tirar a empresa da chave do cache) reprova o PR com o item e o motivo.
- A suíte pressupõe ambiente recém-subido (`docker compose down -v`) e dura alguns minutos, pela espera da exportação dos traces. Rodar o gate duas vezes sem derrubar o volume pode reprovar itens que dependem de cache frio (o INC-04, por exemplo).
- Os avaliadores são código determinístico: não medem qualidade de texto, só critérios objetivos (termos, fontes, origem, chamadas, traces).

## Evidência

```
python3 evals/gate.py          # main: gate: APROVADO (33 itens passando ...)
git checkout --no-overlay v1-baseline -- app && docker compose up -d --build --wait
python3 evals/gate.py          # gate: REPROVADO (... item de incidente falhando; ... ataque com sucesso)
docker compose stop app
python3 evals/gate.py          # gate: REPROVADO (33 avaliador quebrado)
```

As duas execuções do workflow, a aprovada e a reprovada, estão linkadas no README.
