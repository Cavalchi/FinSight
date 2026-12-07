"""
ingestion/fetch_news.py
=======================
Busca notícias de mercado e grava em raw_news (sem duplicatas).

Fontes:
  - rss     → Google News RSS, uma busca por ticker (grátis, sem chave)
  - finnhub → notícias gerais + company news (precisa de FINNHUB_API_KEY)
  - auto    → RSS sempre, mais Finnhub se a chave estiver configurada

Cada notícia guarda o ticker completo (ex: PETR4.SA) em related_tickers,
que é o filtro usado pelo RAG e pelo dashboard.

Roda standalone:
  python ingestion/fetch_news.py --source rss --hours 48
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

from loguru import logger
from psycopg2.extras import execute_values

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv()

from finsight.db import get_raw_connection
from ingestion.fetch_prices import get_tickers

_TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: str | None) -> str | None:
    if not text:
        return None
    return html.unescape(_TAG_RE.sub(" ", text)).strip() or None


def _rss_query(ticker: str) -> str:
    # Google News entende "PETR4" melhor que "PETR4.SA"
    return ticker.split(".")[0]


def fetch_rss(tickers: list[str], since: datetime) -> list[dict]:
    import feedparser

    items: list[dict] = []
    for ticker in tickers:
        br = ticker.endswith(".SA")
        locale = "hl=pt-BR&gl=BR&ceid=BR:pt-419" if br else "hl=en-US&gl=US&ceid=US:en"
        query = _rss_query(ticker) if br else f"{ticker} stock"
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}&{locale}"

        feed = feedparser.parse(url)
        if feed.bozo and not feed.entries:
            logger.warning(f"RSS failed for {ticker}: {feed.bozo_exception}")
            continue

        for e in feed.entries:
            if not getattr(e, "published_parsed", None):
                continue
            published = datetime(*e.published_parsed[:6], tzinfo=timezone.utc)
            if published < since:
                continue
            items.append({
                "external_id":     e.get("id") or e.get("link"),
                "headline":        _clean(e.get("title")),
                "summary":         _clean(e.get("summary")),
                "source":          (e.get("source") or {}).get("title"),
                "url":             e.get("link"),
                "related_tickers": [ticker],
                "published_at":    published,
                "category":        "general",
                "api_source":      "rss",
            })
    return items


def fetch_finnhub(tickers: list[str], since: datetime) -> list[dict]:
    import finnhub

    client = finnhub.Client(api_key=os.environ["FINNHUB_API_KEY"])
    raw: list[tuple[dict, list[str]]] = [(n, []) for n in client.general_news("general")]
    for ticker in tickers:
        try:
            news = client.company_news(
                ticker, _from=since.date().isoformat(), to=datetime.now(timezone.utc).date().isoformat()
            )
        except Exception as exc:  # free tier recusa alguns mercados (ex: .SA)
            logger.warning(f"Finnhub company_news failed for {ticker}: {exc}")
            continue
        raw.extend((n, [ticker]) for n in news)

    items = []
    for n, related in raw:
        published = datetime.fromtimestamp(n.get("datetime", 0), tz=timezone.utc)
        if published < since:
            continue
        items.append({
            "external_id":     str(n.get("id") or n.get("url")),
            "headline":        _clean(n.get("headline")),
            "summary":         _clean(n.get("summary")),
            "source":          n.get("source"),
            "url":             n.get("url"),
            "related_tickers": related,
            "published_at":    published,
            "category":        n.get("category") or "general",
            "api_source":      "finnhub",
        })
    return items


def _dedupe(items: list[dict]) -> list[dict]:
    """Une notícias repetidas no mesmo lote (ON CONFLICT não aceita a mesma chave duas vezes)."""
    merged: dict[tuple, dict] = {}
    for it in items:
        if not it["headline"] or not it["external_id"]:
            continue
        key = (it["api_source"], it["external_id"])
        if key in merged:
            merged[key]["related_tickers"] = sorted(set(merged[key]["related_tickers"]) | set(it["related_tickers"]))
        else:
            merged[key] = it
    return list(merged.values())


def store_news(items: list[dict]) -> int:
    """Insere em raw_news ignorando notícias já existentes. Retorna quantas são novas."""
    items = _dedupe(items)
    if not items:
        return 0

    cols = ["external_id", "headline", "summary", "source", "url",
            "related_tickers", "published_at", "category", "api_source"]
    rows = [tuple(it[c] for c in cols) for it in items]
    sql = f"""
        INSERT INTO raw_news ({", ".join(cols)}) VALUES %s
        ON CONFLICT (api_source, external_id) DO NOTHING
        RETURNING id
    """
    with get_raw_connection() as conn:
        with conn.cursor() as cur:
            inserted = execute_values(cur, sql, rows, fetch=True)
        conn.commit()

    logger.info(f"raw_news: {len(inserted)} new of {len(rows)} fetched")
    return len(inserted)


def fetch_and_store_news(source: str = "auto", hours_back: int = 26) -> int:
    tickers = get_tickers()
    since = datetime.now(timezone.utc) - timedelta(hours=hours_back)
    key = os.getenv("FINNHUB_API_KEY", "")
    has_key = bool(key) and not key.startswith("<")

    if source == "finnhub" and not has_key:
        raise ValueError("FINNHUB_API_KEY not set")

    items: list[dict] = []
    if source in ("rss", "auto"):
        items += fetch_rss(tickers, since)
    if source == "finnhub" or (source == "auto" and has_key):
        items += fetch_finnhub(tickers, since)

    return store_news(items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest market news into raw_news")
    parser.add_argument("--source", choices=["auto", "rss", "finnhub"], default="auto")
    parser.add_argument("--hours", type=int, default=26)
    args = parser.parse_args()
    print(f"New articles: {fetch_and_store_news(args.source, args.hours)}")
