-- Measured closing stock should equal opening + deliveries - dispensed, within 1% of the
-- tank capacity (dip measurements have small errors). A bigger gap means fuel is
-- unaccounted for: a leak, theft or a missing record.
select date, opening_stock_litres, delivered_litres, dispensed_litres, closing_stock_litres
from {{ ref('fct_fuel_daily') }}
where closing_stock_litres is not null
  and abs(opening_stock_litres + delivered_litres - dispensed_litres - closing_stock_litres) > 0.01 * 1600000
