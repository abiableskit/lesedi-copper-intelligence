select date::date as date, lme_copper_usd_per_t, usd_bwp
from {{ source('raw', 'market_daily') }}
