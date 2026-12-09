"""Deterministic synthetic data for a wholesale HVAC parts distributor (seed 11).

Realistic properties
  * 120 SKUs in 6 categories, 18 months (2024-07-01 to 2025-12-31), starting from empty
    shelves; demand is skewed across SKUs and seasonal (summer and winter peaks).
  * 25,000 issues: 95% sales, 2% scrap, 3% count losses; 60 count gains.
  * About 1,400 receipts from 30 vendors. Replenishment is demand driven: a receipt is
    inserted shortly before the first issue that the shelf could not cover, so stock never
    goes negative except where planted.
  * About 320 landed bills: ocean freight per container across 2-5 receipts (weight basis),
    duty per receipt (value basis) and brokerage per container (quantity basis), posted 5-75
    days after the goods arrived.

Planted, with the exact answers in truth.json
  * Container freight bill BL-0042 for $12,345.67 over three receipts, allocated by weight.
  * SKU HV-0317 with exactly three sales shipped before the covering receipt.
  * Duty bill DT-0815, posted 70 days after its receipt when 80% of the units had shipped.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from .money import cents_to_decimal
from .runner import INPUT_COLUMNS, INPUT_TABLES

SEED = 11
HORIZON_START = date(2024, 7, 1)
HORIZON_END = date(2025, 12, 31)
N_SKUS = 120
N_ISSUES = 25_000
N_GAINS = 60
N_VENDORS = 30
N_CONTAINERS = 100  # 99 random plus the planted BL-0042
N_DUTY_RANDOM = 120
LOTS_PER_SKU = 11.8

# category: (price low, price high, weight low kg, weight high kg, demand factor)
CATEGORIES: dict[str, tuple[float, float, float, float, float]] = {
    "compressors": (180.0, 950.0, 9.0, 24.0, 0.35),
    "motors_fans": (45.0, 260.0, 2.5, 9.0, 0.7),
    "controls": (12.0, 120.0, 0.05, 0.6, 1.2),
    "coils_heat_exchangers": (90.0, 520.0, 6.0, 30.0, 0.5),
    "filters_belts": (3.0, 28.0, 0.1, 1.2, 2.2),
    "refrigerant_fittings": (4.0, 60.0, 0.05, 1.5, 1.8),
}
MONTH_DEMAND = {1: 1.15, 2: 1.0, 3: 0.8, 4: 0.8, 5: 1.0, 6: 1.5, 7: 1.6, 8: 1.45, 9: 0.9,
                10: 0.8, 11: 0.9, 12: 1.2}  # fmt: skip

NEGATIVE_SKU = "HV-0317"
DUTY_SKU = "HV-0204"
FREIGHT_BILL = "BL-0042"
DUTY_BILL = "DT-0815"

TS_FORMAT = "%Y-%m-%d %H:%M:%S"


@dataclass
class _Receipt:
    sku: str
    ts: datetime
    qty: int
    price: Decimal | None = None
    planted: bool = False
    gain: bool = False
    seq: int = 0
    receipt_id: str = ""
    po_id: str = ""
    vendor: int = 0


@dataclass
class Dataset:
    tables: dict[str, list[tuple[Any, ...]]]
    truth: dict[str, Any] = field(default_factory=dict)


def _q4(value: float) -> Decimal:
    return Decimal(f"{value:.4f}")


def _day_ts(rng: np.random.Generator, day: date, lo_h: int = 7, hi_h: int = 18) -> datetime:
    seconds = int(rng.integers(lo_h * 3600, hi_h * 3600))
    return datetime.combine(day, time()) + timedelta(seconds=seconds)


def _make_skus(rng: np.random.Generator) -> list[tuple[str, str, Decimal, float, float]]:
    """(sku, category, unit weight, base price, demand weight) sorted by sku."""
    special = {NEGATIVE_SKU, DUTY_SKU}
    pool = [n for n in range(1, 1000) if f"HV-{n:04d}" not in special]
    picked = sorted(int(n) for n in rng.choice(pool, size=N_SKUS - len(special), replace=False))
    ids = sorted([f"HV-{n:04d}" for n in picked] + sorted(special))
    names = list(CATEGORIES)
    order = rng.permutation(N_SKUS)
    rows = []
    for position, sku in enumerate(ids):
        category = names[int(order[position]) % len(names)]
        p_lo, p_hi, w_lo, w_hi, factor = CATEGORIES[category]
        price = float(np.exp(rng.uniform(np.log(p_lo), np.log(p_hi))))
        weight = Decimal(f"{rng.uniform(w_lo, w_hi):.3f}")
        demand = float(rng.lognormal(0.0, 0.8)) * factor
        rows.append((sku, category, weight, price, demand))
    return rows


def _month_day_weights() -> tuple[list[date], np.ndarray]:
    days = []
    d = HORIZON_START
    while d <= HORIZON_END:
        days.append(d)
        d += timedelta(days=1)
    weights = np.array([MONTH_DEMAND[d.month] for d in days], dtype=float)
    return days, weights / weights.sum()


def _ceil5(n: int) -> int:
    return n if n < 10 else ((n + 4) // 5) * 5


def generate(seed: int = SEED) -> Dataset:
    rng = np.random.default_rng(seed)
    skus = _make_skus(rng)
    sku_ids = [s[0] for s in skus]
    weight_of = {s[0]: s[2] for s in skus}
    base_price = {s[0]: s[3] for s in skus}
    demand = np.array([s[4] for s in skus], dtype=float)
    demand = demand / demand.sum()
    ordinary = [s for s in sku_ids if s not in (NEGATIVE_SKU, DUTY_SKU)]

    # ---- scripted flows -------------------------------------------------------------------
    scripted_issues: list[tuple[str, datetime, int]] = []  # (sku, ts, qty), all sales
    exempt_pairs: set[tuple[str, datetime]] = set()
    neg_sales = [
        (datetime(2025, 2, 3, 10, 15, 0), 4),
        (datetime(2025, 2, 5, 14, 40, 0), 2),
        (datetime(2025, 2, 7, 9, 5, 0), 6),
    ]
    for ts, qty in neg_sales:
        scripted_issues.append((NEGATIVE_SKU, ts, qty))
        exempt_pairs.add((NEGATIVE_SKU, ts))
    neg_cover_ts = datetime(2025, 2, 10, 8, 0, 0)

    duty_receipt_ts = datetime(2025, 4, 7, 10, 0, 0)
    duty_sales = [
        (datetime(2025, 4, 21, 11, 30, 0), 20),
        (datetime(2025, 5, 5, 9, 45, 0), 15),
        (datetime(2025, 5, 19, 15, 10, 0), 25),
        (datetime(2025, 6, 2, 13, 0, 0), 10),
        (datetime(2025, 6, 9, 10, 20, 0), 10),
        (datetime(2025, 6, 20, 16, 5, 0), 20),
    ]
    for ts, qty in duty_sales:
        scripted_issues.append((DUTY_SKU, ts, qty))

    floors = {
        NEGATIVE_SKU: neg_cover_ts,
        DUTY_SKU: datetime(2025, 6, 20, 16, 5, 0),
    }
    random_from = {
        NEGATIVE_SKU: date(2025, 2, 11),
        DUTY_SKU: date(2025, 7, 1),
    }

    scheduled: dict[str, list[_Receipt]] = {s: [] for s in sku_ids}
    neg_receipt = _Receipt(NEGATIVE_SKU, neg_cover_ts, 150, planted=True)
    duty_receipt = _Receipt(DUTY_SKU, duty_receipt_ts, 100, planted=True)
    scheduled[NEGATIVE_SKU].append(neg_receipt)
    scheduled[DUTY_SKU].append(duty_receipt)
    freight_skus = sorted(str(s) for s in rng.choice(ordinary, size=3, replace=False))
    freight_qty = {freight_skus[0]: 120, freight_skus[1]: 75, freight_skus[2]: 210}
    freight_ts = datetime(2025, 3, 11, 9, 20, 0)
    freight_receipts = [
        _Receipt(sku, freight_ts + timedelta(minutes=7 * k), freight_qty[sku], planted=True)
        for k, sku in enumerate(freight_skus)
    ]
    for receipt in freight_receipts:
        scheduled[receipt.sku].append(receipt)

    # ---- count gains ----------------------------------------------------------------------
    days, day_p = _month_day_weights()
    gains: list[tuple[str, datetime, int]] = []
    gain_skus = rng.choice(ordinary, size=N_GAINS, replace=True)
    for sku in gain_skus:
        # gains start after the first month so a receipt exists to price them from
        day = days[int(rng.integers(45, len(days)))]
        gains.append((str(sku), _day_ts(rng, day, 7, 17), int(rng.integers(1, 7))))
    for sku, ts, qty in gains:
        scheduled[sku].append(_Receipt(sku, ts, qty, gain=True))

    # ---- random issues --------------------------------------------------------------------
    n_random = N_ISSUES - len(scripted_issues)
    n_sale = round(N_ISSUES * 0.95) - len(scripted_issues)
    n_scrap = round(N_ISSUES * 0.02)
    n_loss = N_ISSUES - round(N_ISSUES * 0.95) - n_scrap
    kinds = np.array(["sale"] * n_sale + ["scrap"] * n_scrap + ["count_loss"] * n_loss)
    assert len(kinds) == n_random
    kinds = kinds[rng.permutation(n_random)]
    sku_draw = rng.choice(N_SKUS, size=n_random, p=demand)
    day_draw = rng.choice(len(days), size=n_random, p=day_p)
    sec_draw = rng.integers(7 * 3600, 18 * 3600, size=n_random)
    geo = np.minimum(rng.geometric(0.2, size=n_random), 40)
    small = rng.integers(1, 4, size=n_random)

    per_sku: dict[str, list[tuple[datetime, int, str, bool]]] = {s: [] for s in sku_ids}
    for k in range(n_random):
        sku = sku_ids[int(sku_draw[k])]
        day = days[int(day_draw[k])]
        if sku in random_from and day < random_from[sku]:
            span = (HORIZON_END - random_from[sku]).days + 1
            day = random_from[sku] + timedelta(days=int(rng.integers(0, span)))
        ts = datetime.combine(day, time()) + timedelta(seconds=int(sec_draw[k]))
        kind = str(kinds[k])
        qty = int(geo[k]) if kind == "sale" else int(small[k])
        per_sku[sku].append((ts, qty, kind, False))
    for sku, ts, qty in scripted_issues:
        per_sku[sku].append((ts, qty, "sale", (sku, ts) in exempt_pairs))

    # ---- demand-driven replenishment ------------------------------------------------------
    start_floor = datetime.combine(HORIZON_START, time(6, 0))
    receipts: list[_Receipt] = []
    for sku in sku_ids:
        issues = sorted(per_sku[sku], key=lambda e: (e[0], e[1]))
        units = sum(e[1] for e in issues if not e[3])
        lot_target = max(units / LOTS_PER_SKU, 5.0)
        sched = sorted(scheduled[sku], key=lambda r: r.ts)
        floor = floors.get(sku, start_floor)
        on_hand = 0
        si = 0
        for ts, qty, _kind, is_exempt in issues:
            while si < len(sched) and sched[si].ts <= ts:
                on_hand += sched[si].qty
                si += 1
            if not is_exempt and on_hand < qty:
                need = qty - on_hand
                lot = _ceil5(max(need, int(lot_target * rng.uniform(0.75, 1.25))))
                lead = int(rng.integers(2, 10))
                cand = datetime.combine(ts.date() - timedelta(days=lead), time(6, 0))
                cand += timedelta(seconds=int(rng.integers(0, 8 * 3600)))
                cand = max(cand, floor + timedelta(hours=1))
                receipts.append(_Receipt(sku, cand, lot))
                on_hand += lot
            on_hand -= qty
    for sku in sku_ids:
        receipts.extend(r for r in scheduled[sku] if not r.gain)  # gains go to count_gains

    # ---- order, price and number the receipts ---------------------------------------------
    for k, r in enumerate(sorted(receipts, key=lambda r: (r.ts, r.sku, r.qty))):
        r.seq = k
    receipts.sort(key=lambda r: (r.ts, r.sku, r.seq))
    walk: dict[str, Decimal] = {}
    for r in receipts:
        if r.price is not None:
            walk[r.sku] = r.price
            continue
        last = float(walk.get(r.sku, _q4(base_price[r.sku])))
        nxt = last * float(rng.uniform(0.97, 1.05))
        nxt = min(max(nxt, base_price[r.sku] * 0.6), base_price[r.sku] * 1.8)
        r.price = _q4(nxt)
        walk[r.sku] = r.price
    for n, r in enumerate(receipts, start=1):
        r.receipt_id = f"R{n:06d}"
        r.vendor = int(rng.integers(1, N_VENDORS + 1))

    # ---- containers and landed bills ------------------------------------------------------
    bills: list[tuple[str, str, date, int, str]] = []  # id, type, posted, cents, basis
    links: list[tuple[str, str]] = []
    by_id = {r.receipt_id: r for r in receipts}
    last_ok = HORIZON_END - timedelta(days=10)

    planted_ids = sorted(r.receipt_id for r in receipts if r.planted)
    freight_ids = sorted(r.receipt_id for r in freight_receipts)
    duty_receipt_id = duty_receipt.receipt_id
    neg_receipt_id = neg_receipt.receipt_id

    eligible: dict[date, list[str]] = {}
    for r in receipts:
        if r.receipt_id in planted_ids or r.ts.date() > last_ok:
            continue
        eligible.setdefault(r.ts.date(), []).append(r.receipt_id)
    candidate_days = sorted(
        d for d, ids in eligible.items() if len({by_id[i].sku for i in ids}) >= 2
    )
    chosen_idx = sorted(
        int(i)
        for i in rng.choice(
            len(candidate_days), size=min(N_CONTAINERS - 1, len(candidate_days)), replace=False
        )
    )
    containers: list[tuple[date, list[str]]] = []
    for i in chosen_idx:
        day = candidate_days[i]
        ids = eligible[day]
        distinct: dict[str, str] = {}
        for rid in (ids[int(j)] for j in rng.permutation(len(ids))):
            distinct.setdefault(by_id[rid].sku, rid)
        take = min(int(rng.integers(2, 6)), len(distinct))
        members = sorted(sorted(distinct.values())[:take])
        containers.append((day, members))

    def lag_days(day: date, lo: int, hi: int) -> int:
        """Days from receipt to posting, kept inside the horizon (never fewer than lo)."""
        return int(rng.integers(lo, min(hi, (HORIZON_END - day).days) + 1))

    def freight_cents(members: list[str]) -> int:
        grams = sum(by_id[m].qty * weight_of[by_id[m].sku] for m in members)
        return int(round((float(grams) * rng.uniform(1.4, 3.2) + rng.uniform(350, 900)) * 100))

    freight_no = [n for n in range(1, N_CONTAINERS + 1) if n != 42]
    container_receipts: list[str] = []
    for k, (day, members) in enumerate(containers):
        number = freight_no[k]
        lag = lag_days(day, 5, 45)
        bills.append((f"BL-{number:04d}", "freight", day + timedelta(days=lag),
                      freight_cents(members), "weight"))  # fmt: skip
        brok = int(round((145 + 38 * len(members) + rng.uniform(0, 60)) * 100))
        bills.append((f"BR-{number:04d}", "brokerage", day + timedelta(days=lag_days(day, 5, 30)),
                      brok, "qty"))  # fmt: skip
        for m in members:
            links.append((f"BL-{number:04d}", m))
            links.append((f"BR-{number:04d}", m))
            container_receipts.append(m)
    # planted container freight
    bills.append((FREIGHT_BILL, "freight", date(2025, 4, 2), 1_234_567, "weight"))
    for m in freight_ids:
        links.append((FREIGHT_BILL, m))
    # duty per receipt on a share of the container receipts
    duty_n = min(N_DUTY_RANDOM, len(container_receipts))
    duty_pick = sorted(
        container_receipts[int(i)]
        for i in rng.choice(len(container_receipts), size=duty_n, replace=False)
    )
    duty_numbers = [n for n in range(701, 701 + duty_n + 1) if n != 815]
    for k, rid in enumerate(duty_pick):
        r = by_id[rid]
        value_cents = int(round(float(r.price) * r.qty * 100))
        cents = max(int(round(value_cents * float(rng.uniform(0.025, 0.12)))), 100)
        lag = lag_days(r.ts.date(), 10, 75)
        bills.append((f"DT-{duty_numbers[k]:04d}", "duty", r.ts.date() + timedelta(days=lag),
                      cents, "value"))  # fmt: skip
        links.append((f"DT-{duty_numbers[k]:04d}", rid))
    duty_posted = duty_receipt_ts.date() + timedelta(days=70)
    bills.append((DUTY_BILL, "duty", duty_posted, 196_257, "value"))
    links.append((DUTY_BILL, duty_receipt_id))
    bills.sort(key=lambda b: b[0])
    links.sort()

    # ---- po ids ---------------------------------------------------------------------------
    po_of: dict[str, str] = {}
    po_n = 0
    for _day, members in sorted(containers):
        vendor = by_id[members[0]].vendor
        po_n += 1
        for m in members:
            by_id[m].vendor = vendor
            po_of[m] = f"PO-V{vendor:02d}-{po_n:05d}"
    for r in receipts:
        if r.receipt_id not in po_of:
            po_n += 1
            po_of[r.receipt_id] = f"PO-V{r.vendor:02d}-{po_n:05d}"

    # ---- ids for issues and gains ---------------------------------------------------------
    issue_rows: list[tuple[str, datetime, int, str]] = []
    for sku in sku_ids:
        for ts, qty, kind, _ex in per_sku[sku]:
            issue_rows.append((sku, ts, qty, kind))
    issue_rows.sort(key=lambda e: (e[1], e[0], e[2], e[3]))
    issues_out = [
        (f"I{n:06d}", sku, ts, qty, kind) for n, (sku, ts, qty, kind) in enumerate(issue_rows, 1)
    ]
    gains.sort(key=lambda g: (g[1], g[0], g[2]))
    gains_out = [(f"G{n:04d}", sku, ts, qty) for n, (sku, ts, qty) in enumerate(gains, 1)]

    tables: dict[str, list[tuple[Any, ...]]] = {
        "skus": [(s[0], s[1], s[2]) for s in skus],
        "receipts": [
            (r.receipt_id, po_of[r.receipt_id], r.sku, r.ts, r.qty, r.price) for r in receipts
        ],
        "issues": issues_out,
        "count_gains": gains_out,
        "landed_bills": [(b[0], b[1], b[2], cents_to_decimal(b[3]), b[4]) for b in bills],
        "landed_bill_receipts": links,
    }
    truth = _truth(tables, by_id, freight_ids, duty_receipt_id, neg_receipt_id, seed)
    return Dataset(tables, truth)


def _largest_remainder(total_cents: int, weights: dict[str, Fraction]) -> dict[str, int]:
    """Largest-remainder split with exact fractions; ties go to the lowest id."""
    whole = sum(weights.values())
    exact = {k: Fraction(total_cents) * w / whole for k, w in weights.items()}
    floors = {k: int(v) for k, v in exact.items()}
    short = total_cents - sum(floors.values())
    order = sorted(exact, key=lambda k: (-(exact[k] - floors[k]), k))
    for k in order[:short]:
        floors[k] += 1
    return floors


def _half_up(value: Fraction) -> int:
    return int(value + Fraction(1, 2))


def _truth(
    tables: dict[str, list[tuple[Any, ...]]],
    by_id: dict[str, _Receipt],
    freight_ids: list[str],
    duty_receipt_id: str,
    neg_receipt_id: str,
    seed: int,
) -> dict[str, Any]:
    weight = {r[0]: r[2] for r in tables["skus"]}
    split = _largest_remainder(
        1_234_567,
        {rid: Fraction(by_id[rid].qty) * Fraction(weight[by_id[rid].sku]) for rid in freight_ids},
    )
    duty_amount = 196_257
    duty_receipt = by_id[duty_receipt_id]
    shipped = 80
    catch_up = _half_up(Fraction(duty_amount * shipped, duty_receipt.qty))
    early = sorted(
        i[0] for i in tables["issues"] if i[1] == NEGATIVE_SKU and i[2] < by_id[neg_receipt_id].ts
    )
    return {
        "seed": seed,
        FREIGHT_BILL: {
            "amount": "12345.67",
            "basis": "weight",
            "receipts": {rid: str(cents_to_decimal(c)) for rid, c in sorted(split.items())},
        },
        NEGATIVE_SKU: {
            "covering_receipt": neg_receipt_id,
            "early_sales": early,
            "negative_stock_rows": len(early),
        },
        DUTY_BILL: {
            "receipt_id": duty_receipt_id,
            "amount": "1962.57",
            "days_after_receipt": 70,
            "receipt_qty": duty_receipt.qty,
            "units_shipped_before_posting": shipped,
            "catch_up": str(cents_to_decimal(catch_up)),
        },
    }


def _cell(value: Any) -> str:
    if isinstance(value, datetime):
        return value.strftime(TS_FORMAT)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def write_dataset(dataset: Dataset, out_dir: Path) -> None:
    """Write the six input CSVs and truth.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for table in INPUT_TABLES:
        with open(out_dir / f"{table}.csv", "w", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(INPUT_COLUMNS[table])
            for row in dataset.tables[table]:
                writer.writerow([_cell(v) for v in row])
    (out_dir / "truth.json").write_text(json.dumps(dataset.truth, indent=2, sort_keys=True) + "\n")
