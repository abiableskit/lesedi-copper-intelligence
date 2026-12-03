select
    *,
    date_trunc('month', opened_date)::date as month
from {{ ref('stg_work_orders') }}
