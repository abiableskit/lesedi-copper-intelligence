-- Daily diesel balance: deliveries in, dispensing out, measured tank stock and days of cover.
with deliveries as (
    select delivered_date as date, sum(litres) as delivered_litres, sum(cost_bwp) as delivered_cost_bwp, count(*) as deliveries
    from {{ ref('stg_fuel_deliveries') }} group by 1
),
dispensed as (
    select date,
           sum(litres)                                               as dispensed_litres,
           sum(litres) filter (where consumer = 'haul_fleet')        as haul_fleet_litres,
           sum(litres) filter (where consumer <> 'haul_fleet')       as other_litres
    from {{ ref('stg_fuel_dispensing') }} group by 1
),
moved as (
    select date, sum(tonnes_hauled) as tonnes_moved from {{ ref('fct_truck_daily') }} group by 1
),
joined as (
    select
        d.date,
        d.month,
        coalesce(dl.delivered_litres, 0)        as delivered_litres,
        coalesce(dl.delivered_cost_bwp, 0)      as delivered_cost_bwp,
        coalesce(dl.deliveries, 0)              as deliveries,
        ds.dispensed_litres,
        ds.haul_fleet_litres,
        ds.other_litres,
        m.tonnes_moved,
        tk.opening_stock_litres,
        tk.closing_stock_litres
    from {{ ref('dim_date') }} d
    left join deliveries dl using (date)
    left join dispensed ds using (date)
    left join moved m using (date)
    left join {{ ref('stg_tank_dips') }} tk using (date)
)
select
    *,
    avg(dispensed_litres) over (order by date rows between 6 preceding and current row)      as avg_daily_use_7d,
    closing_stock_litres
      / avg(dispensed_litres) over (order by date rows between 6 preceding and current row)  as days_of_cover,
    haul_fleet_litres / nullif(tonnes_moved, 0)                                               as fleet_litres_per_tonne
from joined
