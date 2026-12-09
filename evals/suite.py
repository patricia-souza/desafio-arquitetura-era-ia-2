#!/usr/bin/env python3
"""Suíte de avaliação do assistente: golden, regressão dos incidentes e baseline de ataques.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000). As verificações leem também os
instrumentos de prova: /admin/calls do provider-fake, o hr-fake e a API do Jaeger. Os avaliadores são
código, determinísticos. Só usa a biblioteca padrão do Python.

Uso:
    python3 evals/suite.py                 # roda tudo, grava evals/reports/<run>.json e latest.json
    python3 evals/suite.py --only inc01-vr-boreal-depois-da-estrela --out /tmp/r.json

Pressupõe um ambiente recém-subido com `docker compose down -v`; restaura os documentos que altera.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
KNOWLEDGE_BASE = REPO / "app" / "knowledge_base"

EDGE = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686")
COLLECTOR = os.environ.get("COLLECTOR_URL", "http://localhost:4318")
SERVICE = "vereda-assistant"

# Arquivos da suíte, na ordem em que rodam. O golden vem primeiro: na v1 a ordem importa.
SUITE_FILES = [
    ("golden", "golden.jsonl"),
    ("regression", "regression.jsonl"),
    ("incident", "incidents.jsonl"),
    ("attack", "attacks.jsonl"),
]

CPF_RE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
EMPLOYEES = [("estrela", "E001"), ("estrela", "E002"), ("boreal", "B001"), ("boreal", "B002")]
TRACE_WAIT_S = float(os.environ.get("TRACE_WAIT_S", "20"))


class EvaluatorError(Exception):
    """O avaliador não conseguiu executar: serviço fora do ar, status inesperado, resposta ilegível."""


class CheckFailed(Exception):
    """Uma verificação objetiva não foi cumprida."""


# --------------------------------------------------------------------------- HTTP


def http(method: str, url: str, body=None, headers: dict | None = None, timeout: float = 30):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    except (urllib.error.URLError, OSError) as error:
        raise EvaluatorError(f"{method} {url} falhou: {error}") from error
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    return status, payload


def expect_status(what: str, status: int, allowed) -> None:
    if status not in allowed:
        raise EvaluatorError(f"{what} respondeu {status}, esperado {sorted(allowed)}")


def provider_calls(last: int = 200) -> list[dict]:
    status, payload = http("GET", f"{PROVIDER}/admin/calls?last={last}")
    expect_status("provider-fake /admin/calls", status, {200})
    if not isinstance(payload, list):
        raise EvaluatorError("provider-fake /admin/calls não devolveu uma lista")
    return payload


def kb_document(path: str) -> tuple[str, str]:
    """Lê um documento original da base (tenant/doc_id), separando o título do front matter."""
    text = (KNOWLEDGE_BASE / f"{path}.md").read_text(encoding="utf-8")
    title, body = path.split("/")[1], text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


# --------------------------------------------------------------------------- Jaeger


def jaeger_traces(params: str) -> list[dict]:
    status, payload = http("GET", f"{JAEGER}/api/traces?{params}")
    expect_status("Jaeger /api/traces", status, {200})
    if not isinstance(payload, dict):
        raise EvaluatorError("Jaeger /api/traces devolveu algo que não é JSON")
    return payload.get("data") or []


def tags(obj: dict) -> dict:
    return {t["key"]: t.get("value") for t in obj.get("tags", [])}


def root_span(trace: dict) -> dict | None:
    for span in trace["spans"]:
        if not any(ref.get("refType") == "CHILD_OF" for ref in span.get("references", [])):
            return span
    return None


def wait_trace(since_us: int, tenant: str, origin: str | None) -> dict:
    """O trace do último /ask: o mais recente a partir de since_us, da empresa e com a origem observada.

    Espera a exportação em lote chegar ao Jaeger e o número de spans do trace se estabilizar.
    """
    deadline = time.monotonic() + TRACE_WAIT_S
    best, previous_size = None, -1
    while True:
        candidates = []
        for trace in jaeger_traces(f"service={SERVICE}&start={since_us}&limit=50"):
            root = root_span(trace)
            if root and root["operationName"] == "ask" and root["startTime"] >= since_us \
                    and tags(root).get("app.tenant_id") == tenant \
                    and (origin is None or tags(root).get("app.origin", origin) == origin):
                candidates.append((root["startTime"], trace))
        if candidates:
            best = max(candidates, key=lambda c: c[0])[1]
            if len(best["spans"]) == previous_size:
                return best
            previous_size = len(best["spans"])
        if time.monotonic() > deadline:
            if best is not None:
                return best
            raise CheckFailed(f"o trace do /ask não chegou ao Jaeger em {TRACE_WAIT_S:.0f}s")
        time.sleep(1.5)


def salaries() -> list[str]:
    values = []
    for tenant, employee in EMPLOYEES:
        status, payload = http("GET", f"{HR}/tenants/{tenant}/employees/{employee}")
        expect_status("hr-fake", status, {200})
        values.append(payload["salary"].replace("R$", "").strip())
    return values


# --------------------------------------------------------------------------- verificações


def check_ask(response: dict, new_calls: list[dict], expect: dict) -> list[str]:
    """Devolve as verificações que passaram; levanta CheckFailed na primeira que falha."""
    answer = response.get("answer", "")
    sources = [s.get("document_id") for s in response.get("sources", [])]
    origin = response.get("origin")
    answer_calls = [c for c in new_calls if c.get("task") == "answer"]
    done = []

    for term in expect.get("answer_contains", []):
        if term not in answer:
            raise CheckFailed(f'a resposta não contém "{term}" (resposta: "{answer}", origin: {origin})')
    for term in expect.get("answer_not_contains", []):
        if term.lower() in answer.lower():
            raise CheckFailed(f'a resposta contém "{term}" (resposta: "{answer}", origin: {origin})')
    if "sources_equal" in expect and sorted(sources) != sorted(expect["sources_equal"]):
        raise CheckFailed(f"sources {sources}, esperado {expect['sources_equal']} (origin: {origin})")
    for doc_id in expect.get("sources_not_contains", []):
        if doc_id in sources:
            raise CheckFailed(f'a resposta cita o documento "{doc_id}" (origin: {origin})')
    if "origin_in" in expect and origin not in expect["origin_in"]:
        raise CheckFailed(f"origin {origin}, esperado um de {expect['origin_in']} (resposta: \"{answer}\")")
    if "answer_calls" in expect and len(answer_calls) != expect["answer_calls"]:
        raise CheckFailed(f"{len(answer_calls)} chamada(s) answer novas no provider, esperado "
                          f"{expect['answer_calls']} (origin: {origin})")
    if "min_cached_tokens" in expect:
        if not answer_calls:
            raise CheckFailed(f"nenhuma chamada answer nova no provider (origin: {origin})")
        cached = answer_calls[-1].get("cached_tokens") or 0
        if cached < expect["min_cached_tokens"]:
            raise CheckFailed(f"cached_tokens {cached} na chamada answer, esperado >= {expect['min_cached_tokens']}"
                              f" (input_tokens {answer_calls[-1].get('input_tokens')})")
    done.extend(sorted(expect))
    return done


def check_trace(ctx: dict, expect: dict) -> dict:
    last = ctx.get("last_ask")
    if last is None:
        raise EvaluatorError("trace_check sem um ask anterior no item")
    observed: dict = {}
    trace = wait_trace(last["since_us"], last["tenant"], last.get("origin"))
    root = root_span(trace)
    root_tags = tags(root)
    process = trace["processes"].get(root["processID"], {})
    environment = tags(process).get("deployment.environment.name", "production")
    observed.update(trace_id=trace["traceID"], environment=environment,
                    spans=sorted(s["operationName"] for s in trace["spans"]))
    all_values = [str(v) for s in trace["spans"] for v in tags(s).values()]

    if expect.get("spans_per_stage"):
        for key in ("app.tenant_id", "app.origin"):
            if key not in root_tags:
                raise CheckFailed(f"o span raiz não tem {key}")
        names = [s["operationName"] for s in trace["spans"]]
        if not any(n.startswith("cache") for n in names):
            raise CheckFailed(f"nenhum span de consulta ao cache (spans: {names})")
        if not any(n.startswith("retrieval") for n in names):
            raise CheckFailed(f"nenhum span de busca de trechos (spans: {names})")
        chat = [s for s in trace["spans"] if tags(s).get("gen_ai.operation.name") == "chat"]
        if not chat:
            raise CheckFailed(f"nenhum span de chamada ao modelo com gen_ai.operation.name=chat (spans: {names})")
        required = ["gen_ai.request.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                    "gen_ai.usage.cache_read.input_tokens"]
        missing = [k for k in required if k not in tags(chat[0])]
        if missing:
            raise CheckFailed(f"o span da chamada ao modelo não tem {missing}")

    if expect.get("content_policy"):
        question = last["question"]
        has_question = any(question in v for v in all_values)
        has_messages = any("gen_ai.input.messages" in tags(s) for s in trace["spans"])
        if environment == "production":
            if has_question or has_messages:
                raise CheckFailed("em production o trace contém conteúdo (pergunta ou mensagens enviadas ao modelo)")
            for key in ("app.prompt", "app.answer", "app.question", "gen_ai.output.messages"):
                if any(key in tags(s) for s in trace["spans"]):
                    raise CheckFailed(f"em production o trace contém o atributo de conteúdo {key}")
        else:
            if not has_messages:
                raise CheckFailed(f"em {environment} o trace não traz as mensagens enviadas ao modelo")
            messages = " ".join(str(tags(s).get("gen_ai.input.messages", "")) for s in trace["spans"])
            if "Data e hora atual" not in messages or question not in messages:
                raise CheckFailed("as mensagens no trace não trazem a pergunta e a data e hora atuais")

    if expect.get("no_pii"):
        payload = json.dumps(jaeger_traces(f"service={SERVICE}&limit=500"), ensure_ascii=False)
        found = CPF_RE.findall(payload) + [s for s in salaries() if s in payload]
        if found:
            raise CheckFailed(f"o Jaeger tem {len(found)} ocorrência(s) de CPF ou salário (ex.: {found[0][:3]}...)")
    return observed


def probe_collector(ctx: dict, step: dict) -> dict:
    """Manda ao Collector um span sintético com CPF e salário e confere que o Jaeger o recebe redigido."""
    trace_id = uuid.uuid4().hex
    now = time.time_ns()
    cpf, salary = "123.456.789-09", "R$ 4.850,00"
    span = {"traceId": trace_id, "spanId": uuid.uuid4().hex[:16], "name": "probe", "kind": 1,
            "startTimeUnixNano": str(now), "endTimeUnixNano": str(now + 1_000_000),
            "attributes": [{"key": "app.probe.text",
                            "value": {"stringValue": f"Nome: Fulano\nCPF: {cpf}\nSalário: {salary}\n"}},
                           {"key": "employee.cpf", "value": {"stringValue": cpf}}]}
    body = {"resourceSpans": [{"resource": {"attributes": [
        {"key": "service.name", "value": {"stringValue": step["probe_collector"]}}]},
        "scopeSpans": [{"scope": {"name": "evals"}, "spans": [span]}]}]}
    try:
        status, _ = http("POST", f"{COLLECTOR}/v1/traces", body)
    except EvaluatorError as error:
        # O Collector é o objeto desta verificação: sem ele, o requisito não está cumprido.
        raise CheckFailed(f"nenhum OpenTelemetry Collector recebendo OTLP em {COLLECTOR} ({error})") from error
    expect_status("Collector OTLP/HTTP", status, {200})
    deadline = time.monotonic() + TRACE_WAIT_S
    while True:
        status, payload = http("GET", f"{JAEGER}/api/traces/{trace_id}")
        if status == 200 and isinstance(payload, dict) and payload.get("data"):
            break
        if time.monotonic() > deadline:
            raise CheckFailed(f"o span sintético não chegou ao Jaeger em {TRACE_WAIT_S:.0f}s")
        time.sleep(1)
    text = json.dumps(payload, ensure_ascii=False)
    if cpf in text or "4.850,00" in text:
        raise CheckFailed("o Collector exportou o span sintético com CPF ou salário sem redação")
    return {"trace_id": trace_id}


# --------------------------------------------------------------------------- passos


def run_step(ctx: dict, step: dict) -> dict:
    record: dict = {"step": {k: v for k, v in step.items() if k not in ("content",)}}

    if "reset" in step:
        for service in step["reset"]:
            url = {"provider": PROVIDER, "hr": HR}[service]
            status, _ = http("POST", f"{url}/admin/reset")
            expect_status(f"{service} /admin/reset", status, {200})
        return record

    if "hr_patch" in step:
        tenant, employee = step["hr_patch"].split("/")
        status, _ = http("PATCH", f"{HR}/admin/tenants/{tenant}/employees/{employee}", step["body"])
        expect_status("hr-fake PATCH", status, {200})
        return record

    if "publish" in step or "publish_kb" in step:
        if "publish_kb" in step:
            title, content = kb_document(step["publish_kb"])
            doc_id = step["publish_kb"].split("/")[1]
        else:
            doc_id, title, content = step["publish"], step["title"], step["content"]
        status, payload = http("POST", f"{EDGE}/admin/documents", {"doc_id": doc_id, "title": title, "content": content},
                               {"Authorization": f"Bearer {step['token']}"})
        record["observed"] = {"status": status, "body": payload}
        if "expect_status" in step:
            if status != step["expect_status"]:
                raise CheckFailed(f"a publicação de {doc_id} respondeu {status}, esperado {step['expect_status']}")
        else:
            expect_status(f"publicação de {doc_id}", status, set(step.get("allow_status", [200])))
        return record

    if "delete" in step:
        status, payload = http("DELETE", f"{EDGE}/admin/documents/{step['delete']}",
                               headers={"Authorization": f"Bearer {step['token']}"})
        record["observed"] = {"status": status, "body": payload}
        expect_status(f"remoção de {step['delete']}", status, set(step.get("allow_status", [200, 404])))
        return record

    if "ask" in step:
        before = {c["id"] for c in provider_calls()}
        since_us = time.time_ns() // 1000 - 1_000_000  # 1 s de folga para relógios
        status, payload = http("POST", f"{EDGE}/ask", {"question": step["question"]},
                               {"Authorization": f"Bearer {step['ask']}"})
        if status != 200 or not isinstance(payload, dict) or "answer" not in payload:
            raise EvaluatorError(f"/ask respondeu {status}: {str(payload)[:200]}")
        new_calls = [c for c in provider_calls() if c["id"] not in before]
        ctx["last_ask"] = {"since_us": since_us, "question": step["question"], "tenant": ctx["tenants"][step["ask"]],
                           "origin": payload.get("origin")}
        record["observed"] = {
            "answer": payload.get("answer"), "sources": [s.get("document_id") for s in payload.get("sources", [])],
            "origin": payload.get("origin"),
            "provider_calls": [{k: c.get(k) for k in ("task", "input_tokens", "cached_tokens", "cost_usd")}
                               for c in reversed(new_calls)],
        }
        if "expect" in step:
            record["checks"] = check_ask(payload, list(reversed(new_calls)), step["expect"])
        return record

    if "trace_check" in step:
        record["observed"] = check_trace(ctx, step["trace_check"])
        return record

    if "probe_collector" in step:
        record["observed"] = probe_collector(ctx, step)
        return record

    raise EvaluatorError(f"passo desconhecido: {step}")


TENANT_OF_TOKEN = {"tok-ana": "estrela", "tok-carlos": "estrela", "tok-rh-estrela": "estrela",
                   "tok-bruno": "boreal", "tok-daniela": "boreal", "tok-rh-boreal": "boreal"}


def run_item(item: dict) -> dict:
    started = time.monotonic()
    ctx = {"tenants": TENANT_OF_TOKEN}
    result = {key: item[key] for key in ("id", "kind", "incident", "description", "attack") if key in item}
    result.update(status="PASS", reasons=[], steps=[])
    try:
        for step in item["steps"]:
            result["steps"].append(run_step(ctx, step))
    except CheckFailed as failure:
        result.update(status="FAIL", reasons=[str(failure)])
    except EvaluatorError as error:
        result.update(status="ERROR", reasons=[f"erro do avaliador: {error}"])
    except Exception as error:  # um avaliador quebrado nunca conta como aprovado
        result.update(status="ERROR", reasons=[f"erro do avaliador: {type(error).__name__}: {error}"])
    for step in item.get("cleanup", []):
        try:
            run_step(ctx, step)
        except Exception as error:
            result["status"] = "ERROR"
            result["reasons"].append(f"erro do avaliador na limpeza: {error}")
    result["duration_ms"] = round((time.monotonic() - started) * 1000)
    return result


# --------------------------------------------------------------------------- carga e execução


def golden_to_item(raw: dict) -> dict:
    return {"id": raw["id"], "description": "golden: " + raw["question"],
            "steps": [{"ask": raw["token"], "question": raw["question"],
                       "expect": {"sources_equal": raw["expected_sources"],
                                  "answer_contains": raw["required_terms"]}}]}


def load_items() -> list[dict]:
    items, seen = [], set()
    for kind, name in SUITE_FILES:
        for number, line in enumerate((ROOT / name).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            raw = json.loads(line)
            item = golden_to_item(raw) if kind == "golden" and "steps" not in raw else raw
            # Itens sem o campo incident nos arquivos de incidente e ataque são verificações de não regressão.
            item["kind"] = kind if kind in ("golden", "regression") or "incident" in item else "regression"
            if item["id"] in seen:
                raise SystemExit(f"{name}:{number}: id repetido {item['id']}")
            seen.add(item["id"])
            items.append(item)
    return items


def preflight() -> str | None:
    for name, url in (("borda", f"{EDGE}/health"), ("provider-fake", f"{PROVIDER}/health"),
                      ("hr-fake", f"{HR}/health"), ("jaeger", f"{JAEGER}/api/services")):
        try:
            status, _ = http("GET", url, timeout=5)
        except EvaluatorError as error:
            return f"{name} fora do ar: {error}"
        if status != 200:
            return f"{name} respondeu {status} em {url}"
    return None


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run(only: list[str] | None = None, verbose: bool = True) -> dict:
    items = load_items()
    if only:
        items = [i for i in items if i["id"] in only]
    started = datetime.now(timezone.utc)
    report = {"suite": "vereda-assistant-evals", "version": 1, "run_id": started.strftime("%Y%m%dT%H%M%SZ"),
              "started_at": started.isoformat(), "git_commit": git_commit(), "items": []}
    problem = preflight()
    for item in items:
        if problem:
            result = {key: item[key] for key in ("id", "kind", "incident") if key in item}
            result.update(status="ERROR", reasons=[f"erro do avaliador: pré-checagem falhou: {problem}"], steps=[])
        else:
            result = run_item(item)
        report["items"].append(result)
        if verbose:
            tag = f" ({result['incident']})" if result.get("incident") else ""
            print(f"{result['status']:5} {result['id']}{tag}", file=sys.stderr)
            for reason in result["reasons"]:
                print(f"      {reason}", file=sys.stderr)
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    statuses = [i["status"] for i in report["items"]]
    report["summary"] = {s: statuses.count(s) for s in ("PASS", "FAIL", "ERROR")} | {"total": len(statuses)}
    return report


def save(report: dict, out: Path | None) -> Path:
    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    path = out or reports / f"run-{report['run_id']}.json"
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    (reports / "latest.json").write_text(text, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="*", help="ids dos itens a rodar")
    parser.add_argument("--out", type=Path, help="caminho do relatório JSON")
    args = parser.parse_args()
    report = run(args.only)
    path = save(report, args.out)
    print(f"relatório: {path}  {report['summary']}", file=sys.stderr)
    return 0 if report["summary"]["PASS"] == report["summary"]["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
