-- We cannot ship more copper than we produced (plus the small opening concentrate stockpile).
with produced as (
    select sum(copper_t) as t from {{ ref('stg_daily_production') }}
),
shipped as (
    select sum(copper_t) as t from {{ ref('fct_shipments') }}
)
select produced.t as produced_t, shipped.t as shipped_t
from produced, shipped
where shipped.t > produced.t + 2000 * 0.30
