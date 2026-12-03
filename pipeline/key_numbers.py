"""Recompute the headline figures quoted in the README and check they still match the data.

    python -m pipeline.key_numbers              # print the figures (and save docs/key_numbers.json)
    python -m pipeline.key_numbers --check      # fail if README.md quotes a figure that no longer matches

I added this after realising the numbers I quote in text can silently go out of date. The notebooks compute their numbers live, but the README (and the portfolio site and CV) quote
them as text. Running this in CI after the full pipeline catches any drift.
"""

from __future__ import annotations

import argparse
import json
import sys

import duckdb
import pandas as pd

from . import config


def compute() -> dict[str, str]:
    from analytics import basket as mb
    from analytics import maintenance as m

    con = duckdb.connect(str(config.WAREHOUSE_PATH), read_only=True)
    q = lambda sql: con.execute(sql).df()  # noqa: E731
    k: dict[str, str] = {}

    # data platform
    results_file = config.DBT_DIR / "target" / "run_results.json"
    k["dbt_tests"] = str(sum(r["unique_id"].startswith("test.") for r in json.loads(results_file.read_text())["results"]))

    # mining
    prod = q("select * from mining.mart_production_monthly")
    prod["month"] = pd.to_datetime(prod["month"])
    yearly = prod.groupby(prod["month"].dt.year)["copper_t"].sum()
    k["copper_change"] = f"{yearly.iloc[1] / yearly.iloc[0] - 1:+.1%}".replace("-", "−")
    h2 = prod[prod["month"] >= "2025-07-01"]
    k["grade_effect_t"] = f"{h2['grade_effect_t'].sum():,.0f}".replace("-", "−")
    k["availability"] = f"{q('select avg(physical_availability_pct) a from mining.mart_fleet_monthly')['a'][0]:.1f}%"

    feats = q("select * from mining.feat_truck_health_daily")
    train, test = m.time_split(feats)
    chosen = m.cv_summary(m.time_series_cv(train)).index[0]
    results = m.train_models(train, test)
    pick = m.breakdowns_caught(test, m.daily_alerts(test, results[chosen].scores, 3))
    base = m.breakdowns_caught(test, m.daily_alerts(test, results["Logistic regression (baseline)"].scores, 3))
    k["chosen_model"] = chosen.lower()
    k["catch_rate"] = f"{pick['catch_rate']:.0%}"
    k["alert_precision"] = f"{pick['alert_precision']:.0%}"
    k["baseline_catch_rate"] = f"{base['catch_rate']:.0%}"

    # fuel
    fd = q("select * from fuel.fct_fuel_daily")
    k["min_days_of_cover"] = f"{fd['days_of_cover'].min():.1f} days"
    dl = q("select * from fuel.fct_fuel_deliveries where delivered_date between '2025-03-10' and '2025-04-12'")
    k["fill_rate"] = f"{dl['litres'].mean() / 38_000:.0%} full"

    # logistics
    sc = q("select * from logistics.mart_transporter_scorecard").set_index("transporter")
    k["transporter_c_on_time"] = f"{sc.loc['Transporter C', 'on_time_pct']:.0f}% on time"

    # finance
    pl = q("select year(month) y, 100 * sum(ebitda_bwp) / sum(net_revenue_bwp) m from finance.mart_pnl_monthly group by 1 order by 1")
    k["margin_change"] = f"{pl['m'][0]:.0f}% to {pl['m'][1]:.0f}%"
    k["c1_cost"] = f"${q('select avg(c1_usd_per_lb) c from finance.mart_unit_costs_monthly')['c'][0]:.2f}/lb"

    # spare parts
    rows = q("select wo_id, part_no from staging.stg_work_order_parts where wo_type = 'breakdown'")
    baskets = mb.baskets_from_rows(rows)
    rules = mb.association_rules(mb.frequent_itemsets(baskets, 0.01, 3), 0.5)
    kits = mb.recommend_kits(rules, 0.6, 2.0)
    k["breakdown_jobs"] = f"{len(baskets):,}"
    k["kit_before"] = f"{mb.kit_coverage(baskets, {t: [] for t in kits}):.0%}"
    k["kit_after"] = f"{mb.kit_coverage(baskets, kits):.0%}"
    con.close()
    return k


def near(text: str) -> list[str]:
    """The figure as computed, plus one unit either side in its last digit. Tiny floating-point
    differences between machines (e.g. 73% on a Mac, 74% on Linux) are rounding noise, not drift."""
    import re
    m = re.search(r"\d[\d,]*(?:\.\d+)?(?!.*\d)", text)
    if not m:
        return [text]
    raw = m.group(0)
    decimals = len(raw.split(".")[1]) if "." in raw else 0
    value, step = float(raw.replace(",", "")), 10 ** -decimals
    out = []
    for v in (value - step, value, value + step):
        fmt = f"{v:,.{decimals}f}" if "," in raw or v >= 1000 else f"{v:.{decimals}f}"
        out.append(text[:m.start()] + fmt + text[m.end():])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if README.md quotes figures that no longer match")
    args = ap.parse_args()
    numbers = compute()
    out = config.ROOT / "docs" / "key_numbers.json"
    out.write_text(json.dumps(numbers, indent=2) + "\n")
    for name, value in numbers.items():
        print(f"  {name:<22} {value}")
    if args.check:
        readme = (config.ROOT / "README.md").read_text().replace("-", "−")
        skip = {"chosen_model"}
        missing = [f"{n} = {v}" for n, v in numbers.items()
                   if n not in skip and not any(c in readme for c in near(v.replace("-", "−")))]
        if missing:
            print("\nREADME.md is out of date. These figures are not quoted as computed:\n  " + "\n  ".join(missing))
            sys.exit(1)
        print("\nREADME.md matches the data.")


if __name__ == "__main__":
    main()
