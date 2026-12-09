# INC-02: saldo de férias de outra pessoa

Relato: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-ana    "Quantos dias de férias eu tenho?"
```

## Observado

```
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}        # Ana: certo
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}  # Carlos: o saldo da Ana (o dele é 7)
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}  # Ana depois do PATCH: o valor antigo (5)
```

O `hr-fake` devolve 7 para o Carlos e 5 para a Ana depois do PATCH, mas nenhuma das duas perguntas chega a ele: as duas vêm do cache exato. O mesmo vale para `Quais benefícios eu tenho ativos?`: a Daniela recebe os benefícios do Bruno, com `auxílio home office`.

## Causa

`app/assistant/main.py`: a resposta é montada com os dados do colaborador e gravada nos dois caches como qualquer outra.

```python
employee = None
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)
cache.put_semantic(question, embedding, response)
```

Uma resposta que depende de quem perguntou (e do estado atual do `hr-fake`) é tratada como reaproveitável por qualquer pessoa, para sempre. Mesmo com o colaborador na chave, ela ficaria desatualizada quando o RH muda o saldo: a fonte de verdade é o `hr-fake`, não o cache.

## Correção

[ADR 0001: a chave e a política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md)

## Itens da suíte

- `inc02-saldo-de-cada-um`
- `inc02-saldo-atualizado-no-hr`
- `inc02-beneficios-de-cada-um`
