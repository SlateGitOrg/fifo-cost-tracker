"""The assertion queries must actually fail when the data is wrong."""

from __future__ import annotations

from fifo_cost_tracker import runner
from helpers import build, failing

BASE = dict(
    receipts=[("R1", "A", "2025-01-10", 10, "4.00")],
    issues=[("I1", "A", "2025-01-20", 6), ("I2", "A", "2025-02-20", 4)],
    bills=[("B1", "freight", "2025-02-01", "50.00", "value")],
    links=[("B1", "R1")],
)


def test_clean_fixture_passes_every_assertion():
    con = build(**BASE)
    results = runner.run_assertions(con)
    assert len(results) == 9
    assert all(r.passed for r in results)


def test_duplicate_receipt_ids_fail_unique_ids():
    con = build([("R1", "A", "2025-01-10", 10, "4.00"), ("R1", "B", "2025-01-11", 3, "4.00")], [])
    assert failing(con) == {"unique_ids": 1}


def test_an_allocation_off_by_a_cent_fails_the_bill_check():
    con = build(**BASE)
    con.execute("UPDATE landed_alloc SET alloc_cents = alloc_cents + 1")
    assert "allocations_sum_to_bills" in failing(con)


def test_an_unlisted_unmatched_issue_fails_the_match_check():
    con = build(**BASE)
    con.execute("DELETE FROM fifo_match WHERE issue_id = 'I2'")
    con.execute("DELETE FROM exceptions")
    assert failing(con)["issues_fully_matched"] == 1


def test_an_overconsumed_layer_fails():
    con = build(**BASE)
    con.execute("UPDATE fifo_match SET qty = qty + 5 WHERE issue_id = 'I2'")
    assert "layers_not_overconsumed" in failing(con)


def test_a_rollforward_that_does_not_tie_fails_both_views():
    con = build(**BASE)
    con.execute(
        "UPDATE rollforward_as_booked SET cogs = cogs + 0.01 WHERE month = DATE '2025-02-01'"
    )
    con.execute(
        "UPDATE rollforward_restated SET receipts = receipts - 0.01 WHERE month = DATE '2025-01-01'"
    )
    bad = failing(con)
    assert bad["rollforward_ties_as_booked"] == 1
    assert bad["rollforward_ties_restated"] == 1
    assert bad["lifetime_cogs_equal"] == 1


def test_a_bridge_that_does_not_net_to_zero_fails():
    con = build(**BASE)
    con.execute("UPDATE bridge SET bridge = bridge + 1 WHERE month = DATE '2025-02-01'")
    assert failing(con)["bridge_nets_to_zero"] == 1


def test_a_full_layer_that_misses_its_allocation_fails():
    con = build(**BASE)
    con.execute("UPDATE match_landed SET landed_cents = landed_cents - 1 WHERE issue_id = 'I2'")
    assert failing(con)["full_layers_carry_allocation"] == 1
