-- Finance's freight cost must match the transport system's shipment costs (within 0.5%).
with gl as (
    select month, amount_bwp from {{ ref('fct_costs_monthly') }} where cost_centre = 'logistics'
),
tms as (
    select month, sum(freight_cost_bwp) as cost_bwp from {{ ref('fct_shipments') }} group by 1
)
select gl.month, gl.amount_bwp, tms.cost_bwp
from gl join tms using (month)
where abs(gl.amount_bwp - tms.cost_bwp) > 0.005 * tms.cost_bwp
