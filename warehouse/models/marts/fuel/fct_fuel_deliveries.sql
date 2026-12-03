select *, date_trunc('month', delivered_date)::date as month
from {{ ref('stg_fuel_deliveries') }}
