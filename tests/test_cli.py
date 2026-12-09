"""Command line behaviour, asserted on whitespace-collapsed, ANSI-stripped output."""

from __future__ import annotations

import shutil

import pytest
from typer.testing import CliRunner

from fifo_cost_tracker.cli import app
from helpers import clean

runner = CliRunner()


def invoke(*args):
    result = runner.invoke(app, list(args), catch_exceptions=False)
    return result.exit_code, clean(result.output)


def test_generate_writes_the_inputs_and_truth(tmp_path):
    code, out = invoke("generate", "--out", str(tmp_path / "d"))
    assert code == 0
    assert "issues.csv 25,000 rows" in out
    assert "count_gains.csv 60 rows" in out
    names = sorted(p.name for p in (tmp_path / "d").iterdir())
    assert names == [
        "count_gains.csv",
        "issues.csv",
        "landed_bill_receipts.csv",
        "landed_bills.csv",
        "receipts.csv",
        "skus.csv",
        "truth.json",
    ]


def test_run_passes_all_assertions(data_dir):
    code, out = invoke("run", "--data", str(data_dir))
    assert code == 0
    assert "9/9 assertions passed" in out
    assert "PASS bridge_nets_to_zero" in out


def test_run_exits_one_and_prints_the_failing_rows(data_dir, tmp_path):
    bad = tmp_path / "bad"
    shutil.copytree(data_dir, bad)
    lines = (bad / "receipts.csv").read_text().splitlines()
    lines.append(lines[1])  # the same receipt twice
    (bad / "receipts.csv").write_text("\n".join(lines) + "\n")
    code, out = invoke("run", "--data", str(bad))
    assert code == 1
    assert "FAIL unique_ids: 1 offending rows" in out
    assert f"receipt_id {lines[1].split(',')[0]} 2" in out
    assert "assertions passed" in out


def test_rollforward_shows_both_views(data_dir, seeded):
    code, out = invoke("rollforward", "--month", "2025-06", "--data", str(data_dir))
    assert code == 0
    assert "Roll-forward 2025-06, all SKUs" in out
    booked = seeded.execute(
        "SELECT SUM(cogs), SUM(catch_up) FROM rollforward_as_booked WHERE month = DATE '2025-06-01'"
    ).fetchone()
    assert f"{booked[0]:,.2f}" in out and f"{booked[1]:,.2f}" in out
    assert "as-booked" in out and "restated" in out


def test_rollforward_one_view_and_one_sku(data_dir, seeded):
    code, out = invoke(
        "rollforward", "--month", "2025-06", "--view", "restated", "--sku", "HV-0204",
        "--data", str(data_dir),
    )  # fmt: skip
    assert code == 0
    assert "Roll-forward 2025-06, HV-0204" in out
    assert "as-booked" not in out.split("view")[-1]
    closing = seeded.execute(
        "SELECT closing FROM rollforward_restated WHERE sku = 'HV-0204' "
        "AND month = DATE '2025-06-01'"
    ).fetchone()[0]
    assert f"{closing:,.2f}" in out


def test_rollforward_rejects_a_bad_month(data_dir):
    code, out = invoke("rollforward", "--month", "2025-13", "--data", str(data_dir))
    assert code == 2
    assert "YYYY-MM" in out


def test_rollforward_of_an_unknown_sku_exits_one(data_dir):
    code, out = invoke(
        "rollforward", "--month", "2025-06", "--sku", "HV-0000", "--data", str(data_dir)
    )
    assert code == 1
    assert "no data for SKU HV-0000" in out
    assert "Roll-forward" not in out


def test_rollforward_of_a_month_outside_the_data_exits_one(data_dir):
    code, out = invoke("rollforward", "--month", "2031-01", "--data", str(data_dir))
    assert code == 1
    assert "no data for 2031-01" in out
    assert "Roll-forward" not in out


def test_bridge_lists_each_bills_catch_up(data_dir, dataset, seeded):
    code, out = invoke("bridge", "--month", "2025-06", "--limit", "60", "--data", str(data_dir))
    assert code == 0
    restated, booked, bridge, catch_up = seeded.execute(
        "SELECT restated_cogs, as_booked_cogs, bridge, catch_up FROM bridge "
        "WHERE bill_id = 'DT-0815' AND month = DATE '2025-06-01'"
    ).fetchone()
    assert str(catch_up) == dataset.truth["DT-0815"]["catch_up"]
    row = f"DT-0815 {restated:,.2f} {booked:,.2f} {bridge:,.2f} {catch_up:,.2f}"
    assert row in out
    total = seeded.execute("SELECT SUM(bridge) FROM bridge WHERE month = DATE '2025-06-01'")
    assert f"{total.fetchone()[0]:,.2f}" in out.split("TOTAL")[1]


def test_bridge_limit_lists_the_largest_bills_first(data_dir, seeded):
    code, out = invoke("bridge", "--month", "2025-06", "--limit", "2", "--data", str(data_dir))
    assert code == 0
    top = seeded.execute(
        "SELECT bill_id FROM bridge WHERE month = DATE '2025-06-01' "
        "ORDER BY abs(bridge) DESC, bill_id LIMIT 2"
    ).fetchall()
    first, second = (t[0] for t in top)
    assert out.index(first) < out.index(second) < out.index("TOTAL")
    assert "smaller bills not listed" in out


def test_exceptions_lists_the_three_negative_stock_rows(data_dir, dataset):
    code, out = invoke("exceptions", "--data", str(data_dir))
    assert code == 0
    assert "negative_stock 3" in out
    for issue in dataset.truth["HV-0317"]["early_sales"]:
        assert f"negative_stock HV-0317 {issue}" in out


def test_layers_shows_ranges_and_landed_cost(data_dir, dataset):
    receipt = dataset.truth["DT-0815"]["receipt_id"]
    code, out = invoke("layers", "HV-0204", "--data", str(data_dir))
    assert code == 0
    assert "Layers of HV-0204" in out
    assert f"{receipt} 2025-04-07 10:00 100" in out
    assert "1,962.57" in out


def test_layers_of_an_unknown_sku_exits_one(data_dir):
    code, _ = invoke("layers", "HV-0000", "--data", str(data_dir))
    assert code == 1


def test_a_missing_data_directory_is_a_usage_error(tmp_path):
    code, out = invoke("run", "--data", str(tmp_path / "nope"))
    assert code == 2
    assert "fifo-cost-tracker generate" in out


@pytest.mark.parametrize("command", ["run", "bridge", "exceptions"])
def test_help_is_available(command):
    code, out = invoke(command, "--help")
    assert code == 0
    assert "--data" in out
