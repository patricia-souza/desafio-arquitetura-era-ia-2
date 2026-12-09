# Vereda RH: do incidente à arquitetura confiável

Fork do desafio [devfullcycle/desafio-arquitetura-era-ia-2](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2). O enunciado completo está no repositório base.

Este commit é a tag `v1-baseline`: `app/` é exatamente o do repositório base, com o diagnóstico dos seis incidentes em [`docs/incidents/`](docs/incidents/) e a suíte de avaliação em [`evals/`](evals/README.md).

## Como rodar a suíte

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/suite.py
```

O relatório da aplicação recebida está em [`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json).
