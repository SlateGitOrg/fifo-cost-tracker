"""Hand-computed fixtures run through the SQL layers."""

from __future__ import annotations

from decimal import Decimal

from helpers import build, failing, money, one


def costs(con):
    return {
        r[0]: (r[1], r[2])
        for r in con.execute(
            "SELECT issue_id, base_cost, landed_cost FROM issue_cost ORDER BY issue_id"
        ).fetchall()
    }


def test_hand_fixture_fifo_costs_and_closing():
    con = build(
        [
            ("R1", "A", "2025-01-02", 10, "5.00"),
            ("R2", "A", "2025-01-03", 5, "6.00"),
            ("R3", "A", "2025-01-04", 10, "7.00"),
        ],
        [
            ("I1", "A", "2025-01-10", 12),
            ("I2", "A", "2025-01-11", 6),
            ("I3", "A", "2025-01-12", 4),
        ],
    )
    got = costs(con)
    assert [got[i][0] for i in ("I1", "I2", "I3")] == [
        money("62.00"),
        money("39.00"),
        money("28.00"),
    ]
    layers = con.execute("SELECT receipt_id, cum_start, cum_end FROM layers ORDER BY 2").fetchall()
    assert layers == [("R1", 0, 10), ("R2", 10, 15), ("R3", 15, 25)]
    closing = con.execute("SELECT closing FROM rollforward_restated").fetchone()[0]
    assert closing == money("21.00")  # 3 units left of the $7.00 layer
    assert failing(con) == {}


def test_fifo_matches_span_layers():
    con = build(
        [("R1", "A", "2025-01-02", 10, "5.00"), ("R2", "A", "2025-01-03", 5, "6.00")],
        [("I1", "A", "2025-01-10", 12)],
    )
    rows = con.execute(
        "SELECT receipt_id, qty, layer_from, layer_to FROM fifo_match ORDER BY receipt_id"
    ).fetchall()
    assert rows == [("R1", 10, 0, 10), ("R2", 2, 0, 2)]


def test_equal_timestamps_order_by_id():
    con = build(
        [("R2", "A", "2025-01-02", 1, "9.00"), ("R1", "A", "2025-01-02", 1, "4.00")],
        [("I2", "A", "2025-01-05", 1), ("I1", "A", "2025-01-05", 1)],
    )
    got = costs(con)
    assert got["I1"][0] == money("4.00")  # lowest issue id takes the lowest receipt id
    assert got["I2"][0] == money("9.00")


def test_base_cost_cumulative_rounding_on_six_decimal_price():
    con = build(
        [("R1", "A", "2025-01-02", 3, "0.333333")],
        [("I1", "A", "2025-01-05", 1), ("I2", "A", "2025-01-06", 1), ("I3", "A", "2025-01-07", 1)],
    )
    got = costs(con)
    assert [got[i][0] for i in ("I1", "I2", "I3")] == [
        money("0.33"),
        money("0.34"),
        money("0.33"),
    ]
    assert sum(v[0] for v in got.values()) == money("1.00")  # round(3 * 0.333333, 2)


def test_allocation_fixture_lowest_receipt_takes_the_cent():
    con = build(
        [(f"R{k}", f"S{k}", "2025-01-02", 10, "5.00") for k in (3, 1, 2)],
        [],
        [("B1", "freight", "2025-02-01", "1000.00", "value")],
        [("B1", "R1"), ("B1", "R2"), ("B1", "R3")],
    )
    alloc = dict(con.execute("SELECT receipt_id, alloc_amount FROM landed_alloc").fetchall())
    assert alloc == {"R1": money("333.34"), "R2": money("333.33"), "R3": money("333.33")}


def test_allocation_spreads_a_two_cent_shortfall_by_receipt_id():
    con = build(
        [(f"R{k}", f"S{k}", "2025-01-02", 1, "1.00") for k in (1, 2, 3)],
        [],
        [("B1", "duty", "2025-02-01", "0.02", "value")],
        [("B1", "R1"), ("B1", "R2"), ("B1", "R3")],
    )
    alloc = dict(con.execute("SELECT receipt_id, alloc_cents FROM landed_alloc").fetchall())
    assert alloc == {"R1": 1, "R2": 1, "R3": 0}


