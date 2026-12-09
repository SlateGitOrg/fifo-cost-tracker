"""Command line: generate data, run the layers and assertions, and read the results."""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import duckdb
import typer

from . import runner, synth
from .report import table

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="FIFO inventory costing with landed cost, as set-based DuckDB SQL.",
)

DataDir = Annotated[
    Path, typer.Option("--data", "-d", help="Directory holding the input CSV files.")
]
MonthOption = Annotated[str, typer.Option(help="Month as YYYY-MM.")]


class View(StrEnum):
    as_booked = "as-booked"
    restated = "restated"


def _month(value: str) -> date:
    match = re.fullmatch(r"(\d{4})-(\d{2})", value)
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise typer.BadParameter("expected a month as YYYY-MM")
    return date(int(match.group(1)), int(match.group(2)), 1)


def _connect(data: Path) -> duckdb.DuckDBPyConnection:
    missing = [t for t in runner.INPUT_TABLES if not (data / f"{t}.csv").is_file()]
    if missing:
        raise typer.BadParameter(
            f"{data} has no {', '.join(m + '.csv' for m in missing)}; "
            "run `fifo-cost-tracker generate`",
            param_hint="--data",
        )
    return runner.build_from_csv(data)


@app.command()
def generate(
    out: Annotated[Path, typer.Option("--out", "-o", help="Directory for the CSV files.")] = Path(
        "data"
    ),
    seed: Annotated[int, typer.Option(help="Seed of the synthetic data.")] = synth.SEED,
) -> None:
    """Write the synthetic inputs and truth.json."""
    dataset = synth.generate(seed)
    synth.write_dataset(dataset, out)
    for name in runner.INPUT_TABLES:
        typer.echo(f"{name + '.csv':<26}{len(dataset.tables[name]):>8,} rows")
    typer.echo(f"wrote {out}/truth.json")


@app.command()
def run(
    data: DataDir = Path("data"),
    show: Annotated[int, typer.Option(help="Failing rows to print.")] = 10,
) -> None:
    """Run the SQL layers, then every assertion; exit 1 and print rows on failure."""
    con = _connect(data)
    results = runner.run_assertions(con)
    failed = 0
    for result in results:
        if result.passed:
            typer.echo(f"PASS  {result.name}")
            continue
        failed += 1
        typer.echo(f"FAIL  {result.name}: {len(result.rows)} offending rows")
        typer.echo(table(result.columns, result.rows[:show]))
    typer.echo(f"{len(results) - failed}/{len(results)} assertions passed")
    if failed:
        raise typer.Exit(1)


@app.command()
def rollforward(
    month: MonthOption,
    view: Annotated[View | None, typer.Option(help="Only this view.")] = None,
    sku: Annotated[str | None, typer.Option(help="Show one SKU instead of the totals.")] = None,
    data: DataDir = Path("data"),
) -> None:
    """Opening + receipts + landed capitalised - COGS = closing, in both views."""
    first = _month(month)
    con = _connect(data)
    views = [view] if view else [View.as_booked, View.restated]
    headers = ["view", "opening", "receipts", "landed_cap", "cogs", "catch_up", "closing"]
    if sku and not con.execute("SELECT 1 FROM stg_skus WHERE sku = ?", [sku]).fetchone():
        typer.echo(f"no data for SKU {sku}", err=True)
        raise typer.Exit(1)
    if not con.execute("SELECT 1 FROM rollforward_restated WHERE month = ?", [first]).fetchone():
        typer.echo(f"no data for {month}: it is outside the range of the data", err=True)
        raise typer.Exit(1)
    rows = []
    for v in views:
        source = "rollforward_" + v.value.replace("-", "_")
        where, params = "month = ?", [first]
        if sku:
            where += " AND sku = ?"
            params.append(sku)
        row = con.execute(
            "SELECT COALESCE(SUM(opening), 0), COALESCE(SUM(receipts), 0), "
            "COALESCE(SUM(landed_capitalised), 0), COALESCE(SUM(cogs), 0), "
            f"COALESCE(SUM(catch_up), 0), COALESCE(SUM(closing), 0) FROM {source} WHERE {where}",
            params,
        ).fetchone()
        rows.append((v.value, *row))
    typer.echo(f"Roll-forward {month}, {sku if sku else 'all SKUs'}")
    typer.echo(table(headers, rows))


