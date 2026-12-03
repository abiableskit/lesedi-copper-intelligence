-- Actual vs budget, with the copper variance split into its three drivers:
-- tonnes milled (volume), head grade, and recovery.
with actual as (
    select
        date_trunc('month', date)::date                             as month,
        sum(ore_mined_t)                                            as ore_mined_t,
        sum(waste_mined_t)                                          as waste_mined_t,
        sum(ore_milled_t)                                           as ore_milled_t,
        sum(ore_milled_t * head_grade_pct) / sum(ore_milled_t)      as head_grade_pct,
        100 * sum(copper_t) / sum(ore_milled_t * head_grade_pct / 100) as recovery_pct,
        sum(concentrate_t)                                          as concentrate_t,
        sum(copper_t)                                               as copper_t
    from {{ ref('stg_daily_production') }}
    group by 1
)
select
    a.*,
    t.ore_milled_target_t,
    t.head_grade_target_pct,
    t.recovery_target_pct,
    t.copper_target_t,
    a.copper_t - t.copper_target_t                                                       as copper_variance_t,
    round(100 * a.copper_t / t.copper_target_t, 1)                                       as copper_vs_target_pct,
    -- variance attribution (each driver changed in turn, holding the others at budget)
    (a.ore_milled_t - t.ore_milled_target_t) * t.head_grade_target_pct / 100 * t.recovery_target_pct / 100   as volume_effect_t,
    a.ore_milled_t * (a.head_grade_pct - t.head_grade_target_pct) / 100 * t.recovery_target_pct / 100      as grade_effect_t,
    a.ore_milled_t * a.head_grade_pct / 100 * (a.recovery_pct - t.recovery_target_pct) / 100               as recovery_effect_t
from actual a
join {{ ref('stg_monthly_targets') }} t using (month)
order by month
