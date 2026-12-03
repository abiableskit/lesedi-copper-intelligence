"""Load source-system exports from data/landing into the `raw` schema of the warehouse.

Two kinds of source, handled differently (as in a real platform):

* **Incremental files**: fleet telemetry arrives as one CSV per month. Each file is
  validated row by row, bad rows go to `raw.quarantine` with a reason, and the file is
  recorded in `raw.load_manifest` (with a checksum) so it is never loaded twice. Each
  file loads in its own transaction: all of it or none of it.
* **Snapshots**: the other systems export their full table each time, so the raw table
  is replaced.

I keep raw tables exactly as delivered (including duplicates) and do all the cleaning in dbt, so I can always
go back to the original data and re-run the cleaning if I change a rule.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from . import config

TELEMETRY_COLUMNS = ["date", "truck_id", "status", "operating_hours", "engine_temp_c", "vibration_mm_s",
                     "oil_pressure_kpa", "fuel_litres", "loads", "tonnes_hauled"]

# Physically possible ranges; anything outside is a sensor or export error.
# I set these limits from what a haul truck can physically do, not from the data, so a bad sensor can't move them.
VALID_RANGES = {
    "engine_temp_c": (40, 130),
    "vibration_mm_s": (0, 40),
    "oil_pressure_kpa": (100, 600),
    "fuel_litres": (0, 2_500),
    "operating_hours": (0, 24),
    "tonnes_hauled": (0, 3_000),
}

SNAPSHOTS = {  # raw table: file under landing/
    "trucks": "fleet/trucks.csv",
    "parts_catalog": "maintenance/parts_catalog.csv",
    "daily_production": "plant/daily_production.csv",
    "monthly_targets": "plant/monthly_targets.csv",
    "fuel_deliveries": "fuel/deliveries.csv",
    "fuel_dispensing": "fuel/dispensing.csv",
    "tank_dips": "fuel/tank_dips.csv",
    "shipments": "logistics/shipments.csv",
    "transporters": "logistics/transporters.csv",
    "gl_costs": "finance/gl_costs.csv",
    "sales_invoices": "finance/sales_invoices.csv",
    "market_daily": "market/market_daily.csv",
}


@dataclass
class IngestReport:
    files_loaded: int = 0
    files_skipped: int = 0
    rows_loaded: int = 0
    rows_quarantined: int = 0
    snapshots: dict[str, int] = field(default_factory=dict)
    reasons: dict[str, int] = field(default_factory=dict)


# A fingerprint of the file's contents: if the file is unchanged, I skip it instead of loading it twice.
def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _setup(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.load_manifest (
            file_name VARCHAR PRIMARY KEY, sha256 VARCHAR, rows_loaded INTEGER,
            rows_quarantined INTEGER, loaded_at TIMESTAMP DEFAULT current_timestamp)""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.quarantine (
            source VARCHAR, file_name VARCHAR, record JSON, reason VARCHAR,
            quarantined_at TIMESTAMP DEFAULT current_timestamp)""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS raw.telemetry (
            date DATE, truck_id VARCHAR, status VARCHAR, operating_hours DOUBLE, engine_temp_c DOUBLE,
            vibration_mm_s DOUBLE, oil_pressure_kpa DOUBLE, fuel_litres DOUBLE, loads INTEGER,
            tonnes_hauled DOUBLE, source_file VARCHAR, loaded_at TIMESTAMP DEFAULT current_timestamp)""")


def parse_date(value) -> pd.Timestamp | None:
    """Accept ISO dates (2024-08-01) and the day-first format one export uses (01/08/2024)."""
    if pd.isna(value):
        return None
    text = str(value).strip()
    fmt = "%d/%m/%Y" if "/" in text else "%Y-%m-%d"
    try:
        return pd.to_datetime(text, format=fmt)
    except ValueError:
        return None


