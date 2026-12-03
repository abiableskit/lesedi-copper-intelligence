-- Staging: I trim and upper-case truck IDs here so 'ht-07 ' and 'HT-07' join as the same truck.
select
    upper(trim(truck_id))          as truck_id,
    model,
    payload_t::double              as payload_t,
    commissioned_date::date        as commissioned_date
from {{ source('raw', 'trucks') }}
