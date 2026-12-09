"""Event-by-event perpetual FIFO simulator.

It shares nothing with the SQL layers except the rounding rule. Each SKU keeps a deque of
open layers and a queue of issues that found the shelf empty. A receipt first fills that
backlog (oldest issue first) and the rest joins the deque; an issue takes from the oldest
layers. Receipts sort before issues that carry the same timestamp, matching the SQL's
definition of a negative-stock match (receipt strictly later than the issue).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from .money import cost_through, price_micro


@dataclass
class OracleResult:
    matches: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    base_cents: dict[str, int] = field(default_factory=dict)
    unmatched: dict[str, int] = field(default_factory=dict)


@dataclass
class _Layer:
    receipt_id: str
    price_micro: int
    qty: int
    consumed: int = 0

    @property
    def remaining(self) -> int:
        return self.qty - self.consumed


def _gain_price(receipts: Sequence[Sequence[Any]], sku: str, ts: datetime) -> Decimal:
    """Latest receipt price at or before the gain; else the earliest receipt price."""
    mine = [(r[3], r[0], r[5]) for r in receipts if r[2] == sku]
    if not mine:
        raise ValueError(f"count gain for {sku} has no receipt to price it from")
    earlier = [m for m in mine if m[0] <= ts]
    if earlier:
        return max(earlier, key=lambda m: (m[0], m[1]))[2]
    return min(mine, key=lambda m: (m[0], m[1]))[2]


def simulate(
    receipts: Sequence[Sequence[Any]],
    issues: Sequence[Sequence[Any]],
    count_gains: Sequence[Sequence[Any]] = (),
) -> OracleResult:
    """Run the perpetual simulation on input rows in table column order."""
    # (ts, kind order, id, payload): kind 0 = receipt layer, 1 = issue
    events: dict[str, list[tuple[datetime, int, str, Any]]] = {}
    for rid, _po, sku, ts, qty, price in receipts:
        events.setdefault(sku, []).append((ts, 0, rid, (qty, price_micro(Decimal(price)))))
    for gid, sku, ts, qty in count_gains:
        price = _gain_price(receipts, sku, ts)
        events.setdefault(sku, []).append((ts, 0, gid, (qty, price_micro(Decimal(price)))))
    for iid, sku, ts, qty, _kind in issues:
        events.setdefault(sku, []).append((ts, 1, iid, qty))

    result = OracleResult()
    for iid, _sku, _ts, _qty, _kind in issues:
        result.matches[iid] = []
        result.base_cents[iid] = 0

    for sku in sorted(events):
        shelf: deque[_Layer] = deque()
        backlog: deque[list[Any]] = deque()  # [issue_id, remaining qty]
        for _ts, order, ident, payload in sorted(events[sku], key=lambda e: e[:3]):
            if order == 0:
                qty, micro = payload
                layer = _Layer(ident, micro, qty)
                while backlog and layer.remaining > 0:
                    entry = backlog[0]
                    take = min(entry[1], layer.remaining)
                    _take(result, entry[0], layer, take)
                    entry[1] -= take
                    if entry[1] == 0:
                        backlog.popleft()
                if layer.remaining > 0:
                    shelf.append(layer)
            else:
                need = payload
                while need > 0 and shelf:
                    layer = shelf[0]
                    take = min(need, layer.remaining)
                    _take(result, ident, layer, take)
                    need -= take
                    if layer.remaining == 0:
                        shelf.popleft()
                if need > 0:
                    backlog.append([ident, need])
        for issue_id, remaining in backlog:
            result.unmatched[issue_id] = remaining
    for matches in result.matches.values():
        matches.sort()
    return result


def _take(result: OracleResult, issue_id: str, layer: _Layer, qty: int) -> None:
    before = cost_through(layer.price_micro, layer.consumed)
    layer.consumed += qty
    after = cost_through(layer.price_micro, layer.consumed)
    result.matches[issue_id].append((layer.receipt_id, qty))
    result.base_cents[issue_id] += after - before
