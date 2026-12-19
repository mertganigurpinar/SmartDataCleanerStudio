"""Repeatable timings for table search, correlations, and export."""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd

from core.analyzer import DataAnalyzer
from core.jobs import matching_rows, write_csv, write_xlsx


def ignore(*_args) -> None:
    pass


def measure(label, operation) -> None:
    start = perf_counter()
    operation()
    print(f"{label:28} {perf_counter() - start:7.2f} s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--columns", type=int, default=32, help="Number of numeric columns")
    parser.add_argument("--xlsx-rows", type=int, default=20_000)
    args = parser.parse_args()
    if args.rows < 1 or args.columns < 2 or args.xlsx_rows < 1:
        parser.error("Use positive row counts and at least two numeric columns.")

    rng = np.random.default_rng(22)
    values = rng.integers(0, 70, size=(args.rows, args.columns)).astype(float)
    values[rng.random(values.shape) < 0.025] = np.nan
    df = pd.DataFrame(values, columns=[f"ölçüm_{j}" for j in range(args.columns)])
    df["şehir"] = rng.choice(["İzmir", "Iğdır", "Ankara", "Bursa"], size=args.rows)
    print(f"{len(df):,} rows × {len(df.columns):,} columns, 2.5% missing numeric values")

    measure("Table search", lambda: matching_rows(df, "izmir"))
    for method in ("pearson", "spearman"):
        measure(method, lambda: DataAnalyzer.compute_correlation(df, method=method, checkpoint=ignore))
    with TemporaryDirectory() as folder:
        path = Path(folder)
        measure("CSV export", lambda: write_csv(df, path / "data.csv", ignore, ignore))
        excel = df.head(args.xlsx_rows)
        measure(f"XLSX export ({len(excel):,} rows)",
                lambda: write_xlsx(excel, path / "data.xlsx", ignore, ignore))


if __name__ == "__main__":
    main()
