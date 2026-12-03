-- Staging: maintenance jobs, with truck IDs standardised to match the fleet system.
select
    wo_id,
    upper(trim(truck_id))                  as truck_id,
    type                                   as wo_type,
    component,
    opened_at::timestamp                   as opened_at,
    closed_at::timestamp                   as closed_at,
    opened_at::timestamp::date             as opened_date,
    downtime_hours::double                 as downtime_hours,
    cost_bwp::double                       as cost_bwp
from {{ source('raw', 'work_orders') }}
