-- Copper invoiced each month must equal the copper that arrived at Walvis Bay that month.
with arrived as (
    select date_trunc('month', arrived_port_at)::date as month, sum(copper_t) as copper_t
    from {{ ref('fct_shipments') }} group by 1
)
select s.month, s.contained_copper_t, a.copper_t
from {{ ref('fct_sales_monthly') }} s
join arrived a using (month)
where abs(s.contained_copper_t - a.copper_t) > 0.5
