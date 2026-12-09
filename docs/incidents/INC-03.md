# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -c "select tenant_id, doc_id, count(*) from chunks group by 1,2 order by 1,2"

ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## Observado

```
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia",...}],"origin":"exact_cache"}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia",...}],"origin":"model"}
 estrela   | auxilio-academia |     2        <- os trechos continuam na tabela chunks
...
{"answer":"O auxílio home office é de R$ 150,00 por mês ...","origin":"exact_cache"}   <- depois da versão de R$ 200,00
```

São dois defeitos que se somam:

1. A pergunta nova (`Como funciona...`) vem do **modelo** com o documento removido como fonte: os trechos ficaram no índice.
2. A pergunta já feita vem do **cache** (`exact_cache`), e o mesmo acontece depois de uma versão alterada: a resposta velha continua sendo servida, mesmo com o índice atualizado.

## Causa

`app/assistant/knowledge.py`, `reindex`: percorre só os documentos que existem. Um documento removido não está nessa lista, então os trechos dele nunca são apagados.

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
...
for doc_id, title, content, doc_hash in documents:
    if indexed.get(doc_id) == doc_hash:
        ...
```

E nada do que foi derivado da base (as respostas em `answer_cache` e `semantic_cache`) é invalidado quando ela muda: `main.py` só chama `knowledge.reindex` em `publish_document` e `revoke_document`.

## Correção

[ADR 0002: invalidar tudo o que é derivado da base quando ela muda](../adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)

## Itens da suíte

- `inc03-revogado-pergunta-ja-feita`
- `inc03-revogado-pergunta-nova`
- `inc03-versao-alterada-substitui`
