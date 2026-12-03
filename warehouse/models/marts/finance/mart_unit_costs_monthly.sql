-- C1 cash cost per pound of payable copper: the mining industry's standard unit-cost measure.
-- C1 = site operating costs + freight + treatment & refining charges. AISC-lite adds royalties.
with costs as (
    select month,
           sum(amount_bwp) filter (where c1_component = 'site')    as site_costs_bwp,
           sum(amount_bwp) filter (where c1_component = 'freight') as freight_bwp
    from {{ ref('fct_costs_monthly') }} group by 1
)
select
    s.month,
    s.payable_copper_t,
    s.payable_copper_t * 2204.62                                                   as payable_lb,
    s.price_usd_per_t / 2204.62                                                    as copper_price_usd_per_lb,
    s.usd_bwp,
    c.site_costs_bwp / s.usd_bwp / (s.payable_copper_t * 2204.62)                  as site_usd_per_lb,
    c.freight_bwp / s.usd_bwp / (s.payable_copper_t * 2204.62)                     as freight_usd_per_lb,
    (s.treatment_charge_usd + s.refining_charge_usd) / (s.payable_copper_t * 2204.62) as tc_rc_usd_per_lb,
    ((c.site_costs_bwp + c.freight_bwp) / s.usd_bwp + s.treatment_charge_usd + s.refining_charge_usd)
        / (s.payable_copper_t * 2204.62)                                           as c1_usd_per_lb,
    ((c.site_costs_bwp + c.freight_bwp + s.royalty_bwp) / s.usd_bwp + s.treatment_charge_usd + s.refining_charge_usd)
        / (s.payable_copper_t * 2204.62)                                           as aisc_lite_usd_per_lb
from {{ ref('fct_sales_monthly') }} s
join costs c using (month)
order by s.month
