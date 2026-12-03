-- Monthly diesel use and efficiency (litres per tonne moved), and how low stock got.
with daily as (
    select month,
           sum(dispensed_litres)     as litres_used,
           sum(haul_fleet_litres)    as haul_fleet_litres,
           sum(tonnes_moved)         as tonnes_moved,
           sum(delivered_litres)     as litres_delivered,
           sum(delivered_cost_bwp)   as fuel_cost_bwp,
           min(days_of_cover)        as min_days_of_cover
    from {{ ref('fct_fuel_daily') }} group by 1
),
lead as (
    select month, avg(lead_time_days) as avg_lead_time_days, avg(price_bwp_per_litre) as avg_price_bwp_per_litre
    from {{ ref('fct_fuel_deliveries') }} group by 1
),
copper as (
    select date_trunc('month', date)::date as month, sum(copper_t) as copper_t
    from {{ ref('stg_daily_production') }} group by 1
)
select
    d.*,
    l.avg_lead_time_days,
    l.avg_price_bwp_per_litre,
    d.haul_fleet_litres / d.tonnes_moved        as fleet_litres_per_tonne_moved,
    d.litres_used / c.copper_t                  as litres_per_tonne_copper
from daily d
left join lead l using (month)
left join copper c using (month)
order by month
