-- One row per truck per day. The export re-sends some records, so keep the latest copy.
with ranked as (
    select
        *,
        row_number() over (partition by truck_id, date order by loaded_at desc, source_file desc) as rn
    from {{ source('raw', 'telemetry') }}
)
select
    date,
    truck_id,
    status,
    operating_hours,
    engine_temp_c,
    vibration_mm_s,
    oil_pressure_kpa,
    fuel_litres,
    loads,
    tonnes_hauled,
    source_file
from ranked
where rn = 1
