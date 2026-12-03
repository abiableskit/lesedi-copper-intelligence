-- One row per concentrate shipment, with transit and border times worked out in hours.
select
    s.shipment_id,
    s.transporter,
    s.departed_mine_at,
    date_trunc('month', s.departed_mine_at)::date                                 as month,
    s.arrived_port_at,
    s.planned_arrival_at,
    dayname(s.departed_mine_at)                                                   as departure_day,
    day(s.departed_mine_at) >= 27                                                 as is_month_end,
    date_diff('minute', s.departed_mine_at, s.arrived_border_at) / 60.0           as mine_to_border_h,
    date_diff('minute', s.arrived_border_at, s.cleared_border_at) / 60.0          as border_dwell_h,
    date_diff('minute', s.cleared_border_at, s.arrived_port_at) / 60.0            as border_to_port_h,
    date_diff('minute', s.departed_mine_at, s.arrived_port_at) / 60.0             as transit_h,
    greatest(0, date_diff('minute', s.planned_arrival_at, s.arrived_port_at) / 60.0) as delay_h,
    s.arrived_port_at <= s.planned_arrival_at                                     as on_time,
    s.wet_tonnes,
    s.dry_tonnes,
    s.copper_t,
    s.freight_cost_bwp,
    s.freight_cost_bwp / s.dry_tonnes                                             as cost_bwp_per_dmt
from {{ ref('stg_shipments') }} s