@app.command()
def bridge(
    month: MonthOption,
    limit: Annotated[int, typer.Option(help="Bills to list, largest bridge first.")] = 15,
    data: DataDir = Path("data"),
) -> None:
    """Per bill: restated landed COGS minus as-booked landed COGS, and the catch-up."""
    first = _month(month)
    con = _connect(data)
    rows = con.execute(
        "SELECT bill_id, restated_cogs, as_booked_cogs, bridge, catch_up FROM bridge "
        "WHERE month = ? AND (restated_cents <> 0 OR as_booked_cents <> 0) "
        "ORDER BY abs(bridge) DESC, bill_id",
        [first],
    ).fetchall()
    total = con.execute(
        "SELECT COALESCE(SUM(restated_cogs), 0), COALESCE(SUM(as_booked_cogs), 0), "
        "COALESCE(SUM(bridge), 0), COALESCE(SUM(catch_up), 0) FROM bridge WHERE month = ?",
        [first],
    ).fetchone()
    typer.echo(f"Bridge {month}: {len(rows)} bills with landed COGS")
    shown = rows[:limit]
    shown.append(("TOTAL", *total))
    typer.echo(table(["bill_id", "restated", "as_booked", "bridge", "catch_up"], shown))
    if len(rows) > limit:
        typer.echo(f"({len(rows) - limit} smaller bills not listed; the total covers all)")


@app.command()
def exceptions(
    limit: Annotated[int, typer.Option(help="Rows to list.")] = 50,
    data: DataDir = Path("data"),
) -> None:
    """Negative-stock matches, unmatched issue quantity and bills posted before receipt."""
    con = _connect(data)
    counts = con.execute(
        "SELECT kind, COUNT(*) FROM exceptions GROUP BY kind ORDER BY kind"
    ).fetchall()
    if not counts:
        typer.echo("no exceptions")
        return
    typer.echo(table(["kind", "rows"], counts))
    rows = con.execute(
        "SELECT kind, sku, ref_id, receipt_id, qty FROM exceptions "
        "ORDER BY kind, sku, ref_id, receipt_id NULLS FIRST LIMIT ?",
        [limit],
    ).fetchall()
    typer.echo("")
    typer.echo(table(["kind", "sku", "ref", "receipt", "qty"], rows))


@app.command()
def layers(sku: str, data: DataDir = Path("data")) -> None:
    """Receipt layers of a SKU with their cumulative range, landed cost and consumption."""
    con = _connect(data)
    rows = con.execute(
        "SELECT l.receipt_id, l.receipt_ts, l.qty, l.unit_price, l.cum_start, l.cum_end, "
        "COALESCE(c.qty, 0) AS consumed, l.qty - COALESCE(c.qty, 0) AS remaining, "
        "CAST(COALESCE(a.cents, 0) * 0.01 AS DECIMAL(18, 2)) AS landed "
        "FROM layers l "
        "LEFT JOIN (SELECT receipt_id, SUM(qty) AS qty FROM fifo_match GROUP BY receipt_id) c "
        "  ON c.receipt_id = l.receipt_id "
        "LEFT JOIN (SELECT receipt_id, SUM(alloc_cents) AS cents FROM landed_alloc "
        "          GROUP BY receipt_id) a ON a.receipt_id = l.receipt_id "
        "WHERE l.sku = ? ORDER BY l.cum_start, l.receipt_id",
        [sku],
    ).fetchall()
    if not rows:
        typer.echo(f"no layers for {sku}", err=True)
        raise typer.Exit(1)
    headers = [
        "receipt", "received", "qty", "unit_price", "cum_start", "cum_end", "consumed",
        "remaining", "landed",
    ]  # fmt: skip
    typer.echo(f"Layers of {sku}")
    typer.echo(table(headers, rows))
