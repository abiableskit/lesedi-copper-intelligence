select
    date::date                         as date,
    opening_stock_litres::double       as opening_stock_litres,
    closing_stock_litres::double       as closing_stock_litres
from {{ source('raw', 'tank_dips') }}
