-- Lift is symmetric: lift(A -> B) must equal lift(B -> A). A mismatch means the counts are wrong.
select a.antecedent, a.consequent, a.lift, b.lift as reverse_lift
from {{ ref('mart_part_associations') }} a
join {{ ref('mart_part_associations') }} b
  on a.antecedent = b.consequent and a.consequent = b.antecedent
where abs(a.lift - b.lift) > 1e-9
