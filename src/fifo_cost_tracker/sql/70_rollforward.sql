-- SKU-month roll-forward in two views.
--   as_booked: landed cost is capitalised in the bill's posting month; units
--              issued before the posting are charged to COGS then (catch-up).
--   restated:  landed cost belongs to the receipt month, COGS to the issue month.
-- Closing is the value of the layer quantities still on hand at month end in
-- that view, computed from the layers; the roll-forward must tie to it.

CREATE OR REPLACE TABLE month_grid AS
WITH bounds AS (
    SELECT MIN(m) AS lo, MAX(m) AS hi
    FROM (
        SELECT receipt_month AS m FROM layers
        UNION ALL SELECT issue_month FROM issue_ranges
        UNION ALL SELECT posted_month FROM stg_bills
    )
)
SELECT CAST(g.g AS DATE) AS month
FROM bounds, generate_series(lo, hi, INTERVAL 1 MONTH) AS g(g);

CREATE OR REPLACE TABLE sku_months AS
WITH firsts AS (
    SELECT sku, MIN(m) AS first_month
    FROM (
        SELECT sku, receipt_month AS m FROM layers
        UNION ALL SELECT sku, issue_month FROM issue_ranges
        UNION ALL SELECT a.sku, b.posted_month
                  FROM landed_alloc a JOIN stg_bills b ON b.bill_id = a.bill_id
    )
    GROUP BY sku
)
SELECT f.sku, g.month
FROM firsts f
JOIN month_grid g ON g.month >= f.first_month;

-- Cumulative consumed quantity of every layer at the end of every month.
CREATE OR REPLACE TABLE layer_month AS
WITH monthly AS (
    SELECT receipt_id, issue_month, SUM(qty) AS qty
    FROM fifo_match GROUP BY receipt_id, issue_month
)
SELECT l.receipt_id, l.sku, sm.month, l.receipt_month, l.qty, l.price_micro, l.value_cents,
       CAST(COALESCE(SUM(c.qty) OVER (
           PARTITION BY l.receipt_id ORDER BY sm.month
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ), 0) AS BIGINT) AS consumed
FROM layers l
JOIN sku_months sm ON sm.sku = l.sku
LEFT JOIN monthly c ON c.receipt_id = l.receipt_id AND c.issue_month = sm.month;

-- Landed value still on hand per bill and layer at the end of every month.
CREATE OR REPLACE TABLE alloc_month AS
WITH rounded AS (
    SELECT lm.sku, lm.month, a.bill_id, lm.receipt_month, b.posted_month, a.alloc_cents,
           (2 * a.alloc_cents * lm.consumed + lm.qty) // (2 * lm.qty) AS through_cents
    FROM layer_month lm
    JOIN landed_alloc a ON a.receipt_id = lm.receipt_id
    JOIN stg_bills b ON b.bill_id = a.bill_id
)
SELECT sku, month, bill_id,
       (CASE WHEN receipt_month <= month THEN alloc_cents ELSE 0 END) - through_cents
         AS restated_cents,
       CASE WHEN posted_month <= month THEN alloc_cents - through_cents ELSE 0 END
         AS as_booked_cents
FROM rounded;