def validate_telemetry(df: pd.DataFrame) -> tuple[pd.DataFrame, list[tuple[dict, str]]]:
    """Normalise and validate telemetry rows. Returns (good rows, [(bad record, reason)])."""
    good, bad = [], []
    for rec in df.to_dict("records"):
        reason = None
        d = parse_date(rec.get("date"))
        # One month's export uses lowercase IDs like 'ht-07', so I standardise before checking.
        truck = str(rec.get("truck_id", "")).strip().upper()
        if d is None:
            reason = "unparseable date"
        elif not truck.startswith("HT-"):
            reason = "unknown truck id"
        elif rec.get("status") not in ("operating", "down"):
            reason = "unknown status"
        else:
            for col, (lo, hi) in VALID_RANGES.items():
                v = rec.get(col)
                if pd.notna(v) and not (lo <= float(v) <= hi):
                    reason = f"{col} out of range"
                    break
        # I keep every rejected row with its reason instead of dropping it silently, so nothing disappears unnoticed.
        if reason:
            bad.append((rec, reason))
        else:
            rec.update(date=d.date(), truck_id=truck)
            good.append(rec)
    return pd.DataFrame(good, columns=TELEMETRY_COLUMNS), bad


def load_telemetry(con: duckdb.DuckDBPyConnection, landing: Path, report: IngestReport) -> None:
    loaded = {r[0]: r[1] for r in con.execute("SELECT file_name, sha256 FROM raw.load_manifest").fetchall()}
    for path in sorted((landing / "fleet" / "telemetry").glob("telemetry_*.csv")):
        digest = _sha256(path)
        if loaded.get(path.name) == digest:
            report.files_skipped += 1
            continue
        good, bad = validate_telemetry(pd.read_csv(path))
        # One transaction per file: the rows, the quarantine entries and the manifest line are saved together or not
        # at all, so a crash can never leave half a file loaded.
        con.execute("BEGIN TRANSACTION")
        try:
            # a changed file replaces what was loaded from it before
            con.execute("DELETE FROM raw.telemetry WHERE source_file = ?", [path.name])
            con.execute("DELETE FROM raw.quarantine WHERE file_name = ?", [path.name])
            con.execute("DELETE FROM raw.load_manifest WHERE file_name = ?", [path.name])
            if len(good):
                con.register("good_df", good)
                con.execute(f"INSERT INTO raw.telemetry ({', '.join(TELEMETRY_COLUMNS)}, source_file) "
                            f"SELECT {', '.join(TELEMETRY_COLUMNS)}, ? FROM good_df", [path.name])
                con.unregister("good_df")
            for rec, reason in bad:
                con.execute("INSERT INTO raw.quarantine (source, file_name, record, reason) VALUES (?, ?, ?, ?)",
                            ["fleet_telemetry", path.name, json.dumps(rec, default=str), reason])
                report.reasons[reason] = report.reasons.get(reason, 0) + 1
            con.execute("INSERT INTO raw.load_manifest (file_name, sha256, rows_loaded, rows_quarantined) VALUES (?, ?, ?, ?)",
                        [path.name, digest, len(good), len(bad)])
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        report.files_loaded += 1
        report.rows_loaded += len(good)
        report.rows_quarantined += len(bad)


def load_snapshots(con: duckdb.DuckDBPyConnection, landing: Path, report: IngestReport) -> None:
    for table, rel in SNAPSHOTS.items():
        path = landing / rel
        literal = str(path).replace("'", "''")
        # These systems send their whole table every time, so I replace the raw table instead of appending to it.
        con.execute(f"CREATE OR REPLACE TABLE raw.{table} AS SELECT * FROM read_csv_auto('{literal}', header = true)")
        report.snapshots[table] = con.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]
    wo = landing / "maintenance" / "work_orders.json"
    literal = str(wo).replace("'", "''")
    con.execute(f"CREATE OR REPLACE TABLE raw.work_orders AS SELECT * FROM read_json_auto('{literal}')")
    report.snapshots["work_orders"] = con.execute("SELECT count(*) FROM raw.work_orders").fetchone()[0]


def ingest(landing: Path | None = None, warehouse: Path | None = None) -> IngestReport:
    landing = Path(landing or config.LANDING_DIR)
    warehouse = Path(warehouse or config.WAREHOUSE_PATH)
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    report = IngestReport()
    con = duckdb.connect(str(warehouse))
    try:
        _setup(con)
        load_telemetry(con, landing, report)
        load_snapshots(con, landing, report)
    finally:
        con.close()
    return report
