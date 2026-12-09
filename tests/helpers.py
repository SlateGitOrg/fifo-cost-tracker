"""Small builders for hand-computed fixtures."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

import duckdb

from fifo_cost_tracker import runner

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def clean(text: str) -> str:
    """Strip ANSI codes and collapse whitespace, for CLI assertions."""
    return re.sub(r"\s+", " ", ANSI.sub("", text)).strip()


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text if " " in text or "T" in text else text + " 09:00:00")


def build(
    receipts,
    issues,
    bills=(),
    links=(),
    gains=(),
    weights=None,
) -> duckdb.DuckDBPyConnection:
    """Receipts are (id, sku, ts, qty, price), issues (id, sku, ts, qty[, kind]), bills
    (id, type, posted, amount, basis), links (bill_id, receipt_id), gains (id, sku, ts, qty)."""
    weights = weights or {}
    skus = sorted({r[1] for r in receipts} | {i[1] for i in issues} | {g[1] for g in gains})
    rows = {
        "skus": [(s, "parts", Decimal(str(weights.get(s, "1.000")))) for s in skus],
        "receipts": [
            (r[0], "PO-" + r[0], r[1], ts(r[2]), r[3], Decimal(str(r[4]))) for r in receipts
        ],
        "issues": [(i[0], i[1], ts(i[2]), i[3], i[4] if len(i) > 4 else "sale") for i in issues],
        "count_gains": [(g[0], g[1], ts(g[2]), g[3]) for g in gains],
        "landed_bills": [
            (b[0], b[1], date.fromisoformat(b[2]), Decimal(str(b[3])), b[4]) for b in bills
        ],
        "landed_bill_receipts": list(links),
    }
    return runner.build_from_rows(rows)


def one(con: duckdb.DuckDBPyConnection, sql: str, params=()):
    return con.execute(sql, list(params)).fetchone()[0]


def money(text: str) -> Decimal:
    return Decimal(text)


def failing(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    return {r.name: len(r.rows) for r in runner.run_assertions(con) if not r.passed}
