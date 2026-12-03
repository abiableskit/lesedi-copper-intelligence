-- Finance's diesel cost must match what the fuel system says was delivered (within 0.5%).
with gl as (
    select month, amount_bwp from {{ ref('fct_costs_monthly') }} where cost_centre = 'fuel'
),
fuel as (
    select month, sum(cost_bwp) as cost_bwp from {{ ref('fct_fuel_deliveries') }} group by 1
)
select gl.month, gl.amount_bwp, fuel.cost_bwp
from gl join fuel using (month)
where abs(gl.amount_bwp - fuel.cost_bwp) > 0.005 * fuel.cost_bwp
