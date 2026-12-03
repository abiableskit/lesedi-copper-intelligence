"""Lesedi Copper control tower: one dashboard across mining, fuel, logistics and finance.

    streamlit run dashboard/app.py

I built this for managers who will never open a notebook. Reads the dbt marts from the warehouse built by `python -m pipeline.run all`. If there is no warehouse
(e.g. a fresh deployment on Streamlit Community Cloud), the app builds it on first start.
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import config  # noqa: E402
from analytics import maintenance as m  # noqa: E402

st.set_page_config(page_title="Lesedi Copper · Control Tower", page_icon=":material/factory:", layout="wide")
COPPER, BLUE, RED, GREEN = "#b87333", "#1f5f8b", "#d9622b", "#2e8b57"


@st.cache_data
def _load(table: str, version: str) -> pd.DataFrame:
    # `version` is part of the cache key, so results from an older build of the data are never reused
    con = duckdb.connect(str(config.WAREHOUSE_PATH), read_only=True)
    try:
        return con.execute(f"select * from {table}").df()
    finally:
        con.close()


def load(table: str) -> pd.DataFrame:
    return _load(table, data_version())


def data_version() -> str:
    """Fingerprint of everything that shapes the data: the simulator, the ingestion and the dbt models.
    If any of them changes (e.g. after a git push), the warehouse is rebuilt instead of serving stale numbers."""
    import hashlib
    root = config.ROOT
    wh = root / "warehouse"
    files = [root / "sources" / "generate.py", root / "pipeline" / "ingest.py", wh / "dbt_project.yml",
             *(f for d in ("models", "macros", "tests", "seeds") for f in sorted((wh / d).rglob("*")) if f.is_file())]
    h = hashlib.sha256()
    for f in files:
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


VERSION_FILE = config.DATA_DIR / ".data_version"


def warehouse_ready() -> bool:
    if not config.WAREHOUSE_PATH.exists() or not VERSION_FILE.exists():
        return False
    if VERSION_FILE.read_text().strip() != data_version():
        return False
    try:
        con = duckdb.connect(str(config.WAREHOUSE_PATH), read_only=True)
        try:
            con.execute("select 1 from enterprise.mart_enterprise_kpis_monthly limit 1")
            return True
        finally:
            con.close()
    except duckdb.Error:
        return False


@st.cache_resource(show_spinner=False)
def ensure_warehouse(version: str) -> None:
    """On a fresh server (e.g. Streamlit Community Cloud) the data is not in the repo, so build it once:
    simulate the source systems, ingest them, and run dbt with all its data tests. cache_resource makes
    this happen once per server, even if several people open the app at the same moment."""
    if warehouse_ready():
        return
    import shutil
    from pipeline.run import task_generate, task_ingest, task_transform
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)   # start clean: stale or half-built data is never reused
    for step in (task_generate, task_ingest, task_transform):
        step()
    VERSION_FILE.write_text(data_version())


@st.cache_resource(show_spinner=False)
def breakdown_model(version: str):
    """Train the predictive-maintenance model once per data version on every day whose 7-day outcome is known."""
    feats = load("mining.feat_truck_health_daily")
    known = feats[pd.to_datetime(feats["date"]) <= pd.to_datetime(feats["date"]).max() - pd.Timedelta(days=7)]
    known = known.dropna(subset=m.FEATURES).sort_values(["date", "truck_id"])
    model = m.make_models()["Gradient boosting"]
    model.fit(known[m.FEATURES], known[m.LABEL])
    return model


if not warehouse_ready():
    with st.spinner("First start: simulating the mine's systems and building the data warehouse (about 30 seconds)…"):
        ensure_warehouse(data_version())

kpi = load("enterprise.mart_enterprise_kpis_monthly")
kpi["month"] = pd.to_datetime(kpi["month"])

st.title("Lesedi Copper · Control Tower")
st.caption("A fictional open-pit copper mine near Ghanzi, Botswana · synthetic data · all figures from the dbt warehouse")

months = kpi["month"].dt.strftime("%b %Y").tolist()
start, end = st.select_slider("Period", options=months, value=(months[-12], months[-1]))
sel = kpi[(kpi["month"] >= pd.to_datetime(start)) & (kpi["month"] <= pd.to_datetime(end))]
n = len(sel)
prev = kpi[kpi["month"] < pd.to_datetime(start)].tail(n)


def delta(cur: float, before: float, fmt: str = "{:+.1%}") -> str | None:
    if prev.empty or before == 0 or pd.isna(before):
        return None
    return fmt.format(cur / before - 1)


overview, mining, fuel, logistics, finance = st.tabs([":material/dashboard: Overview", ":material/construction: Mining", ":material/local_gas_station: Fuel",
                                                      ":material/local_shipping: Logistics", ":material/payments: Finance"])

# ---------------------------------------------------------------- overview
with overview:
    c = st.columns(6)
    c[0].metric("Copper produced", f"{sel.copper_produced_t.sum():,.0f} t",
                delta(sel.copper_produced_t.sum(), prev.copper_produced_t.sum()))
    c[1].metric("vs budget", f"{sel.copper_vs_target_pct.mean():.1f}%")
    c[2].metric("Fleet availability", f"{sel.physical_availability_pct.mean():.1f}%")
    c[3].metric("Shipments on time", f"{sel.shipments_on_time_pct.mean():.1f}%")
    c[4].metric("EBITDA", f"P{sel.ebitda_bwp.sum() / 1e6:,.0f}M", delta(sel.ebitda_bwp.sum(), prev.ebitda_bwp.sum()))
    c[5].metric("C1 cash cost", f"${sel.c1_usd_per_lb.mean():.2f}/lb")

    fig = go.Figure()
    fig.add_bar(x=sel["month"], y=sel["net_revenue_bwp"] / 1e6, name="Net revenue", marker_color=COPPER)
    fig.add_bar(x=sel["month"], y=sel["operating_costs_bwp"] / 1e6, name="Operating costs", marker_color="#a0aec0")
    fig.add_scatter(x=sel["month"], y=sel["ebitda_margin_pct"], name="EBITDA margin %", yaxis="y2",
                    line=dict(color=GREEN, width=3))
    fig.update_layout(title="Revenue, costs and margin (P million)", barmode="group", height=380,
                      yaxis2=dict(overlaying="y", side="right", ticksuffix="%", tickformat=".0f", showgrid=False),
                      legend=dict(orientation="h", y=1.12))
    st.plotly_chart(fig, width="stretch")

    st.subheader("Alerts")
    alerts = []
    if sel.min_diesel_days_of_cover.min() < 7:
        m = sel.loc[sel.min_diesel_days_of_cover.idxmin()]
        alerts.append((":material/local_gas_station:", f"Diesel fell to **{m.min_diesel_days_of_cover:.1f} days of cover** in {m.month:%B %Y} (policy: 7 days)."))
    low_cu = sel[sel.copper_vs_target_pct < 95]
    if len(low_cu):
        alerts.append((":material/construction:", f"Copper was more than 5% below budget in **{len(low_cu)} month(s)**: "
                      + ", ".join(low_cu.month.dt.strftime("%b %Y")) + "."))
    late = sel[sel.shipments_on_time_pct < 82]
    if len(late):
        alerts.append((":material/local_shipping:", f"On-time delivery dropped below 82% in **{len(late)} month(s)**."))
    if sel.ebitda_margin_pct.iloc[-1] < sel.ebitda_margin_pct.iloc[0] - 5:
        alerts.append((":material/payments:", f"EBITDA margin fell from **{sel.ebitda_margin_pct.iloc[0]:.0f}%** to **{sel.ebitda_margin_pct.iloc[-1]:.0f}%** over the period."))
    if alerts:
        for icon, message in alerts:
            st.warning(message, icon=icon)
    else:
        st.success("No alerts for this period.", icon=":material/check_circle:")

# ---------------------------------------------------------------- mining
with mining:
    prod = load("mining.mart_production_monthly")
    prod["month"] = pd.to_datetime(prod["month"])
    p = prod[prod["month"].between(sel.month.min(), sel.month.max())]
    left, right = st.columns(2)
    fig = go.Figure()
    fig.add_bar(x=p["month"], y=p["copper_t"], name="Actual", marker_color=COPPER)
    fig.add_scatter(x=p["month"], y=p["copper_target_t"], name="Budget", line=dict(color=BLUE, width=3))
    fig.update_layout(title="Copper produced vs budget (t)", height=360, legend=dict(orientation="h", y=1.12))
    left.plotly_chart(fig, width="stretch")
    eff = p[["volume_effect_t", "grade_effect_t", "recovery_effect_t"]].sum().rename(
        {"volume_effect_t": "Tonnes milled", "grade_effect_t": "Ore grade", "recovery_effect_t": "Recovery"})
    fig = px.bar(x=eff.values, y=eff.index, orientation="h", title="What drove the variance vs budget (t copper)",
                 color=eff.values > 0, color_discrete_map={True: GREEN, False: RED})
    fig.update_layout(showlegend=False, height=360, xaxis_title="", yaxis_title="")
    right.plotly_chart(fig, width="stretch")

    st.subheader("Truck health: highest predicted breakdown risk")
    feats = load("mining.feat_truck_health_daily")
    latest_day = feats["date"].max()
    latest = feats[feats["date"] == latest_day].dropna(subset=m.FEATURES).copy()
    latest["breakdown_risk_7d"] = breakdown_model(data_version()).predict_proba(latest[m.FEATURES])[:, 1]
    top = latest.sort_values("breakdown_risk_7d", ascending=False).head(8)
    top = top.assign(breakdown_risk_7d=(top["breakdown_risk_7d"] * 100).round(0).astype(int).astype(str) + "%")
    st.dataframe(top[["truck_id", "model", "age_years", "hours_since_service", "vibration_delta", "engine_temp_delta",
                      "oil_pressure_delta", "breakdown_risk_7d"]].round(2), hide_index=True, width="stretch")
    st.caption(f"{pd.to_datetime(latest_day):%d %b %Y}: risk of a breakdown in the next 7 days from the gradient-boosting model "
               "chosen by cross-validation, trained on all days whose outcome is already known. The maintenance planner would "
               "inspect the top 3. Model comparison and evaluation: notebooks/01_mining_operations.ipynb.")

# ---------------------------------------------------------------- fuel
with fuel:
    fd = load("fuel.fct_fuel_daily")
    fd["date"] = pd.to_datetime(fd["date"])
    f = fd[fd["date"].between(sel.month.min(), sel.month.max() + pd.offsets.MonthEnd(0))]
    c = st.columns(4)
    c[0].metric("Diesel used", f"{f.dispensed_litres.sum() / 1e6:,.1f} M litres")
    c[1].metric("Diesel cost", f"P{f.delivered_cost_bwp.sum() / 1e6:,.0f}M")
    c[2].metric("Litres per tonne moved", f"{f.fleet_litres_per_tonne.mean():.2f}")
    c[3].metric("Lowest days of cover", f"{f.days_of_cover.min():.1f}")
    fig = px.line(f, x="date", y="days_of_cover", title="Diesel days of cover")
    fig.add_hline(y=7, line_dash="dash", line_color=RED, annotation_text="7-day policy")
    fig.update_traces(line_color=BLUE, connectgaps=True)
    fig.update_layout(height=340, xaxis_title="", yaxis_title="days")
    st.plotly_chart(fig, width="stretch")
    dl = load("fuel.fct_fuel_deliveries")
    st.dataframe(dl.groupby("supplier").agg(deliveries=("delivery_id", "count"), litres=("litres", "sum"),
                                            avg_lead_days=("lead_time_days", "mean"),
                                            avg_price=("price_bwp_per_litre", "mean")).round(2), width="stretch")

# ---------------------------------------------------------------- logistics
with logistics:
    sc = load("logistics.mart_transporter_scorecard")
    lm = load("logistics.mart_logistics_monthly")
    lm["month"] = pd.to_datetime(lm["month"])
    l = lm[lm["month"].between(sel.month.min(), sel.month.max())]
    c = st.columns(4)
    c[0].metric("Shipments", f"{l.shipments.sum():,}")
    c[1].metric("Copper shipped", f"{l.copper_shipped_t.sum():,.0f} t")
    c[2].metric("On time (28 h)", f"{l.on_time_pct.mean():.1f}%")
    c[3].metric("Avg border dwell", f"{l.avg_border_dwell_h.mean():.1f} h")
    left, right = st.columns(2)
    fig = px.scatter(sc, x="cost_bwp_per_dmt", y="on_time_pct", size="shipments", text="transporter",
                     title="Transporters: cost vs reliability", color_discrete_sequence=[COPPER])
    fig.update_traces(textposition="top center")
    fig.update_layout(height=380, xaxis_title="P per dry tonne", yaxis_title="% on time")
    left.plotly_chart(fig, width="stretch")
    right.dataframe(sc.set_index("transporter")[["shipments", "on_time_pct", "avg_transit_h", "avg_border_dwell_h",
                                                 "en_route_breakdowns", "cost_bwp_per_dmt", "cost_bwp_per_on_time_dmt"]],
                    width="stretch", height=380)

# ---------------------------------------------------------------- finance
with finance:
    uc = load("finance.mart_unit_costs_monthly")
    uc["month"] = pd.to_datetime(uc["month"])
    u = uc[uc["month"].between(sel.month.min(), sel.month.max())]
    fig = go.Figure()
    for col, name, color in [("site_usd_per_lb", "Site costs", BLUE), ("freight_usd_per_lb", "Freight", "#a0aec0"),
                             ("tc_rc_usd_per_lb", "Smelter charges", COPPER)]:
        fig.add_bar(x=u["month"], y=u[col], name=name, marker_color=color)
    fig.add_scatter(x=u["month"], y=u["copper_price_usd_per_lb"], name="Copper price", line=dict(color="black", width=3))
    fig.update_layout(barmode="stack", title="C1 cash cost vs copper price (US$/lb)", height=380,
                      legend=dict(orientation="h", y=1.12))
    st.plotly_chart(fig, width="stretch")
    costs = load("finance.fct_costs_monthly")
    costs["month"] = pd.to_datetime(costs["month"])
    cc = costs[costs["month"].between(sel.month.min(), sel.month.max())].groupby("cost_centre")["amount_bwp"].sum()
    fig = px.pie(values=cc.values, names=cc.index.str.title(), hole=0.5, title="Operating costs by cost centre")
    fig.update_layout(height=360)
    st.plotly_chart(fig, width="stretch")
