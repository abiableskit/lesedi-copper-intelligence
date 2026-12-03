-- Staging: fuel deliveries with proper date types, and the lead time from order to delivery.
select
    delivery_id,
    supplier,
    ordered_date::date                                  as ordered_date,
    delivered_date::date                                as delivered_date,
    date_diff('day', ordered_date::date, delivered_date::date) as lead_time_days,
    litres::double                                      as litres,
    price_bwp_per_litre::double                         as price_bwp_per_litre,
    litres * price_bwp_per_litre                        as cost_bwp
from {{ source('raw', 'fuel_deliveries') }}
