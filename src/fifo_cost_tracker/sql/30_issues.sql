-- Issue ranges: per SKU, cumulative quantity ranges [cum_start, cum_end)
-- in (issue_ts, issue_id) order.
CREATE OR REPLACE TABLE issue_ranges AS
WITH cum AS (
    SELECT issue_id, sku, issue_ts, issue_date, issue_month, qty, kind,
           CAST(SUM(qty) OVER (
               PARTITION BY sku ORDER BY issue_ts, issue_id
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
           ) AS BIGINT) AS cum_end
    FROM stg_issues
)
SELECT issue_id, sku, issue_ts, issue_date, issue_month, qty, kind,
       cum_end - qty AS cum_start, cum_end
FROM cum;
