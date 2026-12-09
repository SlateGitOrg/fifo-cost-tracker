"""The perpetual simulator, and SQL against it."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import numpy as np
import pytest

from fifo_cost_tracker import oracle
from helpers import build


def dt(day: int, hour: int = 9) -> datetime:
    return datetime(2025, 1, day, hour)


def d(text: str) -> Decimal:
    return Decimal(text)


def test_oracle_hand_fixture():
    result = oracle.simulate(
        [
            ("R1", "P", "A", dt(2), 10, d("5.00")),
            ("R2", "P", "A", dt(3), 5, d("6.00")),
            ("R3", "P", "A", dt(4), 10, d("7.00")),
        ],
        [
            ("I1", "A", dt(10), 12, "sale"),
            ("I2", "A", dt(11), 6, "sale"),
            ("I3", "A", dt(12), 4, "sale"),
        ],
    )
    assert result.matches == {
        "I1": [("R1", 10), ("R2", 2)],
        "I2": [("R2", 3), ("R3", 3)],
        "I3": [("R3", 4)],
    }
    assert result.base_cents == {"I1": 6200, "I2": 3900, "I3": 2800}
    assert result.unmatched == {}


def test_oracle_backlog_is_filled_by_later_receipts_in_issue_order():
    result = oracle.simulate(
        [("R1", "P", "A", dt(5), 3, d("2.00")), ("R2", "P", "A", dt(6), 10, d("3.00"))],
        [("I1", "A", dt(1), 5, "sale"), ("I2", "A", dt(2), 4, "sale")],
    )
    assert result.matches["I1"] == [("R1", 3), ("R2", 2)]
    assert result.matches["I2"] == [("R2", 4)]
    assert result.base_cents == {"I1": 1200, "I2": 1200}


def test_oracle_reports_unmatched_quantity():
    result = oracle.simulate(
        [("R1", "P", "A", dt(1), 4, d("2.00"))],
        [("I1", "A", dt(2), 3, "sale"), ("I2", "A", dt(3), 3, "sale")],
    )
    assert result.unmatched == {"I2": 2}
    assert result.matches["I2"] == [("R1", 1)]


def test_oracle_receipt_sorts_before_an_issue_at_the_same_timestamp():
    result = oracle.simulate(
        [("R1", "P", "A", dt(2), 2, d("2.00"))], [("I1", "A", dt(2), 2, "sale")]
    )
    assert result.matches["I1"] == [("R1", 2)]
    assert result.unmatched == {}


def test_oracle_prices_count_gains_from_the_latest_earlier_receipt():
    result = oracle.simulate(
        [("R1", "P", "A", dt(1), 1, d("5.00")), ("R2", "P", "A", dt(10), 1, d("9.00"))],
        [("I1", "A", dt(6), 2, "sale"), ("I2", "A", dt(12), 1, "sale")],
        [("G1", "A", dt(5), 1)],
    )
    # I1 takes R1 (5.00) then the gain priced at 5.00; I2 takes R2
    assert result.base_cents == {"I1": 1000, "I2": 900}


def test_oracle_base_cost_uses_cumulative_rounding():
    result = oracle.simulate(
        [("R1", "P", "A", dt(1), 3, d("0.333333"))],
        [
            ("I1", "A", dt(2), 1, "sale"),
            ("I2", "A", dt(3), 1, "sale"),
            ("I3", "A", dt(4), 1, "sale"),
        ],
    )
    assert [result.base_cents[i] for i in ("I1", "I2", "I3")] == [33, 34, 33]


def random_scenario(seed: int):
    rng = np.random.default_rng(seed)
    receipts, issues, gains = [], [], []
    for sku in ("A", "B", "C"):
        for k in range(int(rng.integers(1, 6))):
            day = int(rng.integers(1, 28))
            price = d(f"{rng.uniform(0.5, 40):.4f}")
            receipts.append((f"R{sku}{k}", f"P{sku}", sku, dt(day, int(rng.integers(0, 24))),
                             int(rng.integers(1, 30)), price))  # fmt: skip
        for k in range(int(rng.integers(2, 12))):
            day = int(rng.integers(1, 28))
            issues.append((f"I{sku}{k:02d}", sku, dt(day, int(rng.integers(0, 24))),
                           int(rng.integers(1, 15)), "sale"))  # fmt: skip
        if rng.random() < 0.5:
            gains.append((f"G{sku}", sku, dt(int(rng.integers(1, 28))), int(rng.integers(1, 5))))
    return receipts, issues, gains


def sql_matches(con):
    got: dict[str, list[tuple[str, int]]] = {}
    for issue_id, receipt_id, qty in con.execute(
        "SELECT issue_id, receipt_id, qty FROM fifo_match ORDER BY issue_id, receipt_id"
    ).fetchall():
        got.setdefault(issue_id, []).append((receipt_id, qty))
    base = dict(con.execute("SELECT issue_id, base_cents FROM issue_cost").fetchall())
    unmatched = dict(
        con.execute("SELECT ref_id, qty FROM exceptions WHERE kind = 'unmatched'").fetchall()
    )
    return got, base, unmatched


@pytest.mark.parametrize("seed", range(25))
def test_sql_equals_oracle_on_random_small_scenarios(seed):
    receipts, issues, gains = random_scenario(seed)
    con = build(
        [(r[0], r[2], r[3].isoformat(sep=" "), r[4], r[5]) for r in receipts],
        [(i[0], i[1], i[2].isoformat(sep=" "), i[3]) for i in issues],
        gains=[(g[0], g[1], g[2].isoformat(sep=" "), g[3]) for g in gains],
    )
    expected = oracle.simulate(receipts, issues, gains)
    got, base, unmatched = sql_matches(con)
    for issue_id in expected.matches:
        assert got.get(issue_id, []) == expected.matches[issue_id], issue_id
        assert base[issue_id] == expected.base_cents[issue_id], issue_id
    assert unmatched == expected.unmatched


def test_sql_equals_oracle_on_the_seeded_data(seeded, dataset):
    expected = oracle.simulate(
        dataset.tables["receipts"], dataset.tables["issues"], dataset.tables["count_gains"]
    )
    got, base, unmatched = sql_matches(seeded)
    assert len(expected.matches) == 25_000
    assert got == {k: v for k, v in expected.matches.items() if v}
    assert base == expected.base_cents
    assert unmatched == expected.unmatched == {}
