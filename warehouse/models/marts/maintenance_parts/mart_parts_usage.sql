-- How often each part is drawn, what it costs, and how long it takes to replace.
select
    part_no,
    any_value(description)                                     as description,
    any_value(lead_time_days)                                  as lead_time_days,
    count(distinct wo_id)                                      as jobs_using_part,
    count(distinct wo_id) filter (where wo_type = 'breakdown') as breakdown_jobs,
    sum(qty)                                                   as units_used,
    sum(parts_cost_bwp)                                        as parts_cost_bwp
from {{ ref('fct_work_order_parts') }}
group by 1
order by parts_cost_bwp desc
