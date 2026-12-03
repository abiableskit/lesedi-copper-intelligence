select transporter, rate_bwp_per_wmt from {{ source('raw', 'transporters') }}
