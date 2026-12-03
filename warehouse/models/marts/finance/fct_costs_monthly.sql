select month, cost_centre, c1_component, sum(amount_bwp) as amount_bwp
from {{ ref('stg_gl_costs') }}
group by all
