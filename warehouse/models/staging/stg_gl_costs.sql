-- The ERP renamed its cost centres in 2025; map every label to one standard code.
select
    strptime(g.period, '%Y-%m')::date      as month,
    g.cost_centre                          as source_label,
    m.cost_centre,
    m.c1_component,
    g.amount_bwp
from {{ source('raw', 'gl_costs') }} g
left join {{ ref('cost_centre_map') }} m on g.cost_centre = m.source_label
