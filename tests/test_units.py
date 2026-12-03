"""Unit tests: ingestion validation, the task graph, and the analysis maths."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from analytics import maintenance as m
from analytics import operations as ops
from pipeline.ingest import parse_date, validate_telemetry
from pipeline.run import Task, topological_order

# ---------------------------------------------------------------- ingestion


def _row(**kw):
    base = {"date": "2024-08-01", "truck_id": "HT-01", "status": "operating", "operating_hours": 18.0,
            "engine_temp_c": 90.0, "vibration_mm_s": 4.5, "oil_pressure_kpa": 380.0, "fuel_litres": 1100.0,
            "loads": 13, "tonnes_hauled": 1100.0}
    return {**base, **kw}


def test_parse_date_accepts_both_export_formats():
    assert parse_date("2024-08-03") == pd.Timestamp("2024-08-03")
    assert parse_date("03/08/2024") == pd.Timestamp("2024-08-03")  # day first
    assert parse_date("not a date") is None
    assert parse_date(None) is None


def test_validate_telemetry_normalises_and_quarantines():
    df = pd.DataFrame([
        _row(),
        _row(truck_id="ht-02", date="02/08/2024"),     # lowercase id, day-first date: fixed
        _row(engine_temp_c=999.0),                      # sensor glitch
        _row(fuel_litres=-50.0),                        # impossible reading
        _row(status="parked"),                          # unknown status
        _row(truck_id="XX-9"),                          # unknown truck
        _row(engine_temp_c=None, status="down"),        # missing sensor is fine
    ])
    good, bad = validate_telemetry(df)
    assert len(good) == 3 and len(bad) == 4
    assert set(good["truck_id"]) == {"HT-01", "HT-02"}
    assert str(good.iloc[1]["date"]) == "2024-08-02"
    assert sorted(r for _, r in bad) == ["engine_temp_c out of range", "fuel_litres out of range",
                                         "unknown status", "unknown truck id"]

# ---------------------------------------------------------------- task graph


def test_topological_order_puts_upstream_first():
    tasks = {t.name: t for t in [Task("a", lambda: None), Task("b", lambda: None, ["a"]),
                                 Task("c", lambda: None, ["b", "a"]), Task("d", lambda: None, ["b"])]}
    assert topological_order(tasks, ["c", "d"]) == ["a", "b", "c", "d"]


def test_topological_order_rejects_cycles_and_unknown_tasks():
    tasks = {t.name: t for t in [Task("a", lambda: None, ["b"]), Task("b", lambda: None, ["a"])]}
    with pytest.raises(ValueError, match="cycle"):
        topological_order(tasks, ["a"])
    with pytest.raises(KeyError):
        topological_order(tasks, ["zzz"])

# ---------------------------------------------------------------- fuel


def test_safety_stock_matches_hand_calculation():
    # z(99%) = 2.3263; sqrt(4 * 1000^2 + 50000^2 * 1^2) = 50039.98
    ss = ops.safety_stock(50_000, 1_000, 4, 1, 0.99)
    assert ss == pytest.approx(2.3263479 * math.sqrt(4 * 1000**2 + 50_000**2), rel=1e-6)
    assert ops.reorder_point(50_000, 1_000, 4, 1, 0.99) == pytest.approx(200_000 + ss)


def test_safety_stock_is_zero_without_variation():
    assert ops.safety_stock(50_000, 0, 4, 0) == 0

# ---------------------------------------------------------------- finance

BASE = {"payable_t": 60_000, "price_usd_t": 9_000, "usd_bwp": 13.5, "tc_rc_usd": 25e6, "costs_bwp": 2.5e9}


def test_ebitda_is_zero_at_breakeven_price():
    be = ops.breakeven_price(BASE["costs_bwp"], BASE["tc_rc_usd"], BASE["payable_t"], BASE["usd_bwp"])
    assert ops.ebitda(**{**BASE, "price_usd_t": be}) == pytest.approx(0, abs=1)


def test_sensitivity_price_shock_is_symmetric_and_diesel_only_moves_fuel():
    t = ops.sensitivity(BASE, {"price_usd_t": 0.1, "diesel": 0.2}, fuel_cost_bwp=300e6).set_index("driver")
    assert t.loc["price_usd_t", "up"] == pytest.approx(-t.loc["price_usd_t", "down"])
    gross = BASE["payable_t"] * BASE["price_usd_t"] * BASE["usd_bwp"]
    assert t.loc["price_usd_t", "up"] == pytest.approx(0.1 * gross * 0.95)  # royalty takes 5%
    assert t.loc["diesel", "up"] == pytest.approx(-0.2 * 300e6)


def test_price_simulation_is_reproducible_and_cash_percentiles_ordered():
    a = ops.simulate_copper_prices(9_000, 0.2, 6, 2_000, seed=1)
    b = ops.simulate_copper_prices(9_000, 0.2, 6, 2_000, seed=1)
    assert a.shape == (2_000, 6) and np.array_equal(a, b) and (a > 0).all()
    fc = ops.cash_forecast(a, 5_000, 13.5, 2e6, 200e6)
    assert (fc["p10"] <= fc["p50"]).all() and (fc["p50"] <= fc["p90"]).all()
    assert fc["prob_negative"].between(0, 1).all()

# ---------------------------------------------------------------- logistics


def test_reallocation_scenario_moves_volume_and_weights_kpis():
    sc = pd.DataFrame({"transporter": ["X", "Y"], "volume_share_pct": [50.0, 50.0],
                       "on_time_pct": [70.0, 90.0], "cost_bwp_per_dmt": [1000.0, 1200.0]})
    r = ops.reallocation_scenario(sc, "X", {"Y": 1.0}, 0.5)  # X: 25%, Y: 75%
    assert r["on_time_before"] == pytest.approx(80.0)
    assert r["on_time_after"] == pytest.approx(0.25 * 70 + 0.75 * 90)
    assert r["cost_per_dmt_after"] == pytest.approx(0.25 * 1000 + 0.75 * 1200)

# ---------------------------------------------------------------- predictive maintenance


def _toy_test_set():
    # two trucks over 10 days; truck A breaks down on day 9
    rows = []
    for truck in ("A", "B"):
        for d in range(10):
            date = pd.Timestamp("2025-07-01") + pd.Timedelta(days=d)
            dtb = (8 - d) if truck == "A" and d < 8 else np.nan
            rows.append({"date": date, "truck_id": truck, "days_to_next_breakdown": dtb,
                         m.LABEL: int(truck == "A" and 1 <= dtb <= 7 if not np.isnan(dtb) else 0)})
    return pd.DataFrame(rows)


def test_daily_alerts_flags_k_trucks_per_day():
    t = _toy_test_set()
    scores = pd.Series(np.where(t["truck_id"] == "A", 0.9, 0.1), index=t.index)
    alerts = m.daily_alerts(t, scores, per_day=1)
    assert len(alerts) == 10 and set(alerts["truck_id"]) == {"A"}


def test_breakdowns_caught_requires_early_warning():
    t = _toy_test_set()
    good = m.breakdowns_caught(t, m.daily_alerts(t, pd.Series(np.where(t["truck_id"] == "A", .9, .1), index=t.index), 1))
    assert good["breakdowns"] == 1 and good["caught"] == 1
    # flagging only truck B never catches A's breakdown
    bad = m.breakdowns_caught(t, m.daily_alerts(t, pd.Series(np.where(t["truck_id"] == "B", .9, .1), index=t.index), 1))
    assert bad["caught"] == 0


def test_savings_estimate():
    s = m.savings_estimate(10, breakdown_cost=100_000, planned_cost=40_000, breakdown_hours=50, planned_hours=15,
                           tonnes_per_hour=60)
    assert s == {"repair_cost_saved_bwp": 600_000, "downtime_hours_saved": 350, "extra_tonnes_moved": 21_000}

# ---------------------------------------------------------------- market basket analysis
from analytics import basket as mb  # noqa: E402

TOY = [frozenset(b) for b in (
    {"pads", "fluid"}, {"pads", "fluid"}, {"pads", "fluid", "disc"}, {"pads"}, {"oil", "filter"},
    {"oil", "filter"}, {"oil"}, {"filter", "pads"},
)]  # 8 baskets


def test_frequent_itemsets_support():
    fi = mb.frequent_itemsets(TOY, min_support=0.2, max_size=3)
    assert fi[frozenset({"pads"})] == pytest.approx(5 / 8)
    assert fi[frozenset({"pads", "fluid"})] == pytest.approx(3 / 8)
    assert frozenset({"pads", "fluid", "disc"}) not in fi  # 1/8 is below 20%


def test_association_rules_confidence_and_lift():
    rules = mb.association_rules(mb.frequent_itemsets(TOY, 0.2), min_confidence=0.0).set_index(["antecedent", "consequent"])
    r = rules.loc[("fluid", "pads")]
    assert r["confidence"] == pytest.approx(1.0)                 # every fluid basket has pads
    assert r["lift"] == pytest.approx(1.0 / (5 / 8))             # pads appear in 5 of 8 baskets
    assert rules.loc[("pads", "fluid"), "confidence"] == pytest.approx(3 / 5)
    # lift is symmetric
    assert rules.loc[("oil", "filter"), "lift"] == pytest.approx(rules.loc[("filter", "oil"), "lift"])


def test_kits_and_first_time_complete_rate():
    rules = mb.association_rules(mb.frequent_itemsets(TOY, 0.2), min_confidence=0.0)
    kits = mb.recommend_kits(rules, min_confidence=0.6, min_lift=1.2)
    assert kits["fluid"] == ["pads"] and "filter" in kits["oil"]
    # with the oil kit, both oil+filter jobs and the oil-only job are complete
    assert mb.kit_coverage(TOY, {"oil": ["filter"]}) == pytest.approx(1.0)
    assert mb.kit_coverage(TOY, {"oil": []}) == pytest.approx(1 / 3)


def test_lead_time_risk_flags_slow_parts():
    rules = mb.association_rules(mb.frequent_itemsets(TOY, 0.1), min_confidence=0.0)
    catalog = pd.DataFrame({"part_no": ["pads", "fluid", "disc", "oil", "filter"], "description": list("abcde"),
                            "unit_cost_bwp": [1] * 5, "lead_time_days": [30, 2, 40, 2, 2]})
    risk = mb.lead_time_risk(rules, catalog, min_confidence=0.5, min_lead_days=21)
    assert set(risk["consequent"]) <= {"pads", "disc"} and ("fluid", "pads") in set(zip(risk.antecedent, risk.consequent))

# ---------------------------------------------------------------- model comparison


def _synthetic_health(n_days=420, trucks=12, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for t in range(trucks):
        for d in range(n_days):
            risk = rng.random() < 0.12
            row = {f: rng.normal() for f in m.FEATURES}
            row["vibration_3d"] += 2.5 * risk          # a learnable signal
            row.update(date=pd.Timestamp("2024-01-01") + pd.Timedelta(days=d), truck_id=f"T{t}", **{m.LABEL: int(risk)})
            rows.append(row)
    return pd.DataFrame(rows)


def test_walk_forward_cv_never_trains_on_the_future():
    df = _synthetic_health()
    cv = m.time_series_cv(df, folds=3, fold_months=2)
    assert set(cv["model"]) == set(m.make_models())
    assert cv.groupby("model").size().eq(3).all()
    # each later fold trains on more history (expanding window)
    sizes = cv[cv["model"] == cv["model"].iloc[0]]["train_rows"].tolist()
    assert sizes == sorted(sizes)
    assert (cv["roc_auc"] > 0.8).all()  # all models find the planted signal
    summary = m.cv_summary(cv)
    assert list(summary.columns[:2]) == ["mean_avg_precision", "std_avg_precision"]


def test_roc_points_span_zero_to_one():
    t = pd.DataFrame({m.LABEL: [0, 0, 1, 1]})
    pts = m.roc_points(t, pd.Series([0.1, 0.4, 0.35, 0.8]))
    assert pts["fpr"].iloc[0] == 0 and pts["tpr"].iloc[-1] == 1


def test_cash_forecast_output_and_cost_uncertainty_widen_the_range():
    paths = ops.simulate_copper_prices(9_000, 0.2, 6, 4_000, seed=3)
    narrow = ops.cash_forecast(paths, 5_000, 13.5, 2e6, 200e6)
    wide = ops.cash_forecast(paths, 5_000, 13.5, 2e6, 200e6, output_sd=0.08, cost_sd=0.05, seed=1)
    assert ((wide["p90"] - wide["p10"]) > (narrow["p90"] - narrow["p10"])).all()
    assert wide["p50"].values == pytest.approx(narrow["p50"].values, rel=0.05)
