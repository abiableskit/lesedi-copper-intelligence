-- The CMMS exports the parts used on each job as a nested list; unnest to one row per part per work order.
select
    w.wo_id,
    w.type                     as wo_type,
    w.component,
    p.part.part_no             as part_no,
    p.part.qty::int            as qty
from {{ source('raw', 'work_orders') }} w,
     unnest(w.parts) as p(part)
