"""The generator is deterministic and has the documented properties."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime

from fifo_cost_tracker import synth


def test_generation_is_deterministic(dataset, tmp_path):
    again = synth.generate()
    assert again.tables == dataset.tables
    assert again.truth == dataset.truth
    a, b = tmp_path / "a", tmp_path / "b"
    synth.write_dataset(dataset, a)
    synth.write_dataset(again, b)
    for path in sorted(a.iterdir()):
        assert path.read_bytes() == (b / path.name).read_bytes()


def test_a_different_seed_gives_different_data(dataset):
    other = synth.generate(seed=12)
    assert other.tables["receipts"] != dataset.tables["receipts"]


def test_sku_and_issue_volumes(dataset):
    skus = dataset.tables["skus"]
    assert len(skus) == 120
    assert len({s[1] for s in skus}) == 6
    issues = dataset.tables["issues"]
    assert len(issues) == 25_000
    kinds = Counter(i[4] for i in issues)
    assert kinds == {"sale": 23_750, "scrap": 500, "count_loss": 750}
    assert len(dataset.tables["count_gains"]) == 60


def test_receipt_and_bill_volumes(dataset):
    receipts = dataset.tables["receipts"]
    assert 1_300 <= len(receipts) <= 1_500
    vendors = {r[1].split("-")[1] for r in receipts}
    assert len(vendors) == 30
    bills = dataset.tables["landed_bills"]
    assert 300 <= len(bills) <= 340
    types = Counter(b[1] for b in bills)
    assert set(types) == {"freight", "duty", "brokerage"}
    basis = {b[1]: b[4] for b in bills}
    assert basis == {"freight": "weight", "duty": "value", "brokerage": "qty"}


def test_all_events_fall_inside_the_horizon(dataset):
    lo = datetime(2024, 7, 1)
    hi = datetime(2025, 12, 31, 23, 59, 59)
    for table, column in (("receipts", 3), ("issues", 2), ("count_gains", 2)):
        stamps = [r[column] for r in dataset.tables[table]]
        assert lo <= min(stamps) and max(stamps) <= hi, table
    assert max(b[2] for b in dataset.tables["landed_bills"]) <= date(2025, 12, 31)


def test_bills_post_five_to_seventy_five_days_after_receipt(dataset):
    receipt_date = {r[0]: r[3].date() for r in dataset.tables["receipts"]}
    posted = {b[0]: b[2] for b in dataset.tables["landed_bills"]}
    lags = [(posted[b] - receipt_date[r]).days for b, r in dataset.tables["landed_bill_receipts"]]
    assert min(lags) >= 5 and max(lags) <= 75


def test_freight_bills_cover_two_to_five_receipts(dataset):
    sizes = Counter(b for b, _ in dataset.tables["landed_bill_receipts"] if b.startswith("BL-"))
    assert sizes and all(2 <= n <= 5 for n in sizes.values())
    duty = Counter(b for b, _ in dataset.tables["landed_bill_receipts"] if b.startswith("DT-"))
    assert set(duty.values()) == {1}


def test_truth_file_round_trips(data_dir, dataset):
    on_disk = json.loads((data_dir / "truth.json").read_text())
    assert on_disk == json.loads(json.dumps(dataset.truth))
    assert set(on_disk) == {"seed", "BL-0042", "HV-0317", "DT-0815"}
    assert on_disk["BL-0042"]["amount"] == "12345.67"
    assert len(on_disk["BL-0042"]["receipts"]) == 3


def test_truth_freight_split_sums_to_the_bill(dataset):
    cents = sum(int(v.replace(".", "")) for v in dataset.truth["BL-0042"]["receipts"].values())
    assert cents == 1_234_567
