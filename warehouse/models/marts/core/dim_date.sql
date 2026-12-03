-- One row per calendar day, so every chart and join uses the same dates, including days with no activity.
with bounds as (
    select min(date) as lo, max(date) as hi from {{ ref('stg_daily_production') }}
)
select
    d::date                                   as date,
    date_trunc('month', d)::date              as month,
    year(d)                                   as year,
    quarter(d)                                as quarter,
    month(d)                                  as month_number,
    dayname(d)                                as day_name,
    isodow(d)                                 as iso_day_of_week,
    isodow(d) >= 6                            as is_weekend,
    day(d) >= 27                              as is_month_end
from bounds, generate_series(bounds.lo, bounds.hi, interval 1 day) as t(d)
