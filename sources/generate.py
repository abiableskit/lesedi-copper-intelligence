"""Simulate the source systems of Lesedi Copper, a fictional open-pit copper mine in Botswana.

I wrote this simulator because no real mine publishes its truck sensors, maintenance, fuel, transport and
finance data together. Simulating them lets me show the whole method end to end, and I say clearly
everywhere that the data is simulated.

Five systems export data in their own formats, just like a real mine:

  fleet/        Fleet management system: trucks + daily telemetry (monthly CSV files)
  maintenance/  Maintenance system (CMMS): work orders with the spare parts used (JSON) + parts catalogue
  plant/        Processing plant: daily production + monthly budget targets (CSV)
  fuel/         Fuel management: diesel deliveries, dispensing, daily tank dips (CSV)
  logistics/    Transport management: concentrate shipments to Walvis Bay (CSV)
  finance/      ERP: monthly general-ledger costs and sales invoices (CSV)
  market/       Daily copper price (USD/t) and USD/BWP exchange rate (CSV)

The systems are linked: a truck breakdown lowers tonnes mined, which lowers copper
produced, shipped and sold. Each export also contains realistic data-quality problems
(duplicates, missing sensor values, inconsistent IDs and labels, bad readings) that the
platform has to handle.

    python -m sources.generate              # 2 years, 40 trucks -> data/landing/
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "landing"
# A fixed seed means anyone who runs this gets exactly the same data, so my results can be reproduced.
SEED = 2026
START = date(2024, 1, 1)
END = date(2025, 12, 31)

# ---------------------------------------------------------------- mine parameters
N_TRUCKS = 40
TRUCK_MODELS = [("CAT 777G", 90.0), ("Komatsu HD785-8", 91.0)]
STRIP_RATIO = 2.6                 # tonnes of waste per tonne of ore
MILL_CAPACITY_T = 13_000          # tonnes of ore per day
SERVICE_INTERVAL_H = 500          # planned service every 500 engine hours
COMPONENTS = {                    # breakdown component: (share, mean repair cost BWP)
    "engine": (0.22, 185_000), "transmission": (0.12, 220_000), "hydraulics": (0.24, 48_000),
    "tyres": (0.20, 62_000), "electrical": (0.14, 26_000), "brakes": (0.08, 38_000),
}
PLANNED_SERVICE_COST = 34_000

# fuel
TANK_CAPACITY_L = 1_600_000
REORDER_POINT_L = 750_000
ORDER_UP_TO_L = 1_400_000
TANKER_L = 38_000
FUEL_SUPPLIERS = {  # name: (share of orders, normal lead days (lo, hi), price premium BWP/L)
    "Fuel Supplier A": (0.6, (2, 4), 0.00),
    "Fuel Supplier B": (0.4, (1, 3), 0.18),
}
# I built in a supply disruption so the fuel analysis has a real stress test to find.
SHORTAGE = (date(2025, 3, 10), date(2025, 4, 5))  # regional diesel supply disruption
# regulated diesel price steps (BWP per litre, bulk)
DIESEL_PRICE_STEPS = [(date(2024, 1, 1), 13.85), (date(2024, 6, 1), 14.40), (date(2025, 2, 1), 15.10), (date(2025, 9, 1), 14.75)]

# logistics: concentrate trucked from the mine near Ghanzi via the Trans-Kalahari corridor
# (border at Mamuno / Trans-Kalahari) to the port of Walvis Bay, Namibia.
TRANSPORTERS = {  # name: (volume share, rate BWP/t, breakdown prob, border paperwork delay prob)
    "Transporter A": (0.30, 1_020, 0.015, 0.04),
    "Transporter B": (0.25, 985, 0.020, 0.06),
    # I made C the cheapest but least reliable, to test whether the analysis sees past the price.
    "Transporter C": (0.20, 935, 0.055, 0.18),
    "Transporter D": (0.15, 1_070, 0.008, 0.02),
    "Transporter E": (0.10, 990, 0.025, 0.07),
}
PAYLOAD_WET_T = 34.0
PLANNED_TRANSIT_H = 28

# finance
PAYABLE_PCT = 0.965
TC_USD_PER_DMT = 85.0
RC_USD_PER_LB = 0.085
LB_PER_T = 2204.62


@dataclass
class Landing:
    out: Path

    def path(self, *parts: str) -> Path:
        p = self.out.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


def _price_on(d: date) -> float:
    price = DIESEL_PRICE_STEPS[0][1]
    for start, p in DIESEL_PRICE_STEPS:
        if d >= start:
            price = p
    return price


# ---------------------------------------------------------------- fleet + maintenance
def simulate_fleet(rng: np.random.Generator, days: list[date], n_trucks: int):
    trucks = []
    for i in range(1, n_trucks + 1):
        model, payload = TRUCK_MODELS[0] if i <= int(n_trucks * 0.75) else TRUCK_MODELS[1]
        commissioned = date(int(rng.integers(2016, 2024)), int(rng.integers(1, 13)), 1)
        trucks.append({"truck_id": f"HT-{i:02d}", "model": model, "payload_t": payload,
                       "commissioned_date": commissioned})

    telemetry, work_orders = [], []
    wo_seq = 0
    comp_names = list(COMPONENTS)
    comp_p = [v[0] for v in COMPONENTS.values()]

    for t in trucks:
        age0 = (START - t["commissioned_date"]).days / 365
        hours_since_service = float(rng.uniform(0, SERVICE_INTERVAL_H))
        countdown = None          # days until a developing fault becomes a breakdown
        lead = 0
        down_days = 0
        for d in days:
            age = age0 + (d - START).days / 365
            if down_days > 0:
                down_days -= 1
                telemetry.append({"date": d, "truck_id": t["truck_id"], "status": "down", "operating_hours": 0.0,
                                  "engine_temp_c": None, "vibration_mm_s": None, "oil_pressure_kpa": None,
                                  "fuel_litres": 0.0, "loads": 0, "tonnes_hauled": 0.0})
                continue

            # a fault starts developing with a hazard that grows with age and time since service
            if countdown is None:
                hazard = 0.0140 * (1 + 0.12 * age) * (1 + hours_since_service / 450)
                if rng.random() < hazard:
                    # I made one in five failures give no warning, so the model can't be perfect, like in real life.
                    sudden = rng.random() < 0.2  # some failures give no warning
                    lead = int(rng.integers(0, 2)) if sudden else int(rng.integers(5, 15))
                    countdown = lead
            degradation = 0.0 if countdown is None or lead == 0 else (1 - countdown / lead) ** 1.5

            hours = float(np.clip(rng.normal(18.6, 1.4), 12, 22))
            service_today = hours_since_service >= SERVICE_INTERVAL_H
            if service_today:
                hours = max(0.0, hours - 16)
                wo_seq += 1
                opened = pd.Timestamp(d) + pd.Timedelta(hours=float(rng.uniform(6, 9)))
                work_orders.append({"wo_id": f"WO-{wo_seq:06d}", "truck_id": t["truck_id"], "type": "planned",
                                    "component": "service", "opened_at": opened,
                                    "closed_at": opened + pd.Timedelta(hours=16),
                                    "downtime_hours": 16.0,
                                    "cost_bwp": round(PLANNED_SERVICE_COST * float(rng.lognormal(0, 0.12)), 2)})
                hours_since_service = 0.0

            temp = 87 + 0.35 * age + 7.5 * degradation + rng.normal(0, 1.6)
            vib = 4.1 + 0.18 * age + 7.0 * degradation + rng.normal(0, 0.55)
            oil = 385 - 2.5 * age - 70 * degradation + rng.normal(0, 11)
            loads = int(round(hours * rng.normal(0.75, 0.04)))
            tonnes = round(loads * t["payload_t"] * float(np.clip(rng.normal(0.95, 0.03), 0.85, 1.02)), 1)
            fuel = round(hours * (61 + 0.6 * age + 9 * degradation) * float(rng.normal(1, 0.04)), 1)
            telemetry.append({"date": d, "truck_id": t["truck_id"], "status": "operating", "operating_hours": round(hours, 2),
                              "engine_temp_c": round(temp, 1), "vibration_mm_s": round(vib, 2),
                              "oil_pressure_kpa": round(oil, 1), "fuel_litres": fuel, "loads": loads,
                              "tonnes_hauled": tonnes})
            hours_since_service += hours

            if countdown is not None:
                if countdown <= 0:
                    component = comp_names[rng.choice(len(comp_names), p=comp_p)]
                    downtime = float(np.clip(rng.lognormal(math.log(80), 0.6), 8, 360))
                    wo_seq += 1
                    opened = pd.Timestamp(d) + pd.Timedelta(hours=float(rng.uniform(8, 22)))
                    work_orders.append({"wo_id": f"WO-{wo_seq:06d}", "truck_id": t["truck_id"], "type": "breakdown",
                                        "component": component, "opened_at": opened,
                                        "closed_at": opened + pd.Timedelta(hours=downtime),
                                        "downtime_hours": round(downtime, 1),
                                        "cost_bwp": round(COMPONENTS[component][1] * float(rng.lognormal(0, 0.35)), 2)})
                    down_days = int(math.ceil(downtime / 24))
                    countdown = None
                    hours_since_service *= 0.5  # repairs include a partial service
                else:
                    countdown -= 1
    return pd.DataFrame(trucks), pd.DataFrame(telemetry), pd.DataFrame(work_orders)


# ---------------------------------------------------------------- processing plant
def simulate_plant(rng: np.random.Generator, days: list[date], telemetry: pd.DataFrame, n_trucks: int):
    scale = n_trucks / N_TRUCKS
    moved = telemetry.groupby("date")["tonnes_hauled"].sum()
    stockpile = 150_000.0 * scale
    capacity = MILL_CAPACITY_T * scale
    grade = 1.88
    rows = []
    for d in days:
        total = float(moved.get(d, 0.0))
        ore = total / (1 + STRIP_RATIO) * float(rng.normal(1, 0.03))
        waste = total - ore
        # planned mill shutdown: first three days of each quarter
        shutdown = d.month in (1, 4, 7, 10) and d.day <= 3
        availability = 0.0 if shutdown else float(np.clip(rng.normal(0.935, 0.035), 0.75, 1.0))
        milled = min(capacity * availability, stockpile + ore)
        stockpile += ore - milled
        # grade follows the mining sequence; a lower-grade zone from mid-2025
        target_grade = 1.92 if d < date(2025, 7, 1) else 1.74
        grade = grade + 0.12 * (target_grade - grade) + rng.normal(0, 0.03)
        util = milled / capacity if capacity else 0
        recovery = float(np.clip(89.2 + 2.2 * (grade - 1.85) - 3.0 * max(0, util - 0.95) + rng.normal(0, 0.7), 82, 93))
        cu = milled * grade / 100 * recovery / 100
        conc_grade = float(np.clip(rng.normal(28.0, 0.7), 25.5, 30.5))
        rows.append({"date": d, "ore_mined_t": round(ore, 1), "waste_mined_t": round(waste, 1),
                     "ore_milled_t": round(milled, 1), "head_grade_pct": round(grade, 3),
                     "recovery_pct": round(recovery, 2), "concentrate_t": round(cu / (conc_grade / 100), 1),
                     "concentrate_grade_pct": round(conc_grade, 2), "copper_in_concentrate_t": round(cu, 2),
                     "ore_stockpile_t": round(stockpile, 1)})
    production = pd.DataFrame(rows)

    months = pd.period_range(START, END, freq="M")
    targets = pd.DataFrame({
        "month": [m.strftime("%Y-%m") for m in months],
        "ore_milled_target_t": [round(11_800 * scale * m.days_in_month, 0) for m in months],
        "head_grade_target_pct": [1.90 if m.start_time.date() < date(2025, 7, 1) else 1.80 for m in months],
        "recovery_target_pct": [89.0] * len(months),
    })
    targets["copper_target_t"] = (targets["ore_milled_target_t"] * targets["head_grade_target_pct"] / 100
                                  * targets["recovery_target_pct"] / 100).round(1)
    return production, targets


# ---------------------------------------------------------------- fuel
def simulate_fuel(rng: np.random.Generator, days: list[date], telemetry: pd.DataFrame, n_trucks: int):
    scale = n_trucks / N_TRUCKS
    fleet = telemetry.groupby("date")["fuel_litres"].sum()
    capacity, reorder, order_up_to = TANK_CAPACITY_L * scale, REORDER_POINT_L * scale, ORDER_UP_TO_L * scale
    stock = 1_100_000.0 * scale
    on_order: list[tuple[date, str, float, date]] = []  # (arrival, supplier, litres, ordered)
    deliveries, dispensing, dips = [], [], []
    seq = 0
    supplier_names = list(FUEL_SUPPLIERS)
    for d in days:
        opening = stock
        # arrivals
        arriving = [o for o in on_order if o[0] <= d]
        on_order = [o for o in on_order if o[0] > d]
        for arrival, supplier, litres, ordered in arriving:
            seq += 1
            short = SHORTAGE[0] <= d <= SHORTAGE[1]
            delivered = litres * (float(rng.uniform(0.55, 0.85)) if short else 1.0)
            delivered = min(delivered, capacity - stock)
            stock += delivered
            price = _price_on(d) + FUEL_SUPPLIERS[supplier][2] + float(rng.normal(0, 0.03))
            deliveries.append({"delivery_id": f"FD-{seq:05d}", "ordered_date": ordered, "delivered_date": d,
                               "supplier": supplier, "litres": round(delivered, 0),
                               "price_bwp_per_litre": round(price, 3)})
        # consumption
        fleet_l = float(fleet.get(d, 0.0))
        other = {"plant_and_support": float(rng.normal(5_200, 450)) * scale,
                 "light_vehicles": float(rng.normal(1_700, 200)) * scale}
        for consumer, litres in [("haul_fleet", fleet_l), *other.items()]:
            dispensing.append({"date": d, "consumer": consumer, "litres": round(litres, 1)})
        stock -= fleet_l + sum(other.values())
        stock = max(stock, 0.0)
        # ordering policy: order up to target when stock + pipeline falls below reorder point
        pipeline = sum(o[2] for o in on_order)
        if stock + pipeline < reorder:
            need = order_up_to - stock - pipeline
            loads = max(1, int(math.ceil(need / TANKER_L)))
            for _ in range(loads):
                supplier = supplier_names[rng.choice(len(supplier_names), p=[v[0] for v in FUEL_SUPPLIERS.values()])]
                lo, hi = FUEL_SUPPLIERS[supplier][1]
                lead = int(rng.integers(lo, hi + 1))
                if SHORTAGE[0] <= d + timedelta(days=lead) <= SHORTAGE[1] or SHORTAGE[0] <= d <= SHORTAGE[1]:
                    lead += int(rng.integers(4, 9))
                on_order.append((d + timedelta(days=lead), supplier, TANKER_L, d))
        # tank dip (measured with a little error; some days not recorded)
        if rng.random() > 0.02:
            dips.append({"date": d, "closing_stock_litres": round(stock * float(rng.normal(1, 0.002)), 0),
                         "opening_stock_litres": round(opening, 0)})
    return pd.DataFrame(deliveries), pd.DataFrame(dispensing), pd.DataFrame(dips)


# ---------------------------------------------------------------- logistics
def simulate_logistics(rng: np.random.Generator, days: list[date], production: pd.DataFrame):
    names = list(TRANSPORTERS)
    shares = [v[0] for v in TRANSPORTERS.values()]
    conc = production.set_index("date")
    stockpile_t = 2_000.0
    rows = []
    seq = 0
    for d in days:
        stockpile_t += float(conc.at[d, "concentrate_t"])
        grade = float(conc.at[d, "concentrate_grade_pct"])
        n = int(stockpile_t // PAYLOAD_WET_T)
        n = min(n, 30)
        for _ in range(n):
            seq += 1
            tr = names[rng.choice(len(names), p=shares)]
            _, rate, p_break, p_docs = TRANSPORTERS[tr]
            wet = float(np.clip(rng.normal(PAYLOAD_WET_T, 0.6), 31, 36))
            moisture = float(np.clip(rng.normal(8.5, 0.6), 6.5, 10.5))
            dry = wet * (1 - moisture / 100)
            stockpile_t -= dry
            departed = pd.Timestamp(d) + pd.Timedelta(hours=float(rng.uniform(5, 19)))
            to_border = float(rng.normal(5.2, 0.5))
            # border dwell: worse on Mondays, at month-end, and with paperwork problems
            dwell = float(rng.lognormal(math.log(3.0), 0.45))
            if departed.dayofweek == 0:
                dwell *= 1.5
            if d.day >= 27:
                dwell *= 1.4
            if rng.random() < p_docs:
                dwell += float(rng.uniform(4, 14))
            to_port = float(rng.normal(15.5, 1.2))
            if rng.random() < p_break:
                to_port += float(rng.uniform(10, 48))
            arrived_border = departed + pd.Timedelta(hours=to_border)
            cleared_border = arrived_border + pd.Timedelta(hours=dwell)
            arrived_port = cleared_border + pd.Timedelta(hours=to_port)
            rows.append({"shipment_id": f"SH-{seq:06d}", "transporter": tr, "departed_mine_at": departed,
                         "arrived_border_at": arrived_border, "cleared_border_at": cleared_border,
                         "arrived_port_at": arrived_port,
                         "planned_arrival_at": departed + pd.Timedelta(hours=PLANNED_TRANSIT_H),
                         "wet_tonnes": round(wet, 2), "moisture_pct": round(moisture, 2),
                         "concentrate_grade_pct": round(grade, 2), "rate_bwp_per_wmt": rate,
                         "freight_cost_bwp": round(wet * rate, 2)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- market + finance
def simulate_market(rng: np.random.Generator, days: list[date]):
    n = len(days)
    # copper price: mean-reverting in log terms (Ornstein-Uhlenbeck) around ~US$9,800/t, so it moves like a
    # commodity (volatile, but pulled back towards a long-run level) and stays in a realistic US$4/lb range
    shocks = rng.normal(0, 0.18 / math.sqrt(365), n)
    log_mu, kappa = math.log(9_800), 1.5 / 365
    logp = np.empty(n)
    logp[0] = math.log(8_450)
    for i in range(1, n):
        logp[i] = logp[i - 1] + kappa * (log_mu - logp[i - 1]) + shocks[i]
    copper = np.exp(logp)
    fx = 13.55 + np.cumsum(rng.normal(0, 0.035, n))
    fx = np.clip(fx, 12.9, 14.4)
    return pd.DataFrame({"date": days, "lme_copper_usd_per_t": copper.round(1), "usd_bwp": fx.round(4)})


def simulate_finance(rng, days, telemetry, production, deliveries, work_orders, shipments, market, n_trucks):
    scale = n_trucks / N_TRUCKS
    months = pd.period_range(START, END, freq="M")
    tel = telemetry.assign(month=pd.to_datetime(telemetry["date"]).dt.to_period("M"))
    prod = production.assign(month=pd.to_datetime(production["date"]).dt.to_period("M"))
    fuel = deliveries.assign(month=pd.to_datetime(deliveries["delivered_date"]).dt.to_period("M"),
                             cost=deliveries["litres"] * deliveries["price_bwp_per_litre"])
    wo = work_orders.assign(month=pd.to_datetime(work_orders["opened_at"]).dt.to_period("M"))
    sh = shipments.assign(month=pd.to_datetime(shipments["departed_mine_at"]).dt.to_period("M"))

    gl = []
    labels = {  # the ERP's cost-centre names changed in 2025 (a classic integration problem)
        2024: {"mining": "Mining", "processing": "Processing", "fuel": "Fuel & Lubricants",
               "maintenance": "Maintenance", "logistics": "Freight - Concentrate", "labour": "Labour", "admin": "G&A"},
        2025: {"mining": "MINING OPS", "processing": "PROCESSING PLANT", "fuel": "DIESEL",
               "maintenance": "MAINTENANCE", "logistics": "CONC FREIGHT", "labour": "PAYROLL", "admin": "GENERAL & ADMIN"},
    }
    for m in months:
        moved = float(tel.loc[tel["month"] == m, "tonnes_hauled"].sum())
        milled = float(prod.loc[prod["month"] == m, "ore_milled_t"].sum())
        costs = {
            "mining": moved * 44.0 * float(rng.normal(1, 0.03)),
            "processing": milled * 270.0 * float(rng.normal(1, 0.03)),
            "fuel": float(fuel.loc[fuel["month"] == m, "cost"].sum()),
            "maintenance": float(wo.loc[wo["month"] == m, "cost_bwp"].sum()) + 3_900_000 * scale,
            "logistics": float(sh.loc[sh["month"] == m, "freight_cost_bwp"].sum()),
            "labour": 66_000_000 * scale * (1.06 if m.year == 2025 else 1.0) * float(rng.normal(1, 0.01)),
            "admin": 17_000_000 * scale * float(rng.normal(1, 0.04)),
        }
        for centre, amount in costs.items():
            gl.append({"period": m.strftime("%Y-%m"), "cost_centre": labels[m.year][centre],
                       "amount_bwp": round(amount, 2)})

    # sales: one invoice per month for concentrate that reached Walvis Bay that month
    mk = market.assign(month=pd.to_datetime(market["date"]).dt.to_period("M")).groupby("month").mean(numeric_only=True)
    arrived = shipments.assign(month=pd.to_datetime(shipments["arrived_port_at"]).dt.to_period("M"))
    arrived["dmt"] = arrived["wet_tonnes"] * (1 - arrived["moisture_pct"] / 100)
    arrived["cu_t"] = arrived["dmt"] * arrived["concentrate_grade_pct"] / 100
    sales = []
    for i, m in enumerate(months):
        part = arrived[arrived["month"] == m]
        if part.empty:
            continue
        dmt, cu = float(part["dmt"].sum()), float(part["cu_t"].sum())
        payable = cu * PAYABLE_PCT
        price, fx = float(mk.at[m, "lme_copper_usd_per_t"]), float(mk.at[m, "usd_bwp"])
        tc = dmt * TC_USD_PER_DMT
        rc = payable * LB_PER_T * RC_USD_PER_LB
        net_usd = payable * price - tc - rc
        invoice_date = m.end_time.date()
        paid = invoice_date + timedelta(days=30 + int(rng.choice([0, 0, 0, 3, 7, 15])))
        sales.append({"invoice_id": f"INV-{m.strftime('%Y%m')}", "invoice_date": invoice_date,
                      "dry_tonnes": round(dmt, 2), "contained_copper_t": round(cu, 3),
                      "payable_copper_t": round(payable, 3), "price_usd_per_t": round(price, 2),
                      "treatment_charge_usd": round(tc, 2), "refining_charge_usd": round(rc, 2),
                      "net_revenue_usd": round(net_usd, 2), "usd_bwp": round(fx, 4),
                      "payment_received_date": paid if paid <= END else None})
    return pd.DataFrame(gl), pd.DataFrame(sales)



# ---------------------------------------------------------------- spare parts (stores system)
# part: (description, unit cost BWP, supplier lead time in days)
PARTS = {
    "ENG-OIL-15W40": ("Engine oil 15W-40, 20 L", 1_450, 3), "FLT-OIL": ("Engine oil filter", 620, 5),
    "FLT-FUEL": ("Fuel filter", 540, 5), "FLT-AIR": ("Air filter element", 1_900, 7), "GRS-EP2": ("EP2 grease cartridge box", 780, 3),
    "COOLANT": ("Coolant, 20 L", 1_100, 4), "FLT-HYD": ("Hydraulic filter", 980, 7),
    "GSK-HEAD": ("Cylinder head gasket kit", 14_500, 21), "INJ": ("Fuel injector", 18_200, 21), "TURBO": ("Turbocharger", 96_000, 35),
    "BELT-FAN": ("Fan belt", 2_300, 10), "SNS-TEMP": ("Temperature sensor", 3_400, 14),
    "TRN-CLUTCH": ("Transmission clutch pack", 58_000, 35), "TRN-SEAL": ("Transmission seal kit", 7_800, 21),
    "TRN-OIL": ("Transmission oil, 20 L", 1_650, 3), "FLT-TRN": ("Transmission filter", 1_250, 10), "TRN-SOL": ("Transmission solenoid", 12_400, 28),
    "HYD-HOSE": ("Hydraulic hose assembly", 4_800, 7), "HYD-SEAL": ("Hydraulic seal kit", 3_900, 10), "HYD-OIL": ("Hydraulic oil, 20 L", 1_350, 3),
    "HYD-PUMP": ("Hydraulic pump", 72_000, 42), "HYD-CYL": ("Hoist cylinder reseal", 26_000, 21),
    "TYRE-27R49": ("Tyre 27.00R49", 185_000, 45), "RIM-NUTS": ("Rim nut set", 2_900, 7), "VALVE-STEM": ("Tyre valve stem", 450, 5),
    "TYRE-SNS": ("Tyre pressure sensor", 5_200, 21),
    "ALTERNATOR": ("Alternator", 21_000, 21), "BATTERY": ("Battery 12 V", 3_600, 5), "HARNESS": ("Wiring harness section", 9_800, 28),
    "FUSE-KIT": ("Fuse and relay kit", 850, 5), "STARTER": ("Starter motor", 17_500, 21),
    "BRK-PADS": ("Brake pads, axle set", 8_900, 14), "BRK-DISC": ("Brake disc", 24_000, 28), "BRK-FLUID": ("Brake fluid, 5 L", 520, 3),
    "BRK-SEAL": ("Brake seal kit", 3_100, 14),
}
# parts usually used on each kind of job: (part, probability, typical quantity)
PART_USAGE = {
    "service": [("ENG-OIL-15W40", 1.0, 6), ("FLT-OIL", 1.0, 2), ("FLT-FUEL", 1.0, 2), ("FLT-AIR", 0.55, 1), ("GRS-EP2", 0.9, 1),
                ("FLT-HYD", 0.35, 1), ("COOLANT", 0.2, 2)],
    "engine": [("GSK-HEAD", 0.55, 1), ("INJ", 0.45, 2), ("TURBO", 0.22, 1), ("ENG-OIL-15W40", 0.9, 6), ("FLT-OIL", 0.85, 2),
               ("COOLANT", 0.6, 3), ("BELT-FAN", 0.3, 1), ("SNS-TEMP", 0.25, 1)],
    "transmission": [("TRN-CLUTCH", 0.55, 1), ("TRN-SEAL", 0.7, 1), ("TRN-OIL", 0.95, 8), ("FLT-TRN", 0.9, 1), ("TRN-SOL", 0.3, 1)],
    "hydraulics": [("HYD-HOSE", 0.75, 2), ("HYD-SEAL", 0.6, 1), ("HYD-OIL", 0.85, 6), ("FLT-HYD", 0.8, 1), ("HYD-PUMP", 0.18, 1),
                   ("HYD-CYL", 0.15, 1)],
    "tyres": [("TYRE-27R49", 0.95, 1), ("RIM-NUTS", 0.6, 1), ("VALVE-STEM", 0.5, 1), ("TYRE-SNS", 0.2, 1)],
    "electrical": [("ALTERNATOR", 0.3, 1), ("BATTERY", 0.45, 2), ("HARNESS", 0.35, 1), ("FUSE-KIT", 0.6, 1), ("STARTER", 0.25, 1),
                   ("SNS-TEMP", 0.2, 1)],
    "brakes": [("BRK-PADS", 0.9, 1), ("BRK-DISC", 0.4, 2), ("BRK-FLUID", 0.7, 2), ("BRK-SEAL", 0.5, 1)],
}


def assign_parts(seed: int, work_orders: pd.DataFrame) -> list[list[dict]]:
    """Parts used on each work order. Uses its own random stream so the rest of the data is unchanged."""
    rng = np.random.default_rng(seed + 101)
    all_parts = list(PARTS)
    out = []
    for comp in work_orders["component"]:
        used = {}
        for part, p, qty in PART_USAGE[comp]:
            if rng.random() < p:
                used[part] = max(1, int(round(qty * float(rng.uniform(0.7, 1.3)))))
        if not used:  # every job uses at least its most likely part
            part, _, qty = max(PART_USAGE[comp], key=lambda x: x[1])
            used[part] = qty
        if rng.random() < 0.08:  # occasional unrelated part drawn on the same job
            used.setdefault(all_parts[int(rng.integers(len(all_parts)))], 1)
        out.append([{"part_no": k, "qty": v} for k, v in used.items()])
    return out

# ---------------------------------------------------------------- data-quality problems
# I add messy data on purpose: a pipeline is only worth something if it copes with the problems real exports have.
def _add_quality_issues(rng, telemetry: pd.DataFrame) -> pd.DataFrame:
    tel = telemetry.copy()
    n = len(tel)
    # 0.5% missing sensor readings on operating days
    op = tel.index[tel["status"] == "operating"]
    miss = rng.choice(op, size=int(len(op) * 0.005), replace=False)
    tel.loc[miss, "engine_temp_c"] = None
    # a few impossible readings (sensor glitches)
    glitch = rng.choice(op, size=max(1, int(n * 0.0008)), replace=False)
    tel.loc[glitch, "engine_temp_c"] = 999.0
    neg = rng.choice(op, size=max(1, int(n * 0.0004)), replace=False)
    tel.loc[neg, "fuel_litres"] = -tel.loc[neg, "fuel_litres"]
    # duplicated rows (the export re-sent some records)
    dup = tel.sample(frac=0.003, random_state=int(rng.integers(1e9)))
    return pd.concat([tel, dup]).reset_index(drop=True)


# ---------------------------------------------------------------- write
def generate(out: Path = DEFAULT_OUT, seed: int = SEED, n_days: int | None = None, n_trucks: int = N_TRUCKS) -> dict:
    rng = np.random.default_rng(seed)
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    if n_days:
        days = days[:n_days]
    land = Landing(Path(out))

    trucks, telemetry, work_orders = simulate_fleet(rng, days, n_trucks)
    production, targets = simulate_plant(rng, days, telemetry, n_trucks)
    deliveries, dispensing, dips = simulate_fuel(rng, days, telemetry, n_trucks)
    shipments = simulate_logistics(rng, days, production)
    # own random stream: tuning the fleet or plant never changes the price path (and vice versa)
    market = simulate_market(np.random.default_rng(seed + 202), days)
    gl, sales = simulate_finance(rng, days, telemetry, production, deliveries, work_orders, shipments, market, n_trucks)

    # --- fleet: one CSV per month; one month uses lowercase IDs and day-first dates
    trucks.to_csv(land.path("fleet", "trucks.csv"), index=False)
    tel = _add_quality_issues(rng, telemetry)
    tel["month"] = pd.to_datetime(tel["date"]).dt.strftime("%Y-%m")
    odd_month = "2024-08"
    for month, part in tel.groupby("month"):
        part = part.drop(columns="month").sort_values(["date", "truck_id"])
        if month == odd_month:
            part = part.assign(truck_id=part["truck_id"].str.lower(),
                               date=pd.to_datetime(part["date"]).dt.strftime("%d/%m/%Y"))
        part.to_csv(land.path("fleet", "telemetry", f"telemetry_{month}.csv"), index=False)

    # --- maintenance: JSON export with ISO timestamps
    wo = work_orders.copy()
    wo["parts"] = assign_parts(seed, work_orders)
    work_orders = work_orders.assign(parts=wo["parts"])
    pd.DataFrame([{"part_no": k, "description": v[0], "unit_cost_bwp": v[1], "lead_time_days": v[2]} for k, v in PARTS.items()]
                 ).to_csv(land.path("maintenance", "parts_catalog.csv"), index=False)
    for col in ("opened_at", "closed_at"):
        wo[col] = wo[col].dt.strftime("%Y-%m-%dT%H:%M:%S")
    land.path("maintenance", "work_orders.json").write_text(json.dumps(wo.to_dict("records"), indent=1))

    production.to_csv(land.path("plant", "daily_production.csv"), index=False)
    targets.to_csv(land.path("plant", "monthly_targets.csv"), index=False)
    deliveries.to_csv(land.path("fuel", "deliveries.csv"), index=False)
    dispensing.to_csv(land.path("fuel", "dispensing.csv"), index=False)
    dips.to_csv(land.path("fuel", "tank_dips.csv"), index=False)
    # some shipments are missing border timestamps (the border scanner was offline)
    sh = shipments.copy()
    gap = sh.sample(frac=0.01, random_state=int(rng.integers(1e9))).index
    sh.loc[gap, ["arrived_border_at", "cleared_border_at"]] = None
    sh.to_csv(land.path("logistics", "shipments.csv"), index=False)
    pd.DataFrame([{"transporter": k, "rate_bwp_per_wmt": v[1]} for k, v in TRANSPORTERS.items()]).to_csv(
        land.path("logistics", "transporters.csv"), index=False)
    gl.to_csv(land.path("finance", "gl_costs.csv"), index=False)
    sales.to_csv(land.path("finance", "sales_invoices.csv"), index=False)
    market.to_csv(land.path("market", "market_daily.csv"), index=False)

    return {"trucks": trucks, "telemetry": tel, "work_orders": work_orders, "production": production,
            "targets": targets, "deliveries": deliveries, "dispensing": dispensing, "dips": dips,
            "shipments": shipments, "market": market, "gl": gl, "sales": sales}


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate Lesedi Copper source-system exports")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--days", type=int, default=None, help="simulate only the first N days")
    ap.add_argument("--trucks", type=int, default=N_TRUCKS)
    a = ap.parse_args()
    tables = generate(a.out, a.seed, a.days, a.trucks)
    for name, df in tables.items():
        print(f"{name:>12}: {len(df):>7,} rows")


if __name__ == "__main__":
    main()
