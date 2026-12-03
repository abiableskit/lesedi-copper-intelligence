-- Botswana levies a 5% royalty on the gross market value of base metals.
select
    s.*,
    s.payable_copper_t * s.price_usd_per_t                     as gross_value_usd,
    0.05 * s.payable_copper_t * s.price_usd_per_t * s.usd_bwp  as royalty_bwp,
    date_diff('day', s.invoice_date, s.payment_received_date)  as days_to_payment
from {{ ref('stg_sales_invoices') }} s
