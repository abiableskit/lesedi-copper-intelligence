-- Staging: the measured diesel in the tank each day, used to check the fuel balance.
select
    date::date                         as date,
    opening_stock_litres::double       as opening_stock_litres,
    closing_stock_litres::double       as closing_stock_litres
from {{ source('raw', 'tank_dips') }}
