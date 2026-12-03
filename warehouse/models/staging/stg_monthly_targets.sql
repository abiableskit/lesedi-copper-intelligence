-- Staging: the plant's monthly budget, turned from text months into real dates.
select
    strptime(month, '%Y-%m')::date as month,
    ore_milled_target_t,
    head_grade_target_pct,
    recovery_target_pct,
    copper_target_t
from {{ source('raw', 'monthly_targets') }}
