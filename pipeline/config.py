"""Paths shared by the pipeline. Override with environment variables in tests or CI."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Environment variables let tests and CI write to a temporary folder instead of my real data.
DATA_DIR = Path(os.environ.get("LESEDI_DATA_DIR", ROOT / "data"))
LANDING_DIR = DATA_DIR / "landing"
WAREHOUSE_PATH = Path(os.environ.get("LESEDI_WAREHOUSE", DATA_DIR / "warehouse.duckdb"))
DBT_DIR = ROOT / "warehouse"
