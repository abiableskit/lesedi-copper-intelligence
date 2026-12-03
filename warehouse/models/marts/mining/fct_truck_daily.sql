-- One row per truck per day: the cleaned telemetry joined to truck details, the base for fleet KPIs and ML features.
select
    t.date,
    date_trunc('month', t.date)::date                            as month,
    t.truck_id,
    k.model,
    t.status,
    t.operating_hours,
    t.engine_temp_c,
    t.vibration_mm_s,
    t.oil_pressure_kpa,
    t.fuel_litres,
    t.loads,
    t.tonnes_hauled,
    t.fuel_litres / nullif(t.operating_hours, 0)                 as fuel_litres_per_hour,
    t.fuel_litres / nullif(t.tonnes_hauled, 0)                   as fuel_litres_per_tonne
from {{ ref('stg_telemetry') }} t
join {{ ref('stg_trucks') }} k using (truck_id)
