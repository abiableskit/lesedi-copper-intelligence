-- Machine-learning features for predictive maintenance: one row per truck per operating day.
-- Label: does this truck have a breakdown in the next 7 days?
with daily as (
    select
        f.*,
        exists (
            select 1 from {{ ref('stg_work_orders') }} w
            where w.truck_id = f.truck_id and w.wo_type = 'planned' and w.opened_date = f.date
        )::int as serviced_today
    from {{ ref('fct_truck_daily') }} f
),
segmented as (
    select *,
        sum(serviced_today) over (partition by truck_id order by date rows unbounded preceding) as service_segment
    from daily
),
features as (
    select
        s.date,
        s.truck_id,
        s.model,
        s.status,
        round(date_diff('day', k.commissioned_date, s.date) / 365.25, 2)                       as age_years,
        sum(s.operating_hours) over (partition by s.truck_id, s.service_segment order by s.date) as hours_since_service,
        avg(s.engine_temp_c)    over w3  as engine_temp_3d,
        avg(s.vibration_mm_s)   over w3  as vibration_3d,
        avg(s.oil_pressure_kpa) over w3  as oil_pressure_3d,
        avg(s.fuel_litres_per_hour) over w3 as fuel_per_hour_3d,
        -- each truck's own normal level: the month before last week
        avg(s.engine_temp_c)    over wb  as engine_temp_baseline,
        avg(s.vibration_mm_s)   over wb  as vibration_baseline,
        avg(s.oil_pressure_kpa) over wb  as oil_pressure_baseline,
        avg(s.fuel_litres_per_hour) over wb as fuel_per_hour_baseline
    from segmented s
    join {{ ref('stg_trucks') }} k using (truck_id)
    window
        w3 as (partition by s.truck_id order by s.date rows between 2 preceding and current row),
        wb as (partition by s.truck_id order by s.date rows between 37 preceding and 8 preceding)
),
breakdowns as (
    select truck_id, opened_date as breakdown_date
    from {{ ref('stg_work_orders') }}
    where wo_type = 'breakdown'
)
select
    f.date,
    f.truck_id,
    f.model,
    f.age_years,
    f.hours_since_service,
    f.engine_temp_3d,
    f.vibration_3d,
    f.oil_pressure_3d,
    f.fuel_per_hour_3d,
    f.engine_temp_3d   - f.engine_temp_baseline   as engine_temp_delta,
    f.vibration_3d     - f.vibration_baseline     as vibration_delta,
    f.oil_pressure_3d  - f.oil_pressure_baseline  as oil_pressure_delta,
    f.fuel_per_hour_3d - f.fuel_per_hour_baseline as fuel_per_hour_delta,
    date_diff('day', f.date, b.breakdown_date)    as days_to_next_breakdown,
    coalesce(date_diff('day', f.date, b.breakdown_date) <= 7, false)::int as breakdown_next_7d
from features f
asof left join breakdowns b
    on f.truck_id = b.truck_id and b.breakdown_date > f.date
where f.status = 'operating'
  and f.engine_temp_baseline is not null
