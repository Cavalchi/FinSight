"""
ingestion/fetch_prices.py
=========================
Baixa cotações diárias do Yahoo Finance e grava em raw_prices (upsert idempotente).

Na primeira execução (raw_prices vazia) carrega INITIAL_LOOKBACK_DAYS de histórico,
para que as médias móveis e a volatilidade de 30 dias já tenham dados.

Roda standalone:
  python ingestion/fetch_prices.py --tickers PETR4.SA,VALE3.SA --days 7
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from typing import Optional

import pandas as pd
from loguru import logger
from psycopg2.extras import execute_values
from tenacity import retry, stop_after_attempt, wait_exponential

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv()

from finsight.db import get_raw_connection

DEFAULT_TICKERS = "PETR4.SA,VALE3.SA,ITUB4.SA"
INITIAL_LOOKBACK_DAYS = int(os.getenv("INITIAL_LOOKBACK_DAYS", "90"))

COLUMNS = [
    "ticker", "trade_date", "open_price", "high_price", "low_price",
    "close_price", "adj_close_price", "volume", "source",
]
_RENAME = {
    "Date": "trade_date", "Open": "open_price", "High": "high_price", "Low": "low_price",
    "Close": "close_price", "Adj Close": "adj_close_price", "Volume": "volume",
}


def get_tickers() -> list[str]:
    return [t.strip() for t in os.getenv("STOCK_TICKERS", DEFAULT_TICKERS).split(",") if t.strip()]


def _normalize_yfinance_output(raw: pd.DataFrame, tickers: list[str]) -> pd.DataFrame:
    """
    Converte a saída do yf.download para formato longo (uma linha por ticker+dia).

    Aceita colunas simples (1 ticker) ou MultiIndex em qualquer ordem
    ((Price, Ticker) ou (Ticker, Price)) — o yfinance muda isso entre versões.
    """
    if raw is None or raw.empty:
        return pd.DataFrame(columns=COLUMNS)

    raw = raw.rename_axis("Date")
    if isinstance(raw.columns, pd.MultiIndex):
        ticker_level = next(
            i for i in range(raw.columns.nlevels)
            if set(raw.columns.get_level_values(i)) & set(tickers)
        )
        df = raw.stack(level=ticker_level, future_stack=True)
        df.index.names = ["Date", "ticker"]
        df = df.reset_index()
    else:
        df = raw.reset_index()
        df["ticker"] = tickers[0]

    if "Adj Close" not in df.columns:  # yfinance com auto_adjust=True não traz essa coluna
        df["Adj Close"] = df["Close"]

    df = df.rename(columns=_RENAME)
    # raw_prices exige OHLC NOT NULL; dias sem pregão vêm como NaN
    df = df.dropna(subset=["open_price", "high_price", "low_price", "close_price"])
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    df["volume"] = df["volume"].fillna(0).astype("int64")
    df["source"] = "yfinance"
    return df[COLUMNS].reset_index(drop=True)


def store_prices(df: pd.DataFrame) -> int:
    """Upsert em raw_prices. Retorna o número de linhas enviadas."""
    if df is None or df.empty:
        return 0

    # dtype=object converte numpy int64/float64 em tipos Python que o psycopg2 entende
    rows = [tuple(r) for r in df[COLUMNS].to_numpy(dtype=object)]
    sql = f"""
        INSERT INTO raw_prices ({", ".join(COLUMNS)})
        VALUES %s
        ON CONFLICT (ticker, trade_date) DO UPDATE SET
            open_price      = EXCLUDED.open_price,
            high_price      = EXCLUDED.high_price,
            low_price       = EXCLUDED.low_price,
            close_price     = EXCLUDED.close_price,
            adj_close_price = EXCLUDED.adj_close_price,
            volume          = EXCLUDED.volume,
            ingested_at     = NOW()
    """
    with get_raw_connection() as conn:
        with conn.cursor() as cur:
            execute_values(cur, sql, rows)
        conn.commit()

    logger.info(f"raw_prices: {len(rows)} rows upserted")
    return len(rows)


def _table_is_empty() -> bool:
    with get_raw_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT NOT EXISTS (SELECT 1 FROM raw_prices)")
            return cur.fetchone()[0]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=5, max=60), reraise=True)
def _download(tickers: list[str], start: date) -> pd.DataFrame:
    import yfinance as yf
    return yf.download(
        tickers, start=start.isoformat(), auto_adjust=False,
        progress=False, threads=True,
    )


def fetch_and_store_prices(
    tickers: Optional[list[str]] = None,
    days_lookback: int = 5,
) -> int:
    """Baixa os últimos `days_lookback` dias (ou o histórico inicial, se a tabela estiver vazia)."""
    tickers = tickers or get_tickers()
    if _table_is_empty():
        days_lookback = max(days_lookback, INITIAL_LOOKBACK_DAYS)

    start = date.today() - timedelta(days=days_lookback)
    logger.info(f"Downloading {len(tickers)} tickers since {start}: {tickers}")

    df = _normalize_yfinance_output(_download(tickers, start), tickers)
    missing = set(tickers) - set(df["ticker"])
    if missing:
        logger.warning(f"No price data returned for: {sorted(missing)}")
    return store_prices(df)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest daily prices into raw_prices")
    parser.add_argument("--tickers", help="Comma-separated tickers (default: STOCK_TICKERS)")
    parser.add_argument("--days", type=int, default=5, help="Days of history to fetch")
    args = parser.parse_args()

    tickers = args.tickers.split(",") if args.tickers else None
    print(f"Rows upserted: {fetch_and_store_prices(tickers, args.days)}")
