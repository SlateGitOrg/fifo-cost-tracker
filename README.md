# fifo-cost-tracker

[![CI](https://github.com/SlateGitOrg/fifo-cost-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/SlateGitOrg/fifo-cost-tracker/actions/workflows/ci.yml)

![fifo-cost-tracker](assets/hero.png)

FIFO inventory costing for a parts distributor, written as set-based SQL on an in-process DuckDB. Receipts and issues become cumulative-quantity ranges per SKU, and a range-overlap join produces the FIFO matches without a cursor loop. Freight, duty and brokerage bills that arrive weeks after the goods are allocated to the cent, consumed with the matches, and re-cost units that already shipped. Two roll-forwards (as booked and restated) meet in a per-bill bridge that nets to zero, and a Python perpetual simulator checks every match and base cost.

## The problem

A wholesale HVAC parts distributor values inventory at FIFO including landed cost: ocean freight, customs duty and brokerage. Those bills arrive two to ten weeks after the goods, usually after part of the receipt has shipped, and the ERP capitalises the whole bill into inventory on the day it posts. Month-end inventory is overstated, gross margin is wrong in the month of sale, and the spreadsheet that re-costs it never ties to the inventory roll-forward.

This project does the re-costing in SQL and proves it ties. Landed cost belongs to the receipt that caused it, so units sold before the bill posted carry their share of it. The as-booked view charges that share to COGS in the posting month (catch-up); the restated view charges it in the month of sale. The difference, bill by bill, is the schedule an auditor asks for when a bill crosses a month end. Catch-up counts every unit sold before the bill's posted date, including units sold earlier in the posting month itself; those are charged in the same month in both views, so a bill's catch-up can exceed its bridge.

## How it works

```mermaid
flowchart LR
    A[Receipts, count gains,<br/>issues, landed bills] --> B[10 staging<br/>integer cents and micro-dollars]
    B --> C[20 layers and 30 issue ranges<br/>cumulative quantity per SKU]
    C --> D[40 FIFO match<br/>range-overlap join]
    D -->|same issues| O[oracle.py<br/>perpetual simulator]
    B --> E[50 landed allocation<br/>largest remainder, to the cent]
    D --> F[60 issue cost<br/>cumulative rounding per layer]
    E --> F
    F --> G[70 roll-forward<br/>as booked and restated]
    F --> H[80 bridge<br/>per bill and month]
    G --> I[assertion queries<br/>zero rows = pass]
    H --> I
    D --> I
    E --> I
```

Layers run in numeric order from `src/fifo_cost_tracker/sql/`:

| Layer | Output |
|---|---|
| `10_staging` | typed inputs; count gains become receipts priced at the SKU's latest earlier receipt price; bills posted before their receipt are listed as exceptions |
| `20_layers`, `30_issues` | per SKU, ranges `[cum_start, cum_end)` for receipts in `(receipt_ts, receipt_id)` order and issues in `(issue_ts, issue_id)` order |
| `40_fifo_match` | `(issue_id, receipt_id, qty)` where the ranges overlap; a match to a layer received after the issue is `negative_stock`, issue quantity beyond all receipts is `unmatched` |
| `50_landed_alloc` | each bill split over its receipts by value, weight or quantity, largest remainder, ties to the lowest `receipt_id` |
| `60_issue_cost` | base cost and landed cost per match; landed cost before the bill's posted date is flagged catch-up |
| `70_rollforward` | `rollforward_as_booked` and `rollforward_restated` per SKU-month |
| `80_bridge` | restated minus as-booked landed COGS per bill and month |

Quantities are `INTEGER`, unit prices `DECIMAL(18,6)`, amounts `DECIMAL(18,2)`; rounding is half away from zero. The assertions in `src/fifo_cost_tracker/sql/assertions/` return offending rows: every issue matched or listed, no layer over-consumed, allocations sum to each bill, both roll-forwards tie per SKU-month, lifetime COGS is equal in the two views, the bridge nets to zero per bill, a fully consumed layer carries exactly its receipt value and allocations, and ids are unique.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

fifo-cost-tracker generate                      # synthetic inputs and truth.json into ./data
fifo-cost-tracker run                           # layers, then assertions; exit 1 prints failing rows
fifo-cost-tracker rollforward --month 2025-06   # both views; add --view as-booked|restated or --sku HV-0204
fifo-cost-tracker bridge --month 2025-06        # per-bill bridge and catch-up
fifo-cost-tracker exceptions
fifo-cost-tracker layers HV-0204
pytest -q
```

The data is synthetic (seed 11, see `fifo_cost_tracker.synth`): 120 SKUs in 6 categories, 18 months from 2024-07-01 with empty shelves at the start, about 1,400 receipts from 30 vendors, 25,000 issues (95% sales, 2% scrap, 3% count losses), 60 count gains and 320 landed bills posted 5 to 75 days after receipt. Three cases are planted and recorded in `truth.json`: freight bill `BL-0042` ($12,345.67 over three receipts by weight), SKU `HV-0317` with three sales shipped before the covering receipt, and duty bill `DT-0815` posted 70 days after its receipt when 80% of the units had shipped.

## Example output

Generated by the commands above on the seeded data.

```text
$ fifo-cost-tracker run
PASS  allocations_sum_to_bills
PASS  bridge_nets_to_zero
PASS  full_layers_carry_allocation
PASS  issues_fully_matched
PASS  layers_not_overconsumed
PASS  lifetime_cogs_equal
PASS  rollforward_ties_as_booked
PASS  rollforward_ties_restated
PASS  unique_ids
9/9 assertions passed

$ fifo-cost-tracker rollforward --month 2025-06
Roll-forward 2025-06, all SKUs
view          opening    receipts  landed_cap        cogs  catch_up     closing
---------  ----------  ----------  ----------  ----------  --------  ----------
as-booked  554,142.25  625,598.19    9,474.47  696,396.65  5,227.69  492,818.26
restated   559,760.91  625,598.19   19,133.99  699,020.61      0.00  505,472.48

$ fifo-cost-tracker bridge --month 2025-06 --limit 10
Bridge 2025-06: 56 bills with landed COGS
bill_id   restated  as_booked     bridge  catch_up
-------  ---------  ---------  ---------  --------
BL-0057   1,357.48   3,386.08  -2,028.60  2,028.60
BL-0063   1,876.85       0.00   1,876.85      0.00
DT-0767   1,720.29       0.00   1,720.29      0.00
DT-0815     785.03   1,962.57  -1,177.54  1,570.06
BL-0062     864.26       0.00     864.26      0.00
DT-0769     696.72       0.00     696.72      0.00
DT-0761     321.83   1,008.13    -686.30    752.22
BL-0061     413.87       0.00     413.87      0.00
BL-0065     361.87       0.00     361.87      0.00
BL-0064     294.74       0.00     294.74      0.00
TOTAL    22,460.20  19,836.24   2,623.96  5,227.69
(46 smaller bills not listed; the total covers all)

$ fifo-cost-tracker exceptions
kind            rows
--------------  ----
negative_stock     3

kind            sku      ref      receipt  qty
--------------  -------  -------  -------  ---
negative_stock  HV-0317  I009948  R000608    4
negative_stock  HV-0317  I010054  R000608    2
negative_stock  HV-0317  I010096  R000608    6

$ fifo-cost-tracker layers HV-0204
Layers of HV-0204
receipt  received          qty  unit_price  cum_start  cum_end  consumed  remaining    landed
-------  ----------------  ---  ----------  ---------  -------  --------  ---------  --------
R000714  2025-04-07 10:00  100    489.1511          0      100       100          0  1,962.57
R000939  2025-07-06 10:14   25     503.039        100      125        25          0      0.00
R001072  2025-08-10 10:32   30    488.3764        125      155        30          0      0.00
R001160  2025-09-07 12:32   20    491.3249        155      175        20          0      0.00
R001174  2025-09-17 12:40   20    495.0448        175      195        20          0      0.00
R001237  2025-10-19 12:45   25    507.1752        195      220        25          0  2,015.49
R001319  2025-11-29 13:40   25    496.5899        220      245        25          0      0.00
R001384  2025-12-22 12:12   25    496.3042        245      270        25          0      0.00
```

In June 2025 the as-booked view charges $5,227.69 of catch-up to COGS, mostly on bills that posted after units had shipped. `DT-0815` shows the planted case: $1,570.06 is the landed cost of the 80 units that shipped before the bill posted (`truth.json` holds the same figure), and the restated view spreads the bill over the months those units actually sold. Only $1,177.54 of it moves between months (the June bridge of -$1,177.54): 20 of the 80 units sold on 2 and 9 June, inside the posting month, so they are flagged as catch-up but charged in June in both views. `HV-0317` is the only SKU with exceptions: three sales that shipped before the covering receipt arrived.

## Design decisions

1. **Range overlap instead of a cursor.** An issue consumes the layer quantity that its cumulative range shares with the layer's cumulative range. One sort per SKU and one join replace a per-issue loop, and negative stock needs no special path: the match simply lands on a layer with a later `receipt_ts`. The cost is that matching ignores time, so the late-layer case is reported as an exception and not blocked.
2. **Integer arithmetic for every rounding step.** Money is carried as cents, unit prices as micro-dollars and weights as grams; half-away rounding is `(2n + d) // (2d)`, and the largest-remainder products use `HUGEINT`. DuckDB's decimal division returns floating point, so nothing is divided as a decimal. The price is that unit prices are limited to six decimals, which the staging layer relies on.
3. **Cumulative rounding per bill and layer.** Cost through the k-th consumed unit is `round(amount * k / layer_qty)` and each issue takes the difference, so a fully consumed layer carries exactly its receipt value and each bill's allocation, whatever the issue sizes. Rounding each bill separately means a layer's landed total is the sum of per-bill roundings, not the rounding of the sum; that is what makes the per-bill bridge exact.
4. **Closing is valued from the layers, not rolled.** `closing` is the value of the layer quantity still on hand at month end in that view, so `opening + receipts + landed capitalised - COGS = closing` is a real test of the flows. A layer consumed before it is received (negative stock) shows as negative inventory until the receipt posts.
5. **The oracle shares only the rounding rule.** `oracle.py` is a deque per SKU with a backlog queue for issues that found an empty shelf; it does not read the SQL layers, and tests compare matches and base costs issue by issue on 25 random small scenarios and on the seeded data. Receipts sort before issues at the same timestamp in both.
6. **Scrap and count losses are COGS.** Every issue kind relieves inventory through the same FIFO and is charged to COGS; the roll-forward does not split them out. Splitting by kind would be a filter on `issue_ranges.kind`, but the matches and ranges must still include every kind, because they all consume layers.

## Testing

125 tests, run with `pytest -q`:

- hand-computed fixtures (FIFO costs $62.00, $39.00 and $28.00 with 3 units and $21.00 closing; $1,000.00 allocated as $333.34, $333.33, $333.33; a 3-unit layer with $10.00 of freight consumed as $3.33, $3.34, $3.33; the late-bill case with restated landed COGS of $120.00 and $20.00, as-booked $0.00 and $140.00 including $120.00 catch-up, and a bridge of +$120.00 and -$120.00);
- the oracle against the SQL on 25 random scenarios and on all 25,000 seeded issues;
- every assertion query on the seeded data returns zero rows, and each one is shown to fail on corrupted tables;
- the seeded run recovers `truth.json` to the cent (`BL-0042` split, `DT-0815` catch-up, three `negative_stock` rows on `HV-0317`, no `unmatched`);
- every SQL file parses with sqlglot (DuckDB dialect), and two runs give identical outputs;
- the CLI on whitespace-collapsed, ANSI-stripped output.

## Project layout

```text
src/fifo_cost_tracker/
  sql/                 00_inputs.sql, 10_staging.sql ... 80_bridge.sql
  sql/assertions/      one query per check, zero rows = pass
  runner.py            runs the layers and assertions on in-process DuckDB
  oracle.py            event-by-event perpetual FIFO simulator
  synth.py             seeded data generator and truth.json
  money.py             exact integer rounding helpers
  report.py            plain-text tables
  cli.py               Typer commands
tests/                 fixtures, oracle, assertions, seeded data, SQL files, CLI
```

## License

MIT, see `LICENSE`.
