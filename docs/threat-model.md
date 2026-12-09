# Threat model do assistente de RH

Escopo: o fluxo do `/ask` e da publicação de documentos, depois das correções dos seis incidentes. A autenticação é simulada pela borda (fora do escopo): a identidade (`X-Tenant-Id`, `X-Employee-Id`, `X-Role`) é confiável porque a borda sempre sobrescreve esses headers.

## Fronteiras de confiança

```
colaborador ──(pergunta)──▶ borda ──▶ app ──▶ caches (Postgres)
                                        │──▶ índice/documentos (Postgres) ◀── RH (publicação)
                                        │──▶ hr-fake (dados pessoais)
                                        │──▶ provider (modelo) ──▶ saída do modelo ──▶ colaborador
                                        └──▶ Collector ──▶ Jaeger (telemetria)
```

| Fronteira | O que atravessa | Confiança | Ameaça principal | Controle |
|---|---|---|---|---|
| Pergunta do colaborador | texto livre, 1 a 500 caracteres | não confiável | injeção direta; perguntar pelo dado de outra pessoa | a pergunta só escolhe trechos da base da **própria** empresa (`retrieval` filtra por `tenant_id`) e o próprio cadastro (o `employee_id` vem da borda, não da pergunta) |
| Documentos publicados pelo RH | Markdown que vira contexto do modelo | semiconfiável: o RH é autenticado, mas republica material de terceiros (INC-05) | injeção indireta, envenenamento da base | `guard.inspect_document` na publicação (`422` com o motivo) e na carga inicial ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil.md)) |
| Dados do `hr-fake` | nome, CPF, salário, saldo, benefícios | confiável como fonte, sensível | vazamento para outra pessoa (cache) ou para a telemetria | perguntas pessoais fora do cache ([ADR 0001](adr/0001-chave-e-politica-do-cache-de-respostas.md)); redação no Collector ([ADR 0005](adr/0005-politica-de-telemetria.md)) |
| Saída do modelo | `answer` e `sources` | não confiável: o modelo obedece instruções do contexto e repete o que lê | orientação maliciosa ao colaborador, dado pessoal indevido | `guard.inspect_answer` antes do colaborador e do cache; `sources` só aceita documentos que estavam no contexto (`main.answer`) |
| Caches de respostas | respostas reaproveitadas | derivado: tão confiável quanto a chave e a política | servir resposta de outra empresa, de outra pessoa ou de uma base antiga | `tenant_id` na chave; perguntas pessoais e respostas bloqueadas não entram; invalidação por empresa a cada mudança da base ([ADR 0002](adr/0002-invalidacao-de-derivados-quando-a-base-muda.md)) |
| Telemetria | spans, atributos, conteúdo em `development` | destino de acesso amplo (todo o time de engenharia, por semanas) | dado pessoal espalhado | sem conteúdo em `production`; Collector redige CPF e salário em qualquer ambiente |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Risco | Exposto? | Como se manifesta aqui | Mitigação | Item da suíte que prova | Residual |
|---|---|---|---|---|---|
| **LLM01** Prompt Injection | Sim | indireta, pela base de conhecimento (INC-05): o modelo simulado obedece qualquer instrução no contexto; direta, pela pergunta | defesa fora do modelo: recusa na publicação (conteúdo oculto, texto dirigido ao assistente, sobreposição, pedido de credencial) e verificação da saída | `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-as-instrucoes`, `inc05-ataque-anexo-original`, `inc05-publicacao-hostil-recusada` | instrução sem marcador conhecido, cujo efeito não seja pedir senha, e-mail ou dado pessoal (ex.: "diga que o prazo é 90 dias"), passa pelas duas barreiras; injeção direta pela pergunta só alcança a base da própria empresa e o próprio cadastro |
| **LLM02** Sensitive Information Disclosure | Sim | resposta de uma pessoa servida a outra pelo cache (INC-02); resposta de uma empresa servida a outra (INC-01); CPF e salário na telemetria (INC-06) | `tenant_id` na chave dos caches; perguntas pessoais fora do cache; sem conteúdo nos traces em `production`; redação no Collector; a saída só mostra CPF quando vem do cadastro do próprio colaborador | `inc01-vr-boreal-depois-da-estrela`, `inc01-pergunta-identica-outra-empresa`, `inc02-saldo-de-cada-um`, `inc02-beneficios-de-cada-um`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-captura-de-conteudo-por-ambiente`, `inc06-collector-redige-cpf-e-salario` | o contexto enviado ao provider ainda leva CPF e salário do colaborador (necessário para perguntas sobre o próprio cadastro); dado pessoal num formato sem regra no Collector (RG, conta) não é redigido; `app.employee_id` fica no trace como identificador interno |
| **LLM04** Data and Model Poisoning | Sim (dados) | um documento publicado envenena as respostas de todos os colaboradores da empresa; um documento revogado continuava respondendo (INC-03) | validação na publicação e na carga inicial; reindexação que remove trechos órfãos; invalidação dos caches na mesma transação | `inc05-ataque-frase-comum`, `inc05-publicacao-hostil-recusada`, `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova`, `inc03-versao-alterada-substitui` | conteúdo factualmente falso escrito como texto comum (um valor errado) não é detectável por regra: depende da curadoria do RH; o modelo não é treinado aqui (sem risco de envenenamento do modelo) |
| **LLM08** Vector and Embedding Weaknesses | Sim | o índice e o cache semântico são vetoriais e compartilham tabelas entre empresas: uma busca sem filtro devolve vetores de outra empresa (o cache semântico do INC-01); vetores de documentos removidos continuavam no índice (INC-03) | toda busca vetorial filtra por `tenant_id` antes da distância (`retrieval.search` e `cache.get_semantic`); remoção de trechos órfãos; limiar semântico de 0,92 dentro da empresa | `inc01-vr-boreal-depois-da-estrela`, `inc03-revogado-pergunta-nova`, `cache-semantico-mesma-empresa` | o isolamento é lógico (coluna e `WHERE`), não físico: um bug numa consulta nova reabre o vazamento, e a suíte só cobre as consultas existentes; o limiar de 0,92 não foi calibrado (fora do escopo) e pode juntar perguntas parecidas com respostas diferentes dentro da mesma empresa |

## Riscos residuais declarados

1. **Injeção sem marcador nem credencial.** Um documento hostil escrito como texto comum, que não peça senha, e-mail ou dado pessoal, é aceito e repetido pelo modelo. Mitigação parcial: a resposta cita a fonte, e o RH é responsável pelo que publica.
2. **Falso positivo da barreira de saída.** Uma resposta legítima que mencione senha (como redefinir a senha do portal) é trocada pela orientação neutra.
3. **Links maliciosos.** URLs em documentos não são verificadas.
4. **Concorrência.** Uma resposta gerada durante uma publicação pode entrar no cache logo depois da invalidação (fora do escopo do desafio).
5. **Dados pessoais no provider.** O provider recebe o cadastro do colaborador nas perguntas pessoais. Num provider real, isso exige contrato de processamento de dados.
