-- The contracted rate for each haulage company, used to compare price against reliability.
select transporter, rate_bwp_per_wmt from {{ source('raw', 'transporters') }}
