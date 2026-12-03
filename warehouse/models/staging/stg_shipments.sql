-- Staging: shipment timestamps as real timestamps. Some border times are missing (scanner offline) and stay null.
select
    shipment_id,
    transporter,
    departed_mine_at::timestamp                    as departed_mine_at,
    arrived_border_at::timestamp                   as arrived_border_at,
    cleared_border_at::timestamp                   as cleared_border_at,
    arrived_port_at::timestamp                     as arrived_port_at,
    planned_arrival_at::timestamp                  as planned_arrival_at,
    wet_tonnes,
    moisture_pct,
    wet_tonnes * (1 - moisture_pct / 100)          as dry_tonnes,
    wet_tonnes * (1 - moisture_pct / 100) * concentrate_grade_pct / 100 as copper_t,
    concentrate_grade_pct,
    rate_bwp_per_wmt,
    freight_cost_bwp
from {{ source('raw', 'shipments') }}
