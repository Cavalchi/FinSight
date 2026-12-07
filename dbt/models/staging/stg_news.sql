select
    id                                  as news_id,
    headline,
    summary,
    source,
    url,
    coalesce(related_tickers, '{}')     as related_tickers,
    published_at,
    coalesce(category, 'general')       as category,
    api_source
from {{ source('raw', 'raw_news') }}
