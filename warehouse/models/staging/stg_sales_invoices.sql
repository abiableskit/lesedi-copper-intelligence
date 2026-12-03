-- Staging: copper sales invoices with proper dates and a month column.
select
    invoice_id,
    invoice_date::date                                 as invoice_date,
    date_trunc('month', invoice_date::date)::date      as month,
    dry_tonnes, contained_copper_t, payable_copper_t,
    price_usd_per_t, treatment_charge_usd, refining_charge_usd,
    net_revenue_usd,
    usd_bwp,
    net_revenue_usd * usd_bwp                           as net_revenue_bwp,
    payment_received_date::date                         as payment_received_date
from {{ source('raw', 'sales_invoices') }}
