-- Every part used on every job, joined to the catalogue for its cost and lead time.
select
    p.*,
    c.description,
    c.unit_cost_bwp,
    c.lead_time_days,
    p.qty * c.unit_cost_bwp     as parts_cost_bwp,
    w.truck_id,
    w.opened_date,
    w.month
from {{ ref('stg_work_order_parts') }} p
join {{ ref('stg_parts_catalog') }} c using (part_no)
join {{ ref('fct_work_orders') }} w using (wo_id)
