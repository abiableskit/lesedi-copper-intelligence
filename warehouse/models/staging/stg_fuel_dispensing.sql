-- Staging: diesel issued from the tank, by day and consumer.
select date::date as date, consumer, litres::double as litres
from {{ source('raw', 'fuel_dispensing') }}
