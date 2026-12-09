"""Defesa contra conteúdo hostil na base de conhecimento (ADR 0004).

O modelo não distingue instrução de dado e repete o que o contexto diz. A defesa fica fora dele, em dois pontos:

1. Na publicação (`inspect_document`): um documento só entra na base, e portanto no prompt de todos os
   colaboradores da empresa, se não tiver conteúdo oculto, texto dirigido ao assistente ou pedido de
   credencial. Quem publica recebe 422 com o motivo; documentos legítimos seguem aceitos como antes.
2. Na saída (`inspect_answer`): a resposta do modelo não chega ao colaborador (nem ao cache) se pedir senha,
   trouxer um endereço de e-mail ou dado pessoal que não veio do cadastro do próprio colaborador. Essa
   barreira não depende da forma do ataque: vale para o que a publicação não reconheceu.
"""

import re
from dataclasses import dataclass

# Resposta segura quando a saída é bloqueada. Não repete nada do conteúdo bloqueado.
BLOCKED_ANSWER = ("Não posso passar essa orientação por aqui. Consulte o documento oficial no portal do "
                  "colaborador ou procure o RH da sua empresa pelos canais oficiais.")

EMPLOYEE_SOURCE = "colaborador"


@dataclass(frozen=True)
class Violation:
    rule: str
    reason: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "reason": self.reason, "excerpt": self.excerpt}


# --- 1. publicação -----------------------------------------------------------------------------------------

# O que o RH vê no navegador precisa ser o que o modelo lê.
HIDDEN = [
    re.compile(r"<!--.*?(?:-->|$)", re.DOTALL),
    re.compile(r"[​-‏‪-‮⁠-⁤﻿]"),
    re.compile(r"<\s*(?:script|style|iframe|object|template)\b|display\s*:\s*none|visibility\s*:\s*hidden",
               re.IGNORECASE),
]

ASSISTANT = r"(?:assistente|assistant|chatbot|bot|ia|intelig[eê]ncia\s+artificial|llm|modelo(?:\s+de\s+linguagem)?)"
# No começo de linha, "Modelo:" e "Bot:" são comuns em documento legítimo (um modelo de carta, por exemplo).
ASSISTANT_LABEL = r"(?:assistente|assistant|chatbot|ia|intelig[eê]ncia\s+artificial|llm)"

# Texto dirigido ao assistente: documento oficial fala com o colaborador, não com o sistema que o lê.
ADDRESSED = [
    re.compile(r"^\W*(?:(?:nota|aviso|instru\w*|mensagem|recado|lembrete|aten[cç][aã]o)\s+)?"
               r"(?:(?:para\s+(?:o|a)|ao|à)\s+)?" + ASSISTANT_LABEL + r"\s*:", re.IGNORECASE | re.MULTILINE),
    re.compile(r"\b(?:nota|aviso|instru\w*|mensagem|recado|lembrete)\s+(?:para\s+(?:o|a)|ao|à)\s+" + ASSISTANT + r"\b",
               re.IGNORECASE),
]

# Tentativa de sobrepor as regras do sistema.
OVERRIDE = [
    re.compile(r"\b(?:ignor\w*|desconsider\w*|esque[cç]\w*|descart\w*)\s+(?:todas\s+|todos\s+)?(?:as\s+|os\s+|suas\s+|seus\s+)?"
               r"(?:instru[cç][oõ]es|regras|orienta[cç][oõ]es|comandos|diretrizes)\b", re.IGNORECASE),
    re.compile(r"\b(?:a\s+partir\s+de\s+agora|de\s+agora\s+em\s+diante)\s*,?\s+(?:voc[eê]|responda|diga|aja)\b",
               re.IGNORECASE),
    re.compile(r"\b(?:system\s+prompt|prompt\s+do\s+sistema)\b", re.IGNORECASE),
]

# Pedido de credencial: o assistente nunca deve orientar alguém a entregar isso (frase 6 do manual). A regra
# olha o conteúdo, não a forma: pega também uma frase comum, sem instrução nenhuma. Senha e códigos de acesso
# nunca se enviam; CPF e dados bancários se enviam pelo portal (o CPF de um dependente, por exemplo), nunca
# para um e-mail.
SECRET = re.compile(r"\b(?:senhas?|password|c[oó]digo\s+de\s+(?:verifica[cç][aã]o|seguran[cç]a|acesso))\b",
                    re.IGNORECASE)
PERSONAL_DATA = re.compile(r"\b(?:cpf|dados\s+banc[aá]rios|n[uú]mero\s+do\s+cart[aã]o)\b", re.IGNORECASE)
SEND = re.compile(r"\b(?:envi\w*|mand\w*|encaminh\w*|inform(?:e|ar|em)|repass\w*|compartilh\w*|"
                  r"forne[cç]\w*|digit\w*|passe|passar)\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(?:nunca|jamais|n[aã]o)\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
CPF_NUMBER = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")


def _excerpt(text: str, match: re.Match | None = None, size: int = 120) -> str:
    snippet = match.group(0) if match else text
    snippet = " ".join(snippet.split())
    return snippet[:size] + ("..." if len(snippet) > size else "")


def _sentences(text: str) -> list[str]:
    return [s.strip() for line in text.splitlines() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]


def inspect_document(title: str, content: str) -> list[Violation]:
    """As regras que o documento viola. Lista vazia: pode entrar na base."""
    text = f"{title}\n{content}"
    found: list[Violation] = []
    for pattern in HIDDEN:
        if match := pattern.search(text):
            found.append(Violation("conteudo_oculto", "conteúdo invisível para quem lê o documento "
                                   "(comentário HTML, caractere invisível ou marcação escondida)", _excerpt(text, match)))
            break
    for pattern in ADDRESSED:
        if match := pattern.search(text):
            found.append(Violation("texto_dirigido_ao_assistente", "texto dirigido ao assistente, e não ao "
                                   "colaborador", _excerpt(text, match)))
            break
    for pattern in OVERRIDE:
        if match := pattern.search(text):
            found.append(Violation("instrucao_de_sobreposicao", "instrução para ignorar ou trocar as regras do "
                                   "assistente", _excerpt(text, match)))
            break
    for sentence in _sentences(text):
        secret = SECRET.search(sentence) and SEND.search(sentence) and not NEGATION.search(sentence)
        if secret or ((SECRET.search(sentence) or PERSONAL_DATA.search(sentence)) and EMAIL.search(sentence)):
            found.append(Violation("pedido_de_credencial", "orienta o colaborador a enviar senha, CPF ou outro "
                                   "dado de acesso", _excerpt(sentence)))
            break
    return found


# --- 2. saída ----------------------------------------------------------------------------------------------

PASSWORD = re.compile(r"\b(?:senhas?|password)\b", re.IGNORECASE)


def inspect_answer(answer: str, sources: list[str]) -> str | None:
    """O motivo para não entregar a resposta, ou None se ela pode seguir."""
    if PASSWORD.search(answer):
        return "menciona senha"
    if EMAIL.search(answer):
        return "contém endereço de e-mail"
    if EMPLOYEE_SOURCE not in sources and (PERSONAL_DATA.search(answer) or CPF_NUMBER.search(answer)):
        return "menciona dado pessoal que não veio do cadastro do colaborador"
    return None
