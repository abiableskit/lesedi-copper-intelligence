-- Every maintenance job, with its month added for monthly reporting.
select
    *,
    date_trunc('month', opened_date)::date as month
from {{ ref('stg_work_orders') }}
