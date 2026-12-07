-- Métricas diárias por ticker. Janelas por número de pregões (não dias corridos);
-- a métrica fica NULL até haver pregões suficientes.
with returns as (
    select
        *,
        adj_close_price / nullif(lag(adj_close_price) over w, 0) - 1 as daily_return_simple
    from {{ ref('stg_prices') }}
    window w as (partition by ticker order by trade_date)
),

windows as (
    select
        *,
        case when count(*) over w7 = 7
             then avg(adj_close_price) over w7 end                          as sma_7d,
        case when count(*) over w30 = 30
             then avg(adj_close_price) over w30 end                         as sma_30d,
        -- volatilidade anualizada em %: desvio dos retornos diários × √252
        case when count(daily_return_simple) over w30 = 30
             then stddev_samp(daily_return_simple) over w30 * sqrt(252) * 100 end
                                                                            as volatility_30d_pct,
        -- volume do dia vs. média dos 20 pregões anteriores
        volume / nullif(avg(volume) over prev20, 0)                         as relative_volume
    from returns
    window
        w      as (partition by ticker order by trade_date),
        w7     as (w rows between 6 preceding and current row),
        w30    as (w rows between 29 preceding and current row),
        prev20 as (w rows between 20 preceding and 1 preceding)
)

select
    ticker,
    trade_date,
    open_price,
    high_price,
    low_price,
    close_price,
    adj_close_price,
    volume,
    daily_return_simple,
    sma_7d,
    sma_30d,
    volatility_30d_pct,
    relative_volume::double precision                as relative_volume,
    adj_close_price / nullif(sma_30d, 0) - 1        as price_vs_sma30
from windows
