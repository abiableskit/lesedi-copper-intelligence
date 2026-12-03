select
    upper(trim(truck_id))          as truck_id,
    model,
    payload_t::double              as payload_t,
    commissioned_date::date        as commissioned_date
from {{ source('raw', 'trucks') }}
