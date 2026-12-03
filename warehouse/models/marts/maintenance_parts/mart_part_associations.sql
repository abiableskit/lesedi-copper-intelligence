-- Market basket analysis on breakdown repairs: which spare parts are used together?
-- Each breakdown work order is a "basket". For every ordered pair of parts (A -> B):
--   support    = share of baskets containing both A and B
--   confidence = P(B | A): when A is used, how often B is used too
--   lift       = confidence / P(B): >1 means A and B go together more than chance
{% set min_baskets = 5 %}
with baskets as (
    select distinct wo_id, part_no
    from {{ ref('stg_work_order_parts') }}
    where wo_type = 'breakdown'
),
n as (
    select count(distinct wo_id) as baskets from baskets
),
items as (
    select part_no, count(*) as baskets_with_item from baskets group by 1
),
pairs as (
    select a.part_no as antecedent, b.part_no as consequent, count(*) as baskets_with_both
    from baskets a
    join baskets b on a.wo_id = b.wo_id and a.part_no <> b.part_no
    group by 1, 2
    having count(*) >= {{ min_baskets }}
)
select
    p.antecedent,
    p.consequent,
    p.baskets_with_both,
    p.baskets_with_both::double / n.baskets                                   as support,
    p.baskets_with_both::double / ia.baskets_with_item                        as confidence,
    (p.baskets_with_both::double / ia.baskets_with_item)
        / (ib.baskets_with_item::double / n.baskets)                          as lift
from pairs p
cross join n
join items ia on ia.part_no = p.antecedent
join items ib on ib.part_no = p.consequent
order by lift desc, confidence desc
