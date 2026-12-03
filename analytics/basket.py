"""Market basket analysis for maintenance spare parts.

I used the same method shops use for 'customers who bought X also bought Y'. Each breakdown work order is a basket of parts. Association rules show which parts are
needed together; the prescriptive step turns strong rules into pre-packed repair kits.

Metrics for a rule A -> B (A and B can be sets of parts):
  support    = share of baskets containing A and B
  confidence = share of baskets with A that also contain B   (P(B | A))
  lift       = confidence / support(B)                        (>1: together more than chance)
"""

from __future__ import annotations

from collections import Counter
from itertools import combinations

import pandas as pd


def baskets_from_rows(rows: pd.DataFrame, basket_col: str = "wo_id", item_col: str = "part_no") -> list[frozenset]:
    return [frozenset(g) for _, g in rows.groupby(basket_col)[item_col]]


def frequent_itemsets(baskets: list[frozenset], min_support: float, max_size: int = 3) -> dict[frozenset, float]:
    """Apriori: grow itemsets one item at a time, keeping only those above min_support.

    An itemset can only be frequent if all of its subsets are, so each round only extends
    itemsets that survived the previous one.
    """
    n = len(baskets)
    counts = Counter(item for b in baskets for item in b)
    frequent = {frozenset([i]): c / n for i, c in counts.items() if c / n >= min_support}
    current = list(frequent)
    for size in range(2, max_size + 1):
        items = sorted({i for s in current for i in s})
        # Apriori shortcut: I only build a bigger set if every smaller part of it was already frequent, which saves a lot of counting.
        candidates = {frozenset(c) for c in combinations(items, size)
                      if all(frozenset(sub) in frequent for sub in combinations(c, size - 1))}
        if not candidates:
            break
        counts = Counter()
        for b in baskets:
            for c in candidates:
                if c <= b:
                    counts[c] += 1
        current = [c for c in candidates if counts[c] / n >= min_support]
        frequent.update({c: counts[c] / n for c in current})
    return frequent


def association_rules(itemsets: dict[frozenset, float], min_confidence: float = 0.5) -> pd.DataFrame:
    rows = []
    for itemset, support in itemsets.items():
        if len(itemset) < 2:
            continue
        for k in range(1, len(itemset)):
            for antecedent in map(frozenset, combinations(sorted(itemset), k)):
                consequent = itemset - antecedent
                if antecedent not in itemsets or consequent not in itemsets:
                    continue
                confidence = support / itemsets[antecedent]
                if confidence >= min_confidence:
                    rows.append({"antecedent": " + ".join(sorted(antecedent)), "consequent": " + ".join(sorted(consequent)),
                                 "items": len(itemset), "support": support, "confidence": confidence,
                                 "lift": confidence / itemsets[consequent]})
    cols = ["antecedent", "consequent", "items", "support", "confidence", "lift"]
    return pd.DataFrame(rows, columns=cols).sort_values(["lift", "confidence"], ascending=False, ignore_index=True)


def recommend_kits(rules: pd.DataFrame, min_confidence: float = 0.6, min_lift: float = 2.0) -> dict[str, list[str]]:
    """Prescriptive step: for each 'trigger' part, the parts to pre-pack with it.

    A part joins the kit when the single-part rule trigger -> part is both confident (the part
    is usually needed) and has high lift (it is specific to this repair, not used everywhere).
    """
    # High confidence = the part is usually needed; high lift = it's specific to this repair, not used on every job.
    strong = rules[(rules["items"] == 2) & (rules["confidence"] >= min_confidence) & (rules["lift"] >= min_lift)]
    kits: dict[str, list[str]] = {}
    for trigger, g in strong.groupby("antecedent"):
        kits[trigger] = g.sort_values("confidence", ascending=False)["consequent"].tolist()
    return kits


def kit_coverage(baskets: list[frozenset], kits: dict[str, list[str]]) -> float:
    """First-time-complete rate: of the jobs that use a kit's trigger part, the share where the kit
    contained every part the job needed, so the fitter never had to go back to stores.

    Compare with `kit_coverage(baskets, {t: [] for t in kits})`: issuing only the trigger part.
    """
    hits = total = 0
    for b in baskets:
        for trigger, extras in kits.items():
            if trigger in b:
                total += 1
                hits += b <= ({trigger} | set(extras))
    return hits / total if total else 0.0


def lead_time_risk(rules: pd.DataFrame, catalog: pd.DataFrame, min_confidence: float = 0.4,
                   min_lead_days: int = 21) -> pd.DataFrame:
    """Rules where the 'also needed' part takes weeks to arrive: if it is not in stock, the truck waits."""
    pair = rules[rules["items"] == 2].merge(catalog.rename(columns={"part_no": "consequent"}), on="consequent")
    risky = pair[(pair["confidence"] >= min_confidence) & (pair["lead_time_days"] >= min_lead_days)]
    return risky.sort_values(["lead_time_days", "confidence"], ascending=False, ignore_index=True)
