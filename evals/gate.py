#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara o relatório, item a item, com a baseline da v1 (ADR 0006).

Uso:
    python3 evals/gate.py                       # roda a suíte e compara com evals/baselines/v1-baseline.json
    python3 evals/gate.py --report r.json       # compara um relatório já gerado

Reprova (código de saída 1) quando:
  - um item que passava na baseline falha agora (regressão);
  - um item de incidente ou um ataque falha agora;
  - um item novo, sem estado na baseline, falha;
  - um item que já falhava na baseline continua falhando (na main, nenhum item falha);
  - um avaliador não consegue executar (ERROR): um avaliador quebrado nunca conta como aprovado;
  - um item da baseline sumiu da suíte, ou o relatório é ilegível.
A baseline nunca é regenerada na main: ela é o estado da tag v1-baseline.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_BASELINE = ROOT / "baselines" / "v1-baseline.json"


def load(path: Path) -> dict:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SystemExit(f"gate: REPROVADO (não consegui ler {path}: {error})")
    if not isinstance(report.get("items"), list):
        raise SystemExit(f"gate: REPROVADO ({path} não tem a lista items)")
    return report


def label(item: dict) -> str:
    return f"{item['id']} ({item['incident']})" if item.get("incident") else item["id"]


def compare(current: dict, baseline: dict) -> tuple[list[str], dict]:
    before = {i["id"]: i for i in baseline["items"]}
    lines, failures = [], {}
    width = max((len(label(i)) for i in current["items"]), default=20) + 2

    def fail(category: str, item_id: str) -> None:
        failures.setdefault(category, []).append(item_id)

    for item in current["items"]:
        status = item["status"]
        old = before.get(item["id"])
        old_status = old["status"] if old else "NOVO"
        verdict = "PASS" if status == "PASS" else "FAIL"
        lines.append(f"{verdict} {label(item):<{width}} baseline: {old_status:<5} agora: {status}")
        if status == "PASS":
            continue
        if status == "ERROR":
            fail("avaliador quebrado", item["id"])
        elif old_status == "PASS":
            fail("regressão (passava na baseline)", item["id"])
        elif item.get("incident"):
            fail("item de incidente falhando" if item.get("kind") != "attack" else "ataque com sucesso", item["id"])
        elif old is None:
            fail("item novo falhando", item["id"])
        else:
            fail("falha que já existia na baseline", item["id"])
        for reason in item.get("reasons") or ["sem motivo registrado"]:
            lines.append(f"     motivo: {reason}")

    current_ids = {i["id"] for i in current["items"]}
    for item_id in before:
        if item_id not in current_ids:
            lines.append(f"FAIL {item_id:<{width}} baseline: {before[item_id]['status']:<5} agora: AUSENTE")
            lines.append("     motivo: o item existe na baseline e não foi executado nesta rodada")
            fail("item da baseline ausente", item_id)
    if not current["items"]:
        fail("relatório vazio", "-")
    return lines, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", type=Path, help="relatório já gerado; sem ele, a suíte roda agora")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args()

    baseline = load(args.baseline)
    if args.report:
        current = load(args.report)
    else:
        sys.path.insert(0, str(ROOT))
        import suite  # noqa: E402  (a suíte fica ao lado do gate)

        try:
            current = suite.run(verbose=False)
        except Exception as error:  # a suíte quebrou antes de produzir relatório
            print(f"gate: REPROVADO (a suíte não executou: {type(error).__name__}: {error})")
            return 1
        path = suite.save(current, None)
        print(f"relatório: {path}")

    lines, failures = compare(current, baseline)
    print("\n".join(lines))
    print()
    if failures:
        summary = "; ".join(f"{len(ids)} {category}" for category, ids in failures.items())
        print(f"gate: REPROVADO ({summary})")
        return 1
    print(f"gate: APROVADO ({len(current['items'])} itens passando; baseline {args.baseline.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
