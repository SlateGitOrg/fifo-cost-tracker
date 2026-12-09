"""Plain-text tables for the command line."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any


def fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, Decimal):
        # Money shows 2 places; unit prices keep every significant decimal (up to 6).
        places = max(2, -value.normalize().as_tuple().exponent)
        return f"{value:,.{places}f}"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value)


def table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Left-align text columns and right-align numbers."""
    cells = [[fmt(v) for v in row] for row in rows]
    numeric = [
        all(isinstance(r[i], int | Decimal) or r[i] is None for r in rows) and bool(rows)
        for i in range(len(headers))
    ]
    widths = [max([len(h)] + [len(c[i]) for c in cells]) for i, h in enumerate(headers)]

    def line(parts: Sequence[str]) -> str:
        out = []
        for i, part in enumerate(parts):
            out.append(part.rjust(widths[i]) if numeric[i] else part.ljust(widths[i]))
        return "  ".join(out).rstrip()

    rule = "  ".join("-" * w for w in widths)
    return "\n".join([line(list(headers)), rule, *[line(c) for c in cells]])