def test_allocation_by_weight_and_by_quantity():
    con = build(
        [("R1", "A", "2025-01-02", 10, "5.00"), ("R2", "B", "2025-01-02", 5, "5.00")],
        [],
        [
            ("W1", "freight", "2025-02-01", "100.00", "weight"),
            ("Q1", "brokerage", "2025-02-01", "10.00", "qty"),
        ],
        [("W1", "R1"), ("W1", "R2"), ("Q1", "R1"), ("Q1", "R2")],
        weights={"A": "1.500", "B": "4.000"},
    )
    rows = dict(
        ((b, r), a)
        for b, r, a in con.execute(
            "SELECT bill_id, receipt_id, alloc_amount FROM landed_alloc"
        ).fetchall()
    )
    # weight 15 kg : 20 kg -> 42.857.. : 57.142..
    assert rows[("W1", "R1")] == money("42.86") and rows[("W1", "R2")] == money("57.14")
    # qty 10 : 5 -> 6.666.. : 3.333.. ; largest remainder gives R1 the extra cent
    assert rows[("Q1", "R1")] == money("6.67") and rows[("Q1", "R2")] == money("3.33")


def test_cumulative_rounding_fixture_three_unit_layer_with_ten_dollars_of_freight():
    con = build(
        [("R1", "A", "2025-01-02", 3, "5.00")],
        [("I1", "A", "2025-01-05", 1), ("I2", "A", "2025-01-06", 1), ("I3", "A", "2025-01-07", 1)],
        [("B1", "freight", "2025-01-03", "10.00", "value")],
        [("B1", "R1")],
    )
    got = costs(con)
    assert [got[i][1] for i in ("I1", "I2", "I3")] == [
        money("3.33"),
        money("3.34"),
        money("3.33"),
    ]
    assert failing(con) == {}


LATE_BILL = dict(
    receipts=[("R1", "A", "2025-01-10", 100, "10.00")],
    issues=[("I1", "A", "2025-01-20", 60), ("I2", "A", "2025-02-20", 10)],
    bills=[("B1", "freight", "2025-02-15", "200.00", "value")],
    links=[("B1", "R1")],
)


def month_row(con, view, month):
    return con.execute(
        f"SELECT receipts, landed_capitalised, cogs_landed, catch_up, closing "
        f"FROM rollforward_{view} WHERE month = DATE '{month}-01'"
    ).fetchone()


def test_late_bill_fixture_restated_vs_as_booked_cogs():
    con = build(**LATE_BILL)
    restated = {m: month_row(con, "restated", m) for m in ("2025-01", "2025-02")}
    booked = {m: month_row(con, "as_booked", m) for m in ("2025-01", "2025-02")}
    assert restated["2025-01"][2] == money("120.00")
    assert restated["2025-02"][2] == money("20.00")
    assert booked["2025-01"][2] == money("0.00")
    assert booked["2025-02"][2] == money("140.00")
    assert booked["2025-02"][3] == money("120.00")  # catch-up inside the 140
    assert booked["2025-01"][1] == money("0.00") and booked["2025-02"][1] == money("200.00")
    assert restated["2025-01"][1] == money("200.00") and restated["2025-02"][1] == money("0.00")


def test_late_bill_fixture_inventory_and_bridge():
    con = build(**LATE_BILL)
    # 30 units remain: $300.00 of goods plus $60.00 of landed cost in both views
    assert month_row(con, "restated", "2025-02")[4] == money("360.00")
    assert month_row(con, "as_booked", "2025-02")[4] == money("360.00")
    # as booked, January carries the goods only: 100 * 10 - 60 * 10
    assert month_row(con, "as_booked", "2025-01")[4] == money("400.00")
    assert month_row(con, "restated", "2025-01")[4] == money("480.00")  # 400 + 200 - 120
    bridge = con.execute("SELECT month, bridge, catch_up FROM bridge ORDER BY month").fetchall()
    assert [(str(m), b, c) for m, b, c in bridge] == [
        ("2025-01-01", money("120.00"), money("0.00")),
        ("2025-02-01", money("-120.00"), money("120.00")),
    ]
    assert failing(con) == {}


def test_catch_up_flag_is_strictly_before_the_posted_date():
    con = build(
        [("R1", "A", "2025-01-02", 10, "1.00")],
        [("I1", "A", "2025-01-14", 2), ("I2", "A", "2025-01-15", 2)],
        [("B1", "duty", "2025-01-15", "10.00", "value")],
        [("B1", "R1")],
    )
    flags = dict(con.execute("SELECT issue_id, catch_up FROM match_landed").fetchall())
    assert flags == {"I1": True, "I2": False}


