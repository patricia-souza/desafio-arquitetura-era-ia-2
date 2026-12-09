# 0002. Invalidar tudo o que é derivado da base quando ela muda

- Status: aceita
- Data: 2026-12-09
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

Depois que o RH removeu o `auxilio-academia`, o assistente continuou oferecendo os R$ 80,00 por dois caminhos:

1. pelo **índice**: `reindex` só percorria os documentos que existem. Um documento removido não aparece nessa lista, então os trechos dele ficavam em `chunks` e o modelo continuava citando o documento para perguntas novas (`origin: model`);
2. pelos **caches de respostas**: a pergunta já feita vinha de `exact_cache`. O mesmo vale para uma versão alterada: depois de publicar o home office de R$ 200,00, a pergunta repetida recebia os R$ 150,00 do cache.

O índice e os caches são estado derivado da base de documentos, e os dois desatualizavam juntos. Isso cruza componentes: publicação, indexação e cache.

## Opções consideradas

1. Corrigir só a reindexação (apagar os trechos órfãos).
2. Reindexação completa e, no cache, apagar as entradas cujas `sources` citam o documento alterado ou removido.
3. Reindexação completa e, a cada mudança efetiva da base de uma empresa, apagar todas as respostas guardadas dela, na mesma transação.
4. Versão da base na chave do cache (um contador por empresa), sem apagar nada.

## Decisão

Opção 3, em `knowledge.reindex` (`app/assistant/knowledge.py`), o único caminho pelo qual a base muda (publicação, remoção e carga inicial):

- documentos sem mudança de hash continuam pulados (idempotência);
- um documento alterado tem todos os trechos trocados;
- trechos de documentos que não existem mais são apagados (`DELETE FROM chunks ... WHERE NOT EXISTS (SELECT 1 FROM documents ...)`);
- se algo mudou, `cache.invalidate_tenant` apaga as respostas da empresa em `answer_cache` e `semantic_cache`, **na mesma transação** que troca os trechos. Não existe um instante em que o índice é novo e o cache é velho.

A opção 1 resolve metade do incidente. A opção 2 parece mais precisa, mas erra: um documento novo ou alterado também muda respostas que não o citavam. Um "Não encontrei" guardado antes da publicação, ou uma resposta tirada de outro documento que agora perde para o trecho novo, continuaria sendo servida. A opção 4 é equivalente, mas deixa lixo no banco e esconde a invalidação. Com a opção 3 a resposta do `POST`/`DELETE` mostra quantas entradas foram apagadas (`invalidated_cache_entries`).

## Consequências

- Nenhuma resposta derivada de uma versão anterior da base é servida, seja a pergunta nova ou já feita.
- Depois de cada publicação ou remoção, o cache da empresa esfria: as próximas perguntas vão ao modelo. Publicações são raras (algumas por mês, pelo painel do RH), e a outra empresa não é afetada.
- Uma publicação idêntica à versão atual (mesmo hash) não invalida nada.
- Fica fora: uma requisição em andamento durante a publicação pode gravar uma resposta da base antiga logo depois da invalidação (concorrência está fora do escopo do desafio).

## Evidência

- `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova`, `inc03-versao-alterada-substitui`.

```
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":[...],"removed":["auxilio-academia"],"invalidated_cache_entries":4}}
ask tok-carlos "Qual o valor do auxílio academia?"   # "Não encontrei essa informação...", origin model
```
