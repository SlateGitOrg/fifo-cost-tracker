"""Run the SQL layers on an in-process DuckDB and evaluate the assertion queries."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

SQL_DIR = Path(__file__).parent / "sql"
ASSERTION_DIR = SQL_DIR / "assertions"

INPUT_TABLES = (
    "skus",
    "receipts",
    "issues",
    "count_gains",
    "landed_bills",
    "landed_bill_receipts",
)

# Column order of every input table, the same as the CSV header.
INPUT_COLUMNS: dict[str, tuple[str, ...]] = {
    "skus": ("sku", "category", "unit_weight_kg"),
    "receipts": ("receipt_id", "po_id", "sku", "receipt_ts", "qty", "unit_price"),
    "issues": ("issue_id", "sku", "issue_ts", "qty", "kind"),
    "count_gains": ("gain_id", "sku", "ts", "qty"),
    "landed_bills": ("bill_id", "bill_type", "posted_date", "amount", "basis"),
    "landed_bill_receipts": ("bill_id", "receipt_id"),
}


@dataclass(frozen=True)
class AssertionResult:
    """Outcome of one assertion query: zero offending rows means it passed."""

    name: str
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]

    @property
    def passed(self) -> bool:
        return not self.rows


def layer_files() -> list[Path]:
    """SQL layers in numeric order, excluding the input DDL."""
    return [p for p in sorted(SQL_DIR.glob("[0-9][0-9]_*.sql")) if not p.name.startswith("00_")]


def assertion_files() -> list[Path]:
    return sorted(ASSERTION_DIR.glob("*.sql"))


def all_sql_files() -> list[Path]:
    return sorted(SQL_DIR.glob("[0-9][0-9]_*.sql")) + assertion_files()


def connect() -> duckdb.DuckDBPyConnection:
    """A fresh in-memory database with empty input tables."""
    con = duckdb.connect(":memory:")
    con.execute((SQL_DIR / "00_inputs.sql").read_text())
    return con


def load_csv_dir(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    """Fill the input tables from `<table>.csv` files with a header row."""
    for table in INPUT_TABLES:
        path = Path(data_dir) / f"{table}.csv"
        columns = ", ".join(INPUT_COLUMNS[table])
        con.execute(
            f"INSERT INTO {table} ({columns}) "
            f"SELECT {columns} FROM read_csv(?, header = true, all_varchar = true)",
            [str(path)],
        )


def load_rows(
    con: duckdb.DuckDBPyConnection, inputs: Mapping[str, Iterable[Sequence[Any]]]
) -> None:
    """Fill input tables from Python rows given in INPUT_COLUMNS order."""
    for table, rows in inputs.items():
        columns = INPUT_COLUMNS[table]
        group = "(" + ", ".join("?" for _ in columns) + ")"
        head = f"INSERT INTO {table} ({', '.join(columns)}) VALUES "
        batch = [list(r) for r in rows]
        for start in range(0, len(batch), 500):
            chunk = batch[start : start + 500]
            params = [value for row in chunk for value in row]
            con.execute(head + ", ".join([group] * len(chunk)), params)


def run_layers(con: duckdb.DuckDBPyConnection) -> None:
    for path in layer_files():
        con.execute(path.read_text())


def run_assertions(con: duckdb.DuckDBPyConnection) -> list[AssertionResult]:
    results = []
    for path in assertion_files():
        cursor = con.execute(path.read_text())
        columns = tuple(d[0] for d in cursor.description)
        rows = tuple(tuple(r) for r in cursor.fetchall())
        results.append(AssertionResult(path.stem, columns, rows))
    return results


def build_from_csv(data_dir: Path) -> duckdb.DuckDBPyConnection:
    con = connect()
    load_csv_dir(con, data_dir)
    run_layers(con)
    return con


def build_from_rows(inputs: Mapping[str, Iterable[Sequence[Any]]]) -> duckdb.DuckDBPyConnection:
    con = connect()
    load_rows(con, inputs)
    run_layers(con)
    return con
