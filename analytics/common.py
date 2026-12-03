"""Shared helpers: warehouse access and one consistent chart style."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import matplotlib

if "ipykernel" not in sys.modules:
    matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mticker  # noqa: E402
import pandas as pd  # noqa: E402

from pipeline import config  # noqa: E402

FIGURES_DIR = config.ROOT / "docs" / "figures"
PRIMARY, ACCENT, GOOD, MUTED, TEXT = "#1f5f8b", "#d9622b", "#2e8b57", "#a0aec0", "#2d3748"
COPPER = "#b87333"

plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 150, "savefig.bbox": "tight", "font.size": 10,
    "axes.titlesize": 12.5, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": MUTED,
    "axes.grid": True, "axes.grid.axis": "y", "axes.axisbelow": True, "grid.color": "#e2e8f0",
    "legend.frameon": False, "axes.labelcolor": TEXT, "xtick.color": TEXT, "ytick.color": TEXT,
})

pula = mticker.FuncFormatter(lambda v, _: f"P{v / 1e6:,.0f}M" if abs(v) >= 1e6 else f"P{v:,.0f}")
pct = mticker.PercentFormatter(decimals=0)


def connect(path: Path | None = None) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path or config.WAREHOUSE_PATH), read_only=True)


def query(con: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    return con.execute(sql).df()


def save(fig: plt.Figure, name: str) -> Path:
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    path = FIGURES_DIR / f"{name}.png"
    fig.savefig(path)
    return path
