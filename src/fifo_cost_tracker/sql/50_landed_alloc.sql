-- Allocate each bill to its receipts by its basis, to the cent, with
-- largest-remainder rounding. Basis amounts are integers: value in
-- micro-dollars, weight in grams, quantity in units. Ties on the remainder
-- go to the lowest receipt_id.
CREATE OR REPLACE TABLE landed_basis AS
SELECT br.bill_id, br.receipt_id, l.sku, b.amount_cents, b.basis,
       CAST(CASE b.basis
                WHEN 'value' THEN l.qty * l.price_micro
                WHEN 'weight' THEN l.qty * s.unit_weight_g
                WHEN 'qty' THEN l.qty
            END AS HUGEINT) AS basis_amount
FROM stg_bill_receipts br
JOIN stg_bills b ON b.bill_id = br.bill_id
JOIN layers l ON l.receipt_id = br.receipt_id
JOIN stg_skus s ON s.sku = l.sku;

CREATE OR REPLACE TABLE landed_alloc AS
WITH totals AS (
    SELECT *, SUM(basis_amount) OVER (PARTITION BY bill_id) AS total_basis
    FROM landed_basis
),
shares AS (
    SELECT *,
           (CAST(amount_cents AS HUGEINT) * basis_amount) // total_basis AS floor_cents,
           (CAST(amount_cents AS HUGEINT) * basis_amount) % total_basis AS remainder
    FROM totals
    WHERE total_basis > 0
),
ranked AS (
    SELECT *,
           amount_cents - SUM(floor_cents) OVER (PARTITION BY bill_id) AS shortfall,
           ROW_NUMBER() OVER (PARTITION BY bill_id ORDER BY remainder DESC, receipt_id ASC) AS rk
    FROM shares
)
-- alloc_cents is the authoritative column; alloc_amount is the same value as
-- an exact decimal (a decimal times a decimal literal, never a float).
SELECT bill_id, receipt_id, sku, alloc_cents,
       CAST(CAST(alloc_cents AS DECIMAL(18, 0)) * 0.01 AS DECIMAL(18, 2)) AS alloc_amount
FROM (
    SELECT bill_id, receipt_id, sku,
           CAST(floor_cents + CASE WHEN rk <= shortfall THEN 1 ELSE 0 END AS BIGINT)
             AS alloc_cents
    FROM ranked
);
