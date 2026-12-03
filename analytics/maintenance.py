"""Predictive maintenance: estimate which trucks will break down in the next 7 days.

Train on 2024-01 to 2025-06 and test on 2025-07 to 2025-12 (a time-based split: the
model is judged on months it has never seen, as it would be in production).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

FEATURES = [
    "age_years", "hours_since_service",
    "engine_temp_3d", "vibration_3d", "oil_pressure_3d", "fuel_per_hour_3d",
    "engine_temp_delta", "vibration_delta", "oil_pressure_delta", "fuel_per_hour_delta",
]
LABEL = "breakdown_next_7d"
SPLIT_DATE = pd.Timestamp("2025-07-01")


@dataclass
class ModelResult:
    name: str
    roc_auc: float
    average_precision: float
    scores: pd.Series


def time_split(df: pd.DataFrame, split: pd.Timestamp = SPLIT_DATE) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.dropna(subset=FEATURES)
    dates = pd.to_datetime(df["date"])
    return df[dates < split], df[dates >= split]


def train_models(train: pd.DataFrame, test: pd.DataFrame, seed: int = 0) -> dict[str, ModelResult]:
    models = {
        "Logistic regression (baseline)": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
        "Gradient boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                            random_state=seed),
    }
    out = {}
    for name, model in models.items():
        model.fit(train[FEATURES], train[LABEL])
        scores = pd.Series(model.predict_proba(test[FEATURES])[:, 1], index=test.index)
        out[name] = ModelResult(name, roc_auc_score(test[LABEL], scores),
                                average_precision_score(test[LABEL], scores), scores)
    return out


def daily_alerts(test: pd.DataFrame, scores: pd.Series, per_day: int) -> pd.DataFrame:
    """Flag the `per_day` highest-risk trucks each day (what a maintenance planner can inspect)."""
    t = test.assign(score=scores)
    t["rank"] = t.groupby("date")["score"].rank(ascending=False, method="first")
    return t[t["rank"] <= per_day]


def breakdowns_caught(test: pd.DataFrame, alerts: pd.DataFrame, min_warning_days: int = 2) -> dict:
    """Share of real breakdowns that were flagged at least `min_warning_days` before they happened.

    Each breakdown is identified by (truck, days_to_next_breakdown counted from each day).
    A breakdown counts as caught if the truck was flagged on any day 2 to 7 days before it.
    """
    t = test.dropna(subset=["days_to_next_breakdown"]).copy()
    t["breakdown_date"] = pd.to_datetime(t["date"]) + pd.to_timedelta(t["days_to_next_breakdown"], unit="D")
    events = t[["truck_id", "breakdown_date"]].drop_duplicates()
    events = events[events["breakdown_date"] < pd.to_datetime(test["date"]).max()]
    a = alerts.dropna(subset=["days_to_next_breakdown"]).copy()
    a["breakdown_date"] = pd.to_datetime(a["date"]) + pd.to_timedelta(a["days_to_next_breakdown"], unit="D")
    a = a[a["days_to_next_breakdown"].between(min_warning_days, 7)]
    caught = events.merge(a[["truck_id", "breakdown_date"]].drop_duplicates(), how="inner")
    precision = float(alerts[LABEL].mean()) if len(alerts) else 0.0
    return {"breakdowns": len(events), "caught": len(caught),
            "catch_rate": len(caught) / len(events) if len(events) else 0.0,
            "alert_precision": precision, "alerts": len(alerts)}


def savings_estimate(caught: int, breakdown_cost: float, planned_cost: float, breakdown_hours: float,
                     planned_hours: float, tonnes_per_hour: float) -> dict:
    """Value of turning caught breakdowns into planned repairs."""
    return {
        "repair_cost_saved_bwp": caught * (breakdown_cost - planned_cost),
        "downtime_hours_saved": caught * (breakdown_hours - planned_hours),
        "extra_tonnes_moved": caught * (breakdown_hours - planned_hours) * tonnes_per_hour,
    }


def feature_importance(model_result_train: pd.DataFrame, test: pd.DataFrame, seed: int = 0) -> pd.Series:
    """Permutation importance of the gradient-boosting model (drop in ROC AUC when a feature is shuffled)."""
    from sklearn.inspection import permutation_importance
    model = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, random_state=seed)
    model.fit(model_result_train[FEATURES], model_result_train[LABEL])
    r = permutation_importance(model, test[FEATURES], test[LABEL], scoring="roc_auc", n_repeats=5, random_state=seed)
    return pd.Series(r.importances_mean, index=FEATURES).sort_values()


def lift_curve(test: pd.DataFrame, scores: pd.Series, bins: int = 10) -> pd.DataFrame:
    """Breakdown rate by risk decile (decile 10 = highest predicted risk)."""
    t = test.assign(score=scores)
    t["decile"] = pd.qcut(t["score"].rank(method="first"), bins, labels=range(1, bins + 1)).astype(int)
    return t.groupby("decile")[LABEL].mean().rename("breakdown_rate").reset_index()


__all__ = ["FEATURES", "LABEL", "time_split", "train_models", "daily_alerts", "breakdowns_caught",
           "savings_estimate", "feature_importance", "lift_curve", "np"]
