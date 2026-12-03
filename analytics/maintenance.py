"""Predictive maintenance: estimate which trucks will break down in the next 7 days.

I chose 7 days because it is long enough for the workshop to plan parts and labour, and short enough for
the sensor warning signs to still be visible.

Three models are compared with walk-forward cross-validation (ROC AUC): logistic regression,
gradient boosting and a neural network (multi-layer perceptron).

Train on 2024-01 to 2025-06 and test on 2025-07 to 2025-12 (a time-based split: the
model is judged on months it has never seen, as it would be in production).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# The *_delta features compare each truck with its own normal: a change from normal is a stronger warning
# than the raw reading, because every truck runs a bit differently.
FEATURES = [
    "age_years", "hours_since_service",
    "engine_temp_3d", "vibration_3d", "oil_pressure_3d", "fuel_per_hour_3d",
    "engine_temp_delta", "vibration_delta", "oil_pressure_delta", "fuel_per_hour_delta",
]
LABEL = "breakdown_next_7d"
# I split by date, not at random: the model must be judged on months it has never seen, as in real use.
SPLIT_DATE = pd.Timestamp("2025-07-01")


@dataclass
class ModelResult:
    name: str
    roc_auc: float
    average_precision: float
    scores: pd.Series


def time_split(df: pd.DataFrame, split: pd.Timestamp = SPLIT_DATE) -> tuple[pd.DataFrame, pd.DataFrame]:
    # sort first: the warehouse does not guarantee row order, and some models' internal
    # validation splits depend on it, so this makes every run exactly reproducible
    df = df.dropna(subset=FEATURES).sort_values(["date", "truck_id"]).reset_index(drop=True)
    dates = pd.to_datetime(df["date"])
    return df[dates < split], df[dates >= split]


def make_models(seed: int = 0) -> dict:
    """The three candidate models: a simple baseline, a tree ensemble and a neural network."""
    return {
        # The simple model every other model has to beat.
        "Logistic regression (baseline)": make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
        # Usually the strongest method on tables of sensor numbers; learning_rate and max_leaf_nodes keep it from overfitting.
        "Gradient boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                            random_state=seed),
        # a multi-layer perceptron: two hidden layers learn non-linear patterns across the sensor signals
        "Neural network (MLP)": make_pipeline(
            StandardScaler(),
            MLPClassifier(hidden_layer_sizes=(32, 16), alpha=1e-3, learning_rate_init=1e-3, max_iter=400,
                          early_stopping=True, n_iter_no_change=15, random_state=seed)),
    }


def time_series_cv(train: pd.DataFrame, folds: int = 4, fold_months: int = 3, seed: int = 0) -> pd.DataFrame:
    """Walk-forward cross-validation inside the training period.

    For each fold the model trains on everything before a 3-month window and is scored (ROC AUC)
    on that window, so it is always judged on the future, never on the past. Random K-fold
    would leak future information into training for time-ordered data like this.
    """
    dates = pd.to_datetime(train["date"])
    end = dates.max() + pd.Timedelta(days=1)
    rows = []
    for k in range(folds, 0, -1):
        val_start = end - pd.DateOffset(months=fold_months * k)
        val_end = val_start + pd.DateOffset(months=fold_months)
        tr, va = train[dates < val_start], train[(dates >= val_start) & (dates < val_end)]
        for name, model in make_models(seed).items():
            model.fit(tr[FEATURES], tr[LABEL])
            scores = model.predict_proba(va[FEATURES])[:, 1]
            rows.append({"fold": f"{val_start:%b %Y}–{(val_end - pd.Timedelta(days=1)):%b %Y}", "model": name,
                         "train_rows": len(tr), "roc_auc": roc_auc_score(va[LABEL], scores),
                         "avg_precision": average_precision_score(va[LABEL], scores)})
    return pd.DataFrame(rows)


def cv_summary(cv: pd.DataFrame) -> pd.DataFrame:
    """Mean and spread of each metric across folds, best model first.

    Models are ranked by average precision: breakdowns are rare (~13% of truck-days), and
    average precision rewards ranking the few real failures at the very top, which is what
    a daily inspection list needs. ROC AUC is reported alongside.
    """
    g = cv.groupby("model")
    return pd.DataFrame({
        "mean_avg_precision": g["avg_precision"].mean(), "std_avg_precision": g["avg_precision"].std(),
        "mean_roc_auc": g["roc_auc"].mean(), "std_roc_auc": g["roc_auc"].std(), "worst_fold_auc": g["roc_auc"].min(),
    }).sort_values("mean_avg_precision", ascending=False)


def train_models(train: pd.DataFrame, test: pd.DataFrame, seed: int = 0) -> dict[str, ModelResult]:
    out = {}
    for name, model in make_models(seed).items():
        model.fit(train[FEATURES], train[LABEL])
        scores = pd.Series(model.predict_proba(test[FEATURES])[:, 1], index=test.index)
        out[name] = ModelResult(name, roc_auc_score(test[LABEL], scores),
                                average_precision_score(test[LABEL], scores), scores)
    return out


def roc_points(test: pd.DataFrame, scores: pd.Series) -> pd.DataFrame:
    """False- and true-positive rates for an ROC curve."""
    fpr, tpr, _ = roc_curve(test[LABEL], scores)
    return pd.DataFrame({"fpr": fpr, "tpr": tpr})


def daily_alerts(test: pd.DataFrame, scores: pd.Series, per_day: int) -> pd.DataFrame:
    """Flag the `per_day` highest-risk trucks each day (what a maintenance planner can inspect)."""
    t = test.assign(score=scores)
    # The workshop can only inspect a few extra trucks a day, so I rank trucks within each day and take the top few.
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
    # I only count an alert raised at least 2 days early: a same-day warning is too late to plan a repair.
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


# I use this to explain to engineers *why* the model flags a truck, not just that it does.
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


__all__ = ["FEATURES", "LABEL", "time_split", "make_models", "time_series_cv", "cv_summary", "roc_points", "train_models", "daily_alerts", "breakdowns_caught",
           "savings_estimate", "feature_importance", "lift_curve", "np"]
