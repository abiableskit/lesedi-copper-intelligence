-- Staging: the spare-parts catalogue with proper number types.
select part_no, description, unit_cost_bwp::double as unit_cost_bwp, lead_time_days::int as lead_time_days
from {{ source('raw', 'parts_catalog') }}
