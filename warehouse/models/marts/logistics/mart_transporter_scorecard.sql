-- How each haulage contractor performs on the Trans-Kalahari corridor to Walvis Bay.
select
    transporter,
    count(*)                                                       as shipments,
    round(100.0 * count(*) / sum(count(*)) over (), 1)             as volume_share_pct,
    round(100.0 * avg(on_time::int), 1)                            as on_time_pct,
    round(avg(transit_h), 1)                                       as avg_transit_h,
    round(quantile_cont(transit_h, 0.9), 1)                        as p90_transit_h,
    round(avg(border_dwell_h), 1)                                  as avg_border_dwell_h,
    round(avg(delay_h) filter (where not on_time), 1)              as avg_delay_when_late_h,
    count(*) filter (where border_to_port_h > 24)                  as en_route_breakdowns,
    round(sum(freight_cost_bwp) / sum(dry_tonnes), 0)              as cost_bwp_per_dmt,
    round(sum(freight_cost_bwp) / sum(dry_tonnes * on_time::int), 0) as cost_bwp_per_on_time_dmt
from {{ ref('fct_shipments') }}
group by 1
order by on_time_pct desc
