-- Cotações limpas: tipos float e adj_close sempre preenchido
select
    ticker,
    trade_date,
    open_price::double precision                                 as open_price,
    high_price::double precision                                 as high_price,
    low_price::double precision                                  as low_price,
    close_price::double precision                                as close_price,
    coalesce(adj_close_price, close_price)::double precision     as adj_close_price,
    coalesce(volume, 0)                                          as volume
from {{ source('raw', 'raw_prices') }}
where close_price > 0