CREATE OR REPLACE TABLE sku_month_parts AS
WITH receipts_m AS (
    SELECT sku, receipt_month AS month, SUM(value_cents) AS cents FROM layers GROUP BY ALL
),
cap_restated AS (
    SELECT a.sku, l.receipt_month AS month, SUM(a.alloc_cents) AS cents
    FROM landed_alloc a JOIN layers l ON l.receipt_id = a.receipt_id GROUP BY ALL
),
cap_booked AS (
    SELECT a.sku, b.posted_month AS month, SUM(a.alloc_cents) AS cents
    FROM landed_alloc a JOIN stg_bills b ON b.bill_id = a.bill_id GROUP BY ALL
),
cogs_base AS (
    SELECT sku, issue_month AS month, SUM(base_cents) AS cents FROM match_cost GROUP BY ALL
),
cogs_restated AS (
    SELECT sku, restated_month AS month, SUM(landed_cents) AS cents
    FROM match_landed GROUP BY ALL
),
cogs_booked AS (
    SELECT sku, as_booked_month AS month, SUM(landed_cents) AS cents,
           SUM(CASE WHEN catch_up THEN landed_cents ELSE 0 END) AS catch_up_cents
    FROM match_landed GROUP BY ALL
),
layer_base AS (
    SELECT sku, month,
           SUM((CASE WHEN receipt_month <= month THEN value_cents ELSE 0 END)
               - (2 * price_micro * consumed + 10000) // 20000) AS cents
    FROM layer_month GROUP BY ALL
),
layer_landed AS (
    SELECT sku, month, SUM(restated_cents) AS restated_cents,
           SUM(as_booked_cents) AS as_booked_cents
    FROM alloc_month GROUP BY ALL
)
SELECT sm.sku, sm.month,
       CAST(COALESCE(r.cents, 0) AS BIGINT) AS receipts_cents,
       CAST(COALESCE(cr.cents, 0) AS BIGINT) AS cap_restated_cents,
       CAST(COALESCE(cb.cents, 0) AS BIGINT) AS cap_booked_cents,
       CAST(COALESCE(g.cents, 0) AS BIGINT) AS cogs_base_cents,
       CAST(COALESCE(sr.cents, 0) AS BIGINT) AS cogs_landed_restated_cents,
       CAST(COALESCE(sb.cents, 0) AS BIGINT) AS cogs_landed_booked_cents,
       CAST(COALESCE(sb.catch_up_cents, 0) AS BIGINT) AS catch_up_cents,
       CAST(COALESCE(lb.cents, 0) AS BIGINT) AS layer_base_cents,
       CAST(COALESCE(ll.restated_cents, 0) AS BIGINT) AS layer_restated_cents,
       CAST(COALESCE(ll.as_booked_cents, 0) AS BIGINT) AS layer_booked_cents
FROM sku_months sm
LEFT JOIN receipts_m r ON r.sku = sm.sku AND r.month = sm.month
LEFT JOIN cap_restated cr ON cr.sku = sm.sku AND cr.month = sm.month
LEFT JOIN cap_booked cb ON cb.sku = sm.sku AND cb.month = sm.month
LEFT JOIN cogs_base g ON g.sku = sm.sku AND g.month = sm.month
LEFT JOIN cogs_restated sr ON sr.sku = sm.sku AND sr.month = sm.month
LEFT JOIN cogs_booked sb ON sb.sku = sm.sku AND sb.month = sm.month
LEFT JOIN layer_base lb ON lb.sku = sm.sku AND lb.month = sm.month
LEFT JOIN layer_landed ll ON ll.sku = sm.sku AND ll.month = sm.month;

CREATE OR REPLACE TABLE rollforward_as_booked AS
WITH x AS (
    SELECT *, layer_base_cents + layer_booked_cents AS closing_cents
    FROM sku_month_parts
)
SELECT sku, month,
       CAST(COALESCE(LAG(closing_cents) OVER (PARTITION BY sku ORDER BY month), 0) * 0.01
            AS DECIMAL(18, 2)) AS opening,
       CAST(receipts_cents * 0.01 AS DECIMAL(18, 2)) AS receipts,
       CAST(cap_booked_cents * 0.01 AS DECIMAL(18, 2)) AS landed_capitalised,
       CAST(cogs_base_cents * 0.01 AS DECIMAL(18, 2)) AS cogs_base,
       CAST(cogs_landed_booked_cents * 0.01 AS DECIMAL(18, 2)) AS cogs_landed,
       CAST((cogs_base_cents + cogs_landed_booked_cents) * 0.01 AS DECIMAL(18, 2)) AS cogs,
       CAST(catch_up_cents * 0.01 AS DECIMAL(18, 2)) AS catch_up,
       CAST(closing_cents * 0.01 AS DECIMAL(18, 2)) AS closing
FROM x;

CREATE OR REPLACE TABLE rollforward_restated AS
WITH x AS (
    SELECT *, layer_base_cents + layer_restated_cents AS closing_cents
    FROM sku_month_parts
)
SELECT sku, month,
       CAST(COALESCE(LAG(closing_cents) OVER (PARTITION BY sku ORDER BY month), 0) * 0.01
            AS DECIMAL(18, 2)) AS opening,
       CAST(receipts_cents * 0.01 AS DECIMAL(18, 2)) AS receipts,
       CAST(cap_restated_cents * 0.01 AS DECIMAL(18, 2)) AS landed_capitalised,
       CAST(cogs_base_cents * 0.01 AS DECIMAL(18, 2)) AS cogs_base,
       CAST(cogs_landed_restated_cents * 0.01 AS DECIMAL(18, 2)) AS cogs_landed,
       CAST((cogs_base_cents + cogs_landed_restated_cents) * 0.01 AS DECIMAL(18, 2)) AS cogs,
       CAST(0 AS DECIMAL(18, 2)) AS catch_up,
       CAST(closing_cents * 0.01 AS DECIMAL(18, 2)) AS closing
FROM x;
