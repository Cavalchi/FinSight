# FinSight

Pipeline diário de dados de mercado (preços + notícias) com dashboard e um analista de IA (RAG). Projeto de portfólio. Setup completo no `README.md`.

## Status (2026-12-07)

- **Não está no ar.** Roda só localmente; o repositório não tem deploy, CI nem GitHub Pages.
- Testado de ponta a ponta com Postgres 16 + pgvector: ingestão, dbt, embeddings, busca vetorial e endpoints de dados da API.
- **Ainda não testado:** build da imagem do Airflow, `docker compose up`, execução da DAG e resposta real do Groq.
- `ingestion/` e `dbt/` foram reescritos em dez/2026: os originais se perderam numa reescrita do histórico do git.

## Como funciona

```
Yahoo Finance ─→ ingestion/fetch_prices.py ─→ raw_prices ─┐
Google News RSS / Finnhub ─→ ingestion/fetch_news.py ─→ raw_news ─┐
                                                          │       │
                       dbt: public_staging → public_marts.daily_metrics
                                                          │       │
                                                          │   ai/embed.py → news_embeddings
                                                          ↓       ↓
                            app/api/main.py (FastAPI :8000, RAG em ai/rag.py)
                                          ↓
                               app/frontend (React + Vite :5173)
```

- A DAG `financial_pipeline` roda de segunda a sexta às 19h30 de Brasília: healthcheck → preços e notícias em paralelo → dbt run → dbt test → embeddings.
- Docker Compose sobe só Postgres e Airflow. API e frontend rodam fora dele.
- RAG: busca notícias do ticker no pgvector (sem resultado, busca global), junta os 7 últimos pregões e chama o LLM de `LLM_PROVIDER` (padrão: Groq).

## Comandos

```bash
docker compose up -d --build                       # Postgres :5432 + Airflow :8080
uvicorn app.api.main:app --port 8000 --reload      # API
cd app/frontend && npm install && npm run dev      # dashboard
pytest                                             # não precisa de banco
cd app/frontend && npm run build                   # inclui type-check
```

## Cuidados

- `infra/init-db/*.sql` só roda com o volume do Postgres vazio. Mudança de schema em banco existente precisa ser aplicada à mão.
- `daily_metrics` é lida por `app/api/main.py`, `ai/rag.py` e `app/frontend/src/types.ts`. Ao mudar uma coluna, atualize os três.
- Unidades: `daily_return_simple` e `price_vs_sma30` são frações (0.01 = 1%); `volatility_30d_pct` já é percentual anualizado. Médias e retornos usam `adj_close_price`.
- `related_tickers` guarda o ticker completo (`PETR4.SA`), nunca `PETR4`.
- O vetor tem 384 dimensões (`all-MiniLM-L6-v2`). Trocar `EMBEDDING_MODEL` por um de outra dimensão exige alterar a coluna e refazer os embeddings.
- Mantenha `dbt-core` fixado em 1.8: sem isso o pip pode instalar a 2.0, que recusa Postgres.
- Dependências Python ficam em dois lugares: `requirements.txt` (local) e `infra/airflow.Dockerfile` (Airflow).

## Git

Commits e PRs só em nome de `Cavalchi <cavalchi@users.noreply.github.com>`. Nunca adicionar `Co-Authored-By` nem menção ao Claude.
