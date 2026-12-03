-- Fleet KPIs used by mine maintenance teams:
--   physical availability = hours not in maintenance / calendar hours
--   utilisation           = operating hours / available hours
--   MTBF = operating hours per breakdown; MTTR = average breakdown repair time
with days as (
    select month, count(distinct truck_id) as trucks, count(*) * 24.0 as calendar_hours,
           sum(operating_hours) as operating_hours, sum(tonnes_hauled) as tonnes_moved
    from {{ ref('fct_truck_daily') }}
    group by 1
),
wo as (
    select month,
           sum(downtime_hours)                                         as maintenance_hours,
           count(*) filter (where wo_type = 'breakdown')               as breakdowns,
           avg(downtime_hours) filter (where wo_type = 'breakdown')    as mttr_hours,
           sum(cost_bwp)                                               as maintenance_cost_bwp,
           sum(cost_bwp) filter (where wo_type = 'breakdown')          as breakdown_cost_bwp
    from {{ ref('fct_work_orders') }}
    group by 1
)
select
    d.month,
    d.trucks,
    d.tonnes_moved,
    d.operating_hours,
    round(100 * (1 - w.maintenance_hours / d.calendar_hours), 1)                         as physical_availability_pct,
    round(100 * d.operating_hours / (d.calendar_hours - w.maintenance_hours), 1)         as utilisation_pct,
    w.breakdowns,
    round(d.operating_hours / nullif(w.breakdowns, 0), 0)                                as mtbf_hours,
    round(w.mttr_hours, 1)                                                               as mttr_hours,
    w.maintenance_cost_bwp,
    w.breakdown_cost_bwp
from days d
left join wo w using (month)
order by month
