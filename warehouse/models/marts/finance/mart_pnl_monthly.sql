-- Monthly profit and loss: revenue minus the royalty and each department's costs, giving EBITDA and its margin.
with costs as (
    select month,
           sum(amount_bwp)                                              as operating_costs_bwp,
           sum(amount_bwp) filter (where cost_centre = 'mining')        as mining_bwp,
           sum(amount_bwp) filter (where cost_centre = 'processing')    as processing_bwp,
           sum(amount_bwp) filter (where cost_centre = 'fuel')          as fuel_bwp,
           sum(amount_bwp) filter (where cost_centre = 'maintenance')   as maintenance_bwp,
           sum(amount_bwp) filter (where cost_centre = 'logistics')     as logistics_bwp,
           sum(amount_bwp) filter (where cost_centre = 'labour')        as labour_bwp,
           sum(amount_bwp) filter (where cost_centre = 'admin')         as admin_bwp
    from {{ ref('fct_costs_monthly') }} group by 1
)
select
    c.*,
    s.net_revenue_bwp,
    s.royalty_bwp,
    s.net_revenue_bwp - s.royalty_bwp - c.operating_costs_bwp                         as ebitda_bwp,
    round(100 * (s.net_revenue_bwp - s.royalty_bwp - c.operating_costs_bwp) / s.net_revenue_bwp, 1) as ebitda_margin_pct
from costs c
join {{ ref('fct_sales_monthly') }} s using (month)
order by month
