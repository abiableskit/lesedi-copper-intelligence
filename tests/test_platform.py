"""Integration tests: generate a small mine, ingest it, and run the whole dbt build with its data tests."""

from __future__ import annotations

import os

import duckdb
import pandas as pd
import pytest

from pipeline import config
from pipeline.ingest import ingest
from sources.generate import generate


@pytest.fixture(scope="module")
def small_mine(tmp_path_factory):
    root = tmp_path_factory.mktemp("lesedi")
    landing, warehouse = root / "landing", root / "warehouse.duckdb"
    tables = generate(landing, seed=11, n_days=150, n_trucks=8)
    return landing, warehouse, tables


def test_generator_is_reproducible(small_mine, tmp_path):
    _, _, tables = small_mine
    again = generate(tmp_path, seed=11, n_days=150, n_trucks=8)
    for name in ("production", "shipments", "deliveries", "gl"):
        pd.testing.assert_frame_equal(tables[name], again[name])


def test_generator_links_the_systems(small_mine):
    _, _, t = small_mine
    # a truck that is down hauls nothing and burns no fuel
    down = t["telemetry"][t["telemetry"]["status"] == "down"]
    assert (down["tonnes_hauled"] == 0).all() and (down["fuel_litres"] == 0).all()
    # finance's diesel cost is exactly what was delivered
    fuel_cost = (t["deliveries"]["litres"] * t["deliveries"]["price_bwp_per_litre"]).sum()
    gl_fuel = t["gl"][t["gl"]["cost_centre"].isin(["Fuel & Lubricants", "DIESEL"])]["amount_bwp"].sum()
    assert gl_fuel == pytest.approx(fuel_cost)
    # every planned arrival is 28 hours after departure
    sh = t["shipments"]
    assert ((sh["planned_arrival_at"] - sh["departed_mine_at"]) == pd.Timedelta(hours=28)).all()


def test_ingest_is_idempotent_and_quarantines_bad_rows(small_mine):
    landing, warehouse, _ = small_mine
    first = ingest(landing, warehouse)
    assert first.files_loaded == 5 and first.rows_quarantined > 0
    second = ingest(landing, warehouse)
    assert second.files_loaded == 0 and second.files_skipped == 5
    con = duckdb.connect(str(warehouse), read_only=True)
    n_raw = con.execute("select count(*) from raw.telemetry").fetchone()[0]
    con.close()
    assert n_raw == first.rows_loaded  # nothing was loaded twice


def test_dbt_build_passes_all_data_tests(small_mine):
    from dbt.cli.main import dbtRunner
    _, warehouse, _ = small_mine
    os.environ["LESEDI_WAREHOUSE"] = str(warehouse)
    res = dbtRunner().invoke(["build", "--project-dir", str(config.DBT_DIR), "--profiles-dir", str(config.DBT_DIR),
                              "--quiet", "--target-path", str(warehouse.parent / "target")])
    assert res.success, [str(r.message) for r in res.result if r.status not in ("success", "pass")]

    # dbt ran in this process and still holds the file, so connect with the same (read-write) settings
    con = duckdb.connect(str(warehouse))
    n_trucks = con.execute("select count(distinct truck_id) from mining.fct_truck_daily").fetchone()[0]
    dup = con.execute("select count(*) - count(distinct (truck_id, date)) from mining.fct_truck_daily").fetchone()[0]
    months = con.execute("select count(*) from enterprise.mart_enterprise_kpis_monthly").fetchone()[0]
    labels = con.execute("select sum(breakdown_next_7d), count(*) from mining.feat_truck_health_daily").fetchone()
    con.close()
    assert n_trucks == 8
    assert dup == 0                        # duplicated telemetry rows were removed
    assert months == 5                     # Jan to May 2024
    assert 0 < labels[0] < labels[1]       # the ML label has both classes
