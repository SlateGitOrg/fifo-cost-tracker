-- Base cost per match, by cumulative rounding on the layer's consumed units:
-- cost through the k-th unit = round(price * k, 2); a match takes the
-- difference, so a fully consumed layer carries exactly its receipt value.
CREATE OR REPLACE TABLE match_cost AS
SELECT issue_id, receipt_id, sku, qty, layer_from, layer_to, layer_qty,
       issue_ts, issue_date, issue_month, kind,
       (2 * price_micro * layer_to + 10000) // 20000
         - (2 * price_micro * layer_from + 10000) // 20000 AS base_cents
FROM fifo_match;

-- Landed cost per match and bill. Landed through the k-th consumed unit of a
-- layer = round(alloc * k / layer_qty, 2); each match takes the difference, so
-- a fully consumed layer carries exactly its allocation. A match dated before
-- the bill's posted date is catch-up: the as-booked view charges it to COGS in
-- the posting month, the restated view in the issue month. A match in the same
-- month as the posting but before the posted date is flagged too, although both
-- views charge it in that same month, so catch_up can exceed the bridge.
CREATE OR REPLACE TABLE match_landed AS
WITH cost AS (
    SELECT m.issue_id, m.receipt_id, m.sku, a.bill_id, m.issue_date, m.issue_month,
           b.posted_date, b.posted_month,
           (2 * a.alloc_cents * m.layer_to + m.layer_qty) // (2 * m.layer_qty)
             - (2 * a.alloc_cents * m.layer_from + m.layer_qty) // (2 * m.layer_qty)
             AS landed_cents
    FROM fifo_match m
    JOIN landed_alloc a ON a.receipt_id = m.receipt_id
    JOIN stg_bills b ON b.bill_id = a.bill_id
)
SELECT issue_id, receipt_id, sku, bill_id, landed_cents,
       issue_date < posted_date AS catch_up,
       issue_month AS restated_month,
       CASE WHEN issue_date < posted_date THEN posted_month ELSE issue_month END
         AS as_booked_month
FROM cost;

CREATE OR REPLACE TABLE issue_cost AS
WITH base AS (
    SELECT issue_id, SUM(base_cents) AS base_cents FROM match_cost GROUP BY issue_id
),
landed AS (
    SELECT issue_id, SUM(landed_cents) AS landed_cents,
           SUM(CASE WHEN catch_up THEN landed_cents ELSE 0 END) AS catch_up_cents
    FROM match_landed GROUP BY issue_id
)
SELECT i.issue_id, i.sku, i.issue_date, i.kind, i.qty,
       CAST(COALESCE(b.base_cents, 0) AS BIGINT) AS base_cents,
       CAST(COALESCE(l.landed_cents, 0) AS BIGINT) AS landed_cents,
       CAST(COALESCE(l.catch_up_cents, 0) AS BIGINT) AS catch_up_cents,
       CAST(COALESCE(b.base_cents, 0) * 0.01 AS DECIMAL(18, 2)) AS base_cost,
       CAST(COALESCE(l.landed_cents, 0) * 0.01 AS DECIMAL(18, 2)) AS landed_cost,
       CAST((COALESCE(b.base_cents, 0) + COALESCE(l.landed_cents, 0)) * 0.01
            AS DECIMAL(18, 2)) AS total_cost
FROM issue_ranges i
LEFT JOIN base b ON b.issue_id = i.issue_id
LEFT JOIN landed l ON l.issue_id = i.issue_id;
