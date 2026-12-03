-- One row per truck: the shared lookup every fleet table joins to.
select
    truck_id,
    model,
    payload_t,
    commissioned_date,
    round(date_diff('day', commissioned_date, date '2026-01-01') / 365.25, 1) as age_years_end_2025
from {{ ref('stg_trucks') }}