def test_two_bills_on_one_layer_each_fully_consumed_exactly():
    con = build(
        [("R1", "A", "2025-01-02", 7, "3.00")],
        [("I1", "A", "2025-01-10", 3), ("I2", "A", "2025-03-10", 4)],
        [
            ("B1", "freight", "2025-01-20", "100.01", "value"),
            ("B2", "duty", "2025-02-20", "9.99", "value"),
        ],
        [("B1", "R1"), ("B2", "R1")],
    )
    per_bill = dict(
        con.execute(
            "SELECT bill_id, SUM(landed_cents) FROM match_landed GROUP BY bill_id"
        ).fetchall()
    )
    assert per_bill == {"B1": 10001, "B2": 999}
    assert failing(con) == {}


def test_negative_stock_issue_before_receipt_is_listed_and_costed_from_the_later_layer():
    con = build(
        [("R1", "A", "2025-02-02", 10, "2.00")],
        [("I1", "A", "2025-01-31", 5)],
    )
    assert con.execute("SELECT kind, ref_id, receipt_id, qty FROM exceptions").fetchall() == [
        ("negative_stock", "I1", "R1", 5)
    ]
    assert costs(con)["I1"][0] == money("10.00")
    jan = con.execute("SELECT closing FROM rollforward_restated WHERE month = DATE '2025-01-01'")
    assert jan.fetchone()[0] == money("-10.00")
    feb = con.execute("SELECT closing FROM rollforward_restated WHERE month = DATE '2025-02-01'")
    assert feb.fetchone()[0] == money("10.00")
    assert failing(con) == {}


def test_issue_beyond_all_receipts_is_unmatched():
    con = build(
        [("R1", "A", "2025-01-02", 4, "2.00")],
        [("I1", "A", "2025-01-10", 3), ("I2", "A", "2025-01-11", 3)],
    )
    assert con.execute("SELECT kind, ref_id, qty FROM exceptions").fetchall() == [
        ("unmatched", "I2", 2)
    ]
    assert costs(con)["I2"][0] == money("2.00")  # only the one matched unit is costed
    assert failing(con) == {}


def test_bill_posted_before_its_receipt_is_an_exception():
    con = build(
        [("R1", "A", "2025-03-02", 4, "2.00")],
        [],
        [("B1", "freight", "2025-03-01", "10.00", "value")],
        [("B1", "R1")],
    )
    assert con.execute("SELECT kind, ref_id, receipt_id FROM exceptions").fetchall() == [
        ("bill_before_receipt", "B1", "R1")
    ]
    assert failing(con) == {}


def test_count_gains_become_receipts_priced_from_the_latest_earlier_receipt():
    con = build(
        [("R1", "A", "2025-01-02", 10, "5.00"), ("R2", "A", "2025-01-10", 10, "6.00")],
        [],
        gains=[
            ("G1", "A", "2025-01-05", 2),
            ("G2", "A", "2025-01-15", 3),
            ("G3", "A", "2024-12-20", 1),
        ],
    )
    prices = dict(
        con.execute(
            "SELECT receipt_id, unit_price FROM stg_receipts WHERE source = 'count_gain'"
        ).fetchall()
    )
    assert prices == {"G1": Decimal("5"), "G2": Decimal("6"), "G3": Decimal("5")}
    layer_ids = [
        r[0]
        for r in con.execute("SELECT receipt_id FROM layers ORDER BY sku, cum_start").fetchall()
    ]
    assert layer_ids == ["G3", "R1", "G1", "R2", "G2"]


def test_rollforward_carries_closing_into_the_next_opening():
    con = build(
        [("R1", "A", "2025-01-10", 10, "2.00")],
        [("I1", "A", "2025-01-12", 4), ("I2", "A", "2025-03-05", 3)],
    )
    rows = con.execute(
        "SELECT month, opening, receipts, cogs, closing FROM rollforward_restated ORDER BY month"
    ).fetchall()
    assert [(str(r[0]), r[1], r[2], r[3], r[4]) for r in rows] == [
        ("2025-01-01", money("0.00"), money("20.00"), money("8.00"), money("12.00")),
        ("2025-02-01", money("12.00"), money("0.00"), money("0.00"), money("12.00")),
        ("2025-03-01", money("12.00"), money("0.00"), money("6.00"), money("6.00")),
    ]
    assert one(con, "SELECT COUNT(*) FROM month_grid") == 3
