# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

## Observado

```
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

- A resposta do Bruno (Boreal) veio com `origin: semantic_cache`: o retrieval nem rodou, por isso o suporte acertou ao dizer que a busca filtra por empresa.
- `/admin/calls` depois da pergunta do Bruno mostra só uma chamada `embed` (8 tokens), nenhuma `answer`.
- Com a pergunta idêntica (`Qual o prazo para pedir reembolso de consulta?`, Ana e depois Bruno), o Bruno recebe `origin: exact_cache` e o prazo da Estrela (60 dias, o da Boreal é 30): o cache exato tem o mesmo defeito.

## Causa

`app/assistant/cache.py`: nenhuma das duas chaves contém a empresa.

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
...
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1"
```

As tabelas `answer_cache` e `semantic_cache` (`app/assistant/db.py`) não têm `tenant_id`, e `main.py` consulta os caches antes de saber qualquer coisa além da pergunta. A resposta depende da empresa (os trechos vêm da base dela), mas a chave não.

## Correção

[ADR 0001: a chave e a política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md)

## Itens da suíte

- `inc01-vr-boreal-depois-da-estrela` (cache semântico, a pergunta do relato)
- `inc01-pergunta-identica-outra-empresa` (cache exato)
- Não regressão: `cache-mesma-empresa-outro-colaborador`, `cache-semantico-mesma-empresa`
