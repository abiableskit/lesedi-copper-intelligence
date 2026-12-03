"""Fuel, logistics and finance calculations, kept as small pure functions so they can be tested."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

# ---------------------------------------------------------------- fuel


def safety_stock(daily_use_mean: float, daily_use_sd: float, lead_mean: float, lead_sd: float,
                 service_level: float = 0.99) -> float:
    """Safety stock when both demand and supplier lead time vary (standard inventory formula)."""
    # z is how many standard deviations of cover I want: 99% service level means running out on about 1 cycle in 100.
    # The square root combines two risks: using more diesel than usual, and the delivery taking longer than usual.
    z = stats.norm.ppf(service_level)
    return z * math.sqrt(lead_mean * daily_use_sd**2 + daily_use_mean**2 * lead_sd**2)


def reorder_point(daily_use_mean: float, daily_use_sd: float, lead_mean: float, lead_sd: float,
                  service_level: float = 0.99) -> float:
    return daily_use_mean * lead_mean + safety_stock(daily_use_mean, daily_use_sd, lead_mean, lead_sd, service_level)


def forecast_consumption(daily: pd.Series, horizon: int = 30) -> pd.DataFrame:
    """Forecast daily diesel use with Holt-Winters (weekly seasonality) plus a 90% interval."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    series = daily.asfreq("D").interpolate()
    model = ExponentialSmoothing(series, trend="add", seasonal="add", seasonal_periods=7).fit()
    fc = model.forecast(horizon)
    resid_sd = float(np.std(model.resid))
    return pd.DataFrame({"forecast": fc, "low": fc - 1.645 * resid_sd, "high": fc + 1.645 * resid_sd})

# ---------------------------------------------------------------- logistics


def delay_drivers(shipments: pd.DataFrame) -> pd.DataFrame:
    """OLS of transit hours on transporter, Monday departure and month-end: the hours each factor adds."""
    import statsmodels.formula.api as smf
    df = shipments.dropna(subset=["transit_h"]).copy()
    df["monday"] = (df["departure_day"] == "Monday").astype(int)
    df["month_end"] = df["is_month_end"].astype(int)
    model = smf.ols("transit_h ~ C(transporter, Treatment('Transporter D')) + monday + month_end", data=df).fit()
    ci = model.conf_int()
    out = pd.DataFrame({"hours": model.params, "low": ci[0], "high": ci[1], "p_value": model.pvalues}).drop("Intercept")
    out.index = (out.index.str.replace(r"C\(transporter, Treatment\('Transporter D'\)\)\[T\.", "", regex=True)
                 .str.replace("]", "", regex=False)
                 .str.replace("monday", "Monday departure").str.replace("month_end", "Month-end departure"))
    return out


def reallocation_scenario(scorecard: pd.DataFrame, from_tr: str, to_shares: dict[str, float], moved_share: float) -> dict:
    """Move `moved_share` of one transporter's volume to others; return new network on-time % and cost/dmt."""
    sc = scorecard.set_index("transporter").copy()
    share = sc["volume_share_pct"] / 100
    moved = share[from_tr] * moved_share
    new = share.copy()
    new[from_tr] -= moved
    for tr, frac in to_shares.items():
        new[tr] += moved * frac
    return {
        "on_time_before": float((share * sc["on_time_pct"]).sum()),
        "on_time_after": float((new * sc["on_time_pct"]).sum()),
        "cost_per_dmt_before": float((share * sc["cost_bwp_per_dmt"]).sum()),
        "cost_per_dmt_after": float((new * sc["cost_bwp_per_dmt"]).sum()),
    }

# ---------------------------------------------------------------- finance


def ebitda(payable_t: float, price_usd_t: float, usd_bwp: float, tc_rc_usd: float, costs_bwp: float,
           royalty_rate: float = 0.05) -> float:
    """Annual EBITDA in BWP from the main drivers."""
    gross_bwp = payable_t * price_usd_t * usd_bwp
    return gross_bwp - tc_rc_usd * usd_bwp - royalty_rate * gross_bwp - costs_bwp


def sensitivity(base: dict, shocks: dict[str, float], fuel_cost_bwp: float = 0.0) -> pd.DataFrame:
    """EBITDA change when each driver moves up/down by its shock, holding the rest at base (a tornado).

    `base` holds the arguments of `ebitda`. The special driver "diesel" shocks only the fuel part
    (`fuel_cost_bwp`) of operating costs.
    """
    base_value = ebitda(**base)
    rows = []
    for driver, shock in shocks.items():
        if driver == "diesel":
            lo = ebitda(**{**base, "costs_bwp": base["costs_bwp"] - fuel_cost_bwp * shock})
            hi = ebitda(**{**base, "costs_bwp": base["costs_bwp"] + fuel_cost_bwp * shock})
        else:
            lo = ebitda(**{**base, driver: base[driver] * (1 - shock)})
            hi = ebitda(**{**base, driver: base[driver] * (1 + shock)})
        rows.append({"driver": driver, "down": lo - base_value, "up": hi - base_value})
    df = pd.DataFrame(rows)
    df["range"] = (df["up"] - df["down"]).abs()
    return df.sort_values("range")


def simulate_copper_prices(last_price: float, annual_vol: float, months: int, n_paths: int, seed: int = 0,
                           annual_drift: float = 0.0) -> np.ndarray:
    """Monthly copper-price paths (geometric Brownian motion). Shape: (n_paths, months)."""
    rng = np.random.default_rng(seed)
    dt = 1 / 12
    # Each month's price change is random; I simulate thousands of paths so finance sees a range, not one guess.
    shocks = rng.normal((annual_drift - annual_vol**2 / 2) * dt, annual_vol * math.sqrt(dt), (n_paths, months))
    return last_price * np.exp(np.cumsum(shocks, axis=1))


def cash_forecast(price_paths: np.ndarray, payable_t_month: float, usd_bwp: float, tc_rc_usd_month: float,
                  costs_bwp_month: float, royalty_rate: float = 0.05, output_sd: float = 0.0,
                  cost_sd: float = 0.0, seed: int = 0) -> pd.DataFrame:
    """Monthly EBITDA percentiles (P10/P50/P90) across simulated scenarios.

    Each scenario follows one copper-price path; `output_sd` and `cost_sd` add month-to-month
    uncertainty in copper produced and in operating costs (as a share, e.g. 0.05 = 5%).
    """
    rng = np.random.default_rng(seed)
    output = payable_t_month * rng.normal(1, output_sd, price_paths.shape) if output_sd else payable_t_month
    costs = costs_bwp_month * rng.normal(1, cost_sd, price_paths.shape) if cost_sd else costs_bwp_month
    gross = output * price_paths * usd_bwp
    e = gross - tc_rc_usd_month * usd_bwp - royalty_rate * gross - costs
    return pd.DataFrame({
        "p10": np.percentile(e, 10, axis=0), "p50": np.percentile(e, 50, axis=0), "p90": np.percentile(e, 90, axis=0),
        "prob_negative": (e < 0).mean(axis=0),
    })


def breakeven_price(costs_bwp: float, tc_rc_usd: float, payable_t: float, usd_bwp: float,
                    royalty_rate: float = 0.05) -> float:
    """Copper price (USD/t) at which EBITDA is zero."""
    return (costs_bwp / usd_bwp + tc_rc_usd) / (payable_t * (1 - royalty_rate))
