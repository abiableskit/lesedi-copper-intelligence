-- One row per month joining every department: the "single version of the truth" for management.
select
    p.month,
    -- mining
    f.tonnes_moved,
    f.physical_availability_pct,
    f.breakdowns,
    p.ore_milled_t,
    p.head_grade_pct,
    p.recovery_pct,
    p.copper_t                         as copper_produced_t,
    p.copper_vs_target_pct,
    -- fuel
    u.litres_used                      as diesel_litres,
    u.fleet_litres_per_tonne_moved,
    u.min_days_of_cover                as min_diesel_days_of_cover,
    -- logistics
    l.shipments,
    l.on_time_pct                      as shipments_on_time_pct,
    l.avg_border_dwell_h,
    -- finance
    pl.net_revenue_bwp,
    pl.operating_costs_bwp,
    pl.ebitda_bwp,
    pl.ebitda_margin_pct,
    uc.c1_usd_per_lb,
    uc.copper_price_usd_per_lb
from {{ ref('mart_production_monthly') }} p
left join {{ ref('mart_fleet_monthly') }} f using (month)
left join {{ ref('mart_fuel_monthly') }} u using (month)
left join {{ ref('mart_logistics_monthly') }} l using (month)
left join {{ ref('mart_pnl_monthly') }} pl using (month)
left join {{ ref('mart_unit_costs_monthly') }} uc using (month)
order by p.month
