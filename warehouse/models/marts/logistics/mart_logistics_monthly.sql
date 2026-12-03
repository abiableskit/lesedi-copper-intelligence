-- Monthly shipping totals and on-time rate for the logistics team.
select
    month,
    count(*)                                       as shipments,
    sum(dry_tonnes)                                as dry_tonnes,
    sum(copper_t)                                  as copper_shipped_t,
    round(100.0 * avg(on_time::int), 1)            as on_time_pct,
    round(avg(transit_h), 1)                       as avg_transit_h,
    round(avg(border_dwell_h), 1)                  as avg_border_dwell_h,
    sum(freight_cost_bwp)                          as freight_cost_bwp,
    sum(freight_cost_bwp) / sum(dry_tonnes)        as cost_bwp_per_dmt
from {{ ref('fct_shipments') }}
group by 1
order by 1
