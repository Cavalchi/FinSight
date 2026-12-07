# Imagem do Airflow com as dependências do FinSight já instaladas
# (em vez de _PIP_ADDITIONAL_REQUIREMENTS, que reinstala tudo a cada start).
FROM apache/airflow:2.9.3-python3.11

# torch CPU-only: evita baixar ~2 GB de CUDA só para gerar embeddings
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir \
      loguru==0.7.2 \
      "yfinance>=0.2.54" \
      feedparser==6.0.11 \
      finnhub-python==2.4.20 \
      sentence-transformers==3.0.1

# dbt num venv separado: suas dependências conflitam com as do Airflow
RUN python -m venv /home/airflow/dbt_venv \
 && /home/airflow/dbt_venv/bin/pip install --no-cache-dir "dbt-core~=1.8.0" "dbt-postgres~=1.8.0"
