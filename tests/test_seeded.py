"""The pipeline on the seeded data recovers the planted answers."""

from __future__ import annotations

import hashlib
from decimal import Decimal

from fifo_cost_tracker import runner

TABLES = (
    "fifo_match",
    "match_landed",
    "landed_alloc",
    "issue_cost",
    "rollforward_as_booked",
    "rollforward_restated",
    "bridge",
    "exceptions",
)


def digest(con) -> str:
    h = hashlib.sha256()
    for table in TABLES:
        rows = con.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall()
        h.update(repr((table, rows)).encode())
    return h.hexdigest()


def test_every_assertion_returns_zero_rows(seeded):
    results = runner.run_assertions(seeded)
    assert [r.name for r in results] == sorted(r.name for r in results)
    assert len(results) == 9
    assert [r.name for r in results if not r.passed] == []


def test_exceptions_are_exactly_three_negative_stock_rows_on_hv_0317(seeded, dataset):
    rows = seeded.execute("SELECT kind, sku, ref_id FROM exceptions ORDER BY ref_id").fetchall()
    assert [(k, s) for k, s, _ in rows] == [("negative_stock", "HV-0317")] * 3
    assert [r[2] for r in rows] == dataset.truth["HV-0317"]["early_sales"]
    kinds = {r[0] for r in rows}
    assert "unmatched" not in kinds and "bill_before_receipt" not in kinds


def test_the_three_early_sales_all_consume_the_covering_receipt(seeded, dataset):
    truth = dataset.truth["HV-0317"]
    rows = seeded.execute(
        "SELECT DISTINCT receipt_id FROM fifo_match WHERE issue_id IN "
        "(SELECT ref_id FROM exceptions)"
    ).fetchall()
    assert rows == [(truth["covering_receipt"],)]
    sales_before = seeded.execute(
        "SELECT COUNT(*) FROM stg_issues i JOIN layers l ON l.receipt_id = ? "
        "WHERE i.sku = 'HV-0317' AND i.issue_ts < l.receipt_ts",
        [truth["covering_receipt"]],
    ).fetchone()[0]
    assert sales_before == 3


def test_bl_0042_split_equals_truth_to_the_cent(seeded, dataset):
    got = dict(
        seeded.execute(
            "SELECT receipt_id, alloc_amount FROM landed_alloc WHERE bill_id = 'BL-0042'"
        ).fetchall()
    )
    expected = {k: Decimal(v) for k, v in dataset.truth["BL-0042"]["receipts"].items()}
    assert got == expected
    assert sum(got.values()) == Decimal("12345.67")


def test_dt_0815_catch_up_equals_truth_to_the_cent(seeded, dataset):
    truth = dataset.truth["DT-0815"]
    catch_up = seeded.execute(
        "SELECT SUM(landed_cents) FROM match_landed WHERE bill_id = 'DT-0815' AND catch_up"
    ).fetchone()[0]
    assert Decimal(catch_up) / 100 == Decimal(truth["catch_up"])
    posted, received = seeded.execute(
        "SELECT b.posted_date, l.receipt_date FROM stg_bills b, layers l "
        "WHERE b.bill_id = 'DT-0815' AND l.receipt_id = ?",
        [truth["receipt_id"]],
    ).fetchone()
    assert (posted - received).days == truth["days_after_receipt"] == 70
    shipped = seeded.execute(
        "SELECT SUM(qty) FROM fifo_match WHERE receipt_id = ? AND issue_date < ?",
        [truth["receipt_id"], posted],
    ).fetchone()[0]
    assert shipped == truth["units_shipped_before_posting"]
    assert shipped / truth["receipt_qty"] == 0.8


def test_dt_0815_bridge_shows_the_catch_up_in_its_posting_month(seeded, dataset):
    rows = seeded.execute(
        "SELECT month, catch_up FROM bridge WHERE bill_id = 'DT-0815' AND catch_up_cents > 0"
    ).fetchall()
    assert [(str(m), c) for m, c in rows] == [
        ("2025-06-01", Decimal(dataset.truth["DT-0815"]["catch_up"]))
    ]


def test_every_bill_is_fully_allocated_and_every_bridge_nets_to_zero(seeded):
    short = seeded.execute(
        "SELECT COUNT(*) FROM stg_bills b JOIN (SELECT bill_id, SUM(alloc_cents) c "
        "FROM landed_alloc GROUP BY bill_id) a USING (bill_id) WHERE a.c <> b.amount_cents"
    ).fetchone()[0]
    assert short == 0
    unallocated = seeded.execute(
        "SELECT COUNT(*) FROM stg_bills WHERE bill_id NOT IN (SELECT bill_id FROM landed_alloc)"
    ).fetchone()[0]
    assert unallocated == 0
    off = seeded.execute(
        "SELECT COUNT(*) FROM (SELECT bill_id FROM bridge GROUP BY bill_id "
        "HAVING SUM(restated_cents) <> SUM(as_booked_cents))"
    ).fetchone()[0]
    assert off == 0


def test_alloc_amount_is_alloc_cents_as_an_exact_decimal(seeded):
    off = seeded.execute(
        "SELECT COUNT(*) FROM landed_alloc WHERE alloc_amount * 100 <> alloc_cents"
    ).fetchone()[0]
    assert off == 0


def test_catch_up_includes_same_month_sales_that_do_not_move_between_months(seeded):
    # DT-0815 posts mid-June: June sales before the posted date are flagged but charged in June
    # in both views, so the June catch-up is larger than the June bridge
    cents = seeded.execute(
        "SELECT SUM(catch_up_cents), SUM(restated_cents - as_booked_cents) "
        "FROM bridge WHERE bill_id = 'DT-0815' AND month = DATE '2025-06-01'"
    ).fetchone()
    assert cents[1] < 0
    assert abs(cents[1]) < cents[0]


def test_the_two_views_differ_in_month_but_agree_over_the_horizon(seeded):
    june = seeded.execute(
        "SELECT (SELECT SUM(cogs) FROM rollforward_as_booked WHERE month = DATE '2025-06-01'), "
        "(SELECT SUM(cogs) FROM rollforward_restated WHERE month = DATE '2025-06-01')"
    ).fetchone()
    assert june[0] != june[1]
    total = seeded.execute(
        "SELECT (SELECT SUM(cogs) FROM rollforward_as_booked), "
        "(SELECT SUM(cogs) FROM rollforward_restated)"
    ).fetchone()
    assert total[0] == total[1]


def test_last_month_closing_is_the_same_goods_value_in_both_views(seeded):
    # at the horizon end every bill is posted, so both views hold the same landed value
    rows = seeded.execute(
        "SELECT SUM(a.closing), SUM(r.closing) FROM rollforward_as_booked a "
        "JOIN rollforward_restated r USING (sku, month) WHERE month = DATE '2025-12-01'"
    ).fetchone()
    assert rows[0] == rows[1]


def test_two_runs_produce_identical_outputs(seeded, data_dir):
    assert digest(seeded) == digest(runner.build_from_csv(data_dir))


def test_csv_loader_and_row_loader_agree(seeded, dataset):
    from_rows = runner.build_from_rows(dataset.tables)
    assert digest(from_rows) == digest(seeded)
