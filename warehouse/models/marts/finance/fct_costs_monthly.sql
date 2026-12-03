-- Monthly costs by cost centre and by C1 component, the base for the P&L and unit costs.
select month, cost_centre, c1_component, sum(amount_bwp) as amount_bwp
from {{ ref('stg_gl_costs') }}
group by all
