-- Typed staging. Money is carried as integer cents and unit prices as integer
-- micro-dollars so every rounding step is exact integer arithmetic.
-- Rounding is half away from zero: for x >= 0, round(x / d) = (2x + d) // (2d).

CREATE OR REPLACE TABLE stg_skus AS
SELECT sku, category, unit_weight_kg,
       CAST(unit_weight_kg * 1000 AS BIGINT) AS unit_weight_g
FROM skus;

-- Count gains are priced at the SKU's latest receipt price at or before the
-- gain; with no earlier receipt they take the SKU's first receipt price.
CREATE OR REPLACE TABLE stg_gain_prices AS
WITH candidates AS (
    SELECT g.gain_id, r.unit_price,
           ROW_NUMBER() OVER (
               PARTITION BY g.gain_id
               ORDER BY (r.receipt_ts <= g.ts) DESC,
                        CASE WHEN r.receipt_ts <= g.ts THEN r.receipt_ts END DESC,
                        CASE WHEN r.receipt_ts > g.ts THEN r.receipt_ts END ASC,
                        r.receipt_id DESC
           ) AS rn
    FROM count_gains g
    JOIN receipts r ON r.sku = g.sku
)
SELECT gain_id, unit_price FROM candidates WHERE rn = 1;

CREATE OR REPLACE TABLE stg_receipts AS
WITH unioned AS (
    SELECT receipt_id, po_id, sku, receipt_ts, qty, unit_price, 'receipt' AS source
    FROM receipts
    UNION ALL
    SELECT g.gain_id, 'COUNT-' || g.gain_id, g.sku, g.ts, g.qty, p.unit_price, 'count_gain'
    FROM count_gains g
    JOIN stg_gain_prices p ON p.gain_id = g.gain_id
)
SELECT receipt_id, po_id, sku, receipt_ts, CAST(receipt_ts AS DATE) AS receipt_date,
       CAST(date_trunc('month', receipt_ts) AS DATE) AS receipt_month,
       qty, unit_price, source,
       CAST(unit_price * 1000000 AS BIGINT) AS price_micro,
       (2 * CAST(unit_price * 1000000 AS BIGINT) * qty + 10000) // 20000 AS value_cents
FROM unioned;

CREATE OR REPLACE TABLE stg_issues AS
SELECT issue_id, sku, issue_ts, CAST(issue_ts AS DATE) AS issue_date,
       CAST(date_trunc('month', issue_ts) AS DATE) AS issue_month, qty, kind
FROM issues;

CREATE OR REPLACE TABLE stg_bills AS
SELECT bill_id, bill_type, posted_date,
       CAST(date_trunc('month', posted_date) AS DATE) AS posted_month,
       amount, CAST(amount * 100 AS BIGINT) AS amount_cents, basis
FROM landed_bills;

CREATE OR REPLACE TABLE stg_bill_receipts AS
SELECT DISTINCT bill_id, receipt_id FROM landed_bill_receipts;

-- A bill posted before the receipt it covers arrived is an exception.
CREATE OR REPLACE TABLE stg_exceptions AS
SELECT 'bill_before_receipt' AS kind, r.sku AS sku, b.bill_id AS ref_id,
       r.receipt_id AS receipt_id, CAST(NULL AS INTEGER) AS qty
FROM stg_bill_receipts br
JOIN stg_bills b ON b.bill_id = br.bill_id
JOIN stg_receipts r ON r.receipt_id = br.receipt_id
WHERE b.posted_date < r.receipt_date;
