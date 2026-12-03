-- Every work order must record at least one part (a repair with no parts means the stores export lost data).
select w.wo_id
from {{ ref('stg_work_orders') }} w
left join {{ ref('stg_work_order_parts') }} p using (wo_id)
where p.wo_id is null
