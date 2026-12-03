"""Run the Lesedi Copper data platform end to end.

    python -m pipeline.run all          # generate -> ingest -> dbt build -> analytics -> report
    python -m pipeline.run ingest       # or any single task (its upstream tasks are not re-run)
    python -m pipeline.run report

I wrote this as a small version of what Airflow does, so the project needs no extra software.
Tasks form a small dependency graph, like an Airflow DAG: each task declares what it
depends on, runs in dependency order, is timed and logged, and the run stops at the
first failure so nothing downstream uses bad data.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import duckdb

from . import config

log = logging.getLogger("lesedi")


@dataclass
class Task:
    name: str
    fn: Callable[[], None]
    depends_on: list[str] = field(default_factory=list)


def topological_order(tasks: dict[str, Task], targets: list[str]) -> list[str]:
    """Tasks needed for `targets`, upstream first. Raises on unknown tasks or cycles."""
    order: list[str] = []
    visiting: set[str] = set()

    # Depth-first: run a task's dependencies before the task itself, and stop if two tasks depend on each other.
    def visit(name: str) -> None:
        if name not in tasks:
            raise KeyError(f"unknown task: {name}")
        if name in order:
            return
        if name in visiting:
            raise ValueError(f"dependency cycle at {name}")
        visiting.add(name)
        for dep in tasks[name].depends_on:
            visit(dep)
        visiting.discard(name)
        order.append(name)

    for t in targets:
        visit(t)
    return order


# ---------------------------------------------------------------- tasks
def task_generate() -> None:
    from sources.generate import generate
    generate(config.LANDING_DIR)


def task_ingest() -> None:
    from .ingest import ingest
    r = ingest(config.LANDING_DIR, config.WAREHOUSE_PATH)
    log.info("  telemetry files loaded %d, skipped %d (already loaded); rows %s, quarantined %d %s",
             r.files_loaded, r.files_skipped, f"{r.rows_loaded:,}", r.rows_quarantined, r.reasons or "")


def task_transform() -> None:
    """Run `dbt build` (models + data tests) in its own process, so it releases the warehouse
    file when it finishes and later tasks (notebooks, dashboard) can open it."""
    dbt = shutil.which("dbt") or str(Path(sys.executable).parent / "dbt")
    env = {**os.environ, "LESEDI_WAREHOUSE": str(config.WAREHOUSE_PATH)}
    # `dbt build` runs every model and every data test; if any test fails, I stop the whole run here.
    proc = subprocess.run([dbt, "build", "--project-dir", str(config.DBT_DIR), "--profiles-dir", str(config.DBT_DIR),
                           "--quiet"], env=env)
    if proc.returncode != 0:
        raise RuntimeError("dbt build failed (see the output above)")
    results = json.loads((config.DBT_DIR / "target" / "run_results.json").read_text())["results"]
    tests = [r for r in results if r["unique_id"].startswith("test.")]
    log.info("  dbt: %d nodes built, %d data tests passed", len(results) - len(tests), len(tests))


def task_analytics() -> None:
    from analytics.build_notebooks import build_all
    build_all()


def task_report() -> None:
    con = duckdb.connect(str(config.WAREHOUSE_PATH), read_only=True)
    k = con.execute("""
        select sum(copper_produced_t), avg(physical_availability_pct), avg(shipments_on_time_pct),
               sum(net_revenue_bwp), sum(ebitda_bwp), min(min_diesel_days_of_cover)
        from enterprise.mart_enterprise_kpis_monthly""").fetchone()
    q = con.execute("select count(*) from raw.quarantine").fetchone()[0]
    con.close()
    print("\nLesedi Copper: platform summary")
    print(f"  Copper produced       {k[0]:>14,.0f} t")
    print(f"  Fleet availability    {k[1]:>14.1f} %")
    print(f"  Shipments on time     {k[2]:>14.1f} %")
    print(f"  Net revenue           P{k[3] / 1e6:>12,.0f} M")
    print(f"  EBITDA                P{k[4] / 1e6:>12,.0f} M")
    print(f"  Lowest diesel cover   {k[5]:>14.1f} days")
    print(f"  Records quarantined   {q:>14,}")


TASKS = {t.name: t for t in [
    Task("generate", task_generate),
    Task("ingest", task_ingest, ["generate"]),
    Task("transform", task_transform, ["ingest"]),
    Task("analytics", task_analytics, ["transform"]),
    Task("report", task_report, ["transform"]),
]}


def run(targets: list[str], with_upstream: bool) -> None:
    names = topological_order(TASKS, targets) if with_upstream else targets
    for name in names:
        start = time.perf_counter()
        log.info("START %s", name)
        # If a task raises an error, the run stops here, so nothing downstream ever uses bad data.
        TASKS[name].fn()
        log.info("DONE  %s (%.1fs)", name, time.perf_counter() - start)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser(description="Run the Lesedi Copper data platform")
    ap.add_argument("task", choices=["all", *TASKS], help="'all' runs every task in dependency order")
    a = ap.parse_args(argv)
    try:
        if a.task == "all":
            run(["analytics", "report"], with_upstream=True)
        else:
            run([a.task], with_upstream=False)
    except Exception as exc:  # stop the run: downstream tasks must not use bad data
        log.error("FAILED: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
