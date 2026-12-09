-- Receipt layers: per SKU, cumulative quantity ranges [cum_start, cum_end)
-- in (receipt_ts, receipt_id) order.
CREATE OR REPLACE TABLE layers AS
WITH cum AS (
    SELECT receipt_id, po_id, sku, receipt_ts, receipt_date, receipt_month, qty, unit_price,
           price_micro, value_cents, source,
           CAST(SUM(qty) OVER (
               PARTITION BY sku ORDER BY receipt_ts, receipt_id
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
           ) AS BIGINT) AS cum_end
    FROM stg_receipts
)
SELECT receipt_id, po_id, sku, receipt_ts, receipt_date, receipt_month, qty, unit_price,
       price_micro, value_cents, source,
       cum_end - qty AS cum_start, cum_end
FROM cum;
