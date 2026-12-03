-- Every diesel delivery, with its month added so I can group deliveries by month.
select *, date_trunc('month', delivered_date)::date as month
from {{ ref('stg_fuel_deliveries') }}
