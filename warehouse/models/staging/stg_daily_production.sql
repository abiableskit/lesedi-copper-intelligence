-- Staging: I only fix types and names here. No business logic, so every later model starts from clean columns.
select
    date::date                     as date,
    ore_mined_t, waste_mined_t, ore_milled_t,
    head_grade_pct, recovery_pct,
    concentrate_t, concentrate_grade_pct,
    copper_in_concentrate_t        as copper_t,
    ore_stockpile_t
from {{ source('raw', 'daily_production') }}
