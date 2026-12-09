-- Per bill and month: restated landed COGS minus as-booked landed COGS.
-- Every matched unit's landed cost is charged once in each view, so the
-- bridge of a bill nets to zero across months.
CREATE OR REPLACE TABLE bridge AS
WITH restated AS (
    SELECT bill_id, restated_month AS month, SUM(landed_cents) AS cents
    FROM match_landed GROUP BY ALL
),
booked AS (
    SELECT bill_id, as_booked_month AS month, SUM(landed_cents) AS cents,
           SUM(CASE WHEN catch_up THEN landed_cents ELSE 0 END) AS catch_up_cents
    FROM match_landed GROUP BY ALL
)
SELECT COALESCE(r.bill_id, b.bill_id) AS bill_id,
       COALESCE(r.month, b.month) AS month,
       CAST(COALESCE(r.cents, 0) AS BIGINT) AS restated_cents,
       CAST(COALESCE(b.cents, 0) AS BIGINT) AS as_booked_cents,
       CAST(COALESCE(b.catch_up_cents, 0) AS BIGINT) AS catch_up_cents,
       CAST(COALESCE(r.cents, 0) * 0.01 AS DECIMAL(18, 2)) AS restated_cogs,
       CAST(COALESCE(b.cents, 0) * 0.01 AS DECIMAL(18, 2)) AS as_booked_cogs,
       CAST((COALESCE(r.cents, 0) - COALESCE(b.cents, 0)) * 0.01 AS DECIMAL(18, 2)) AS bridge,
       CAST(COALESCE(b.catch_up_cents, 0) * 0.01 AS DECIMAL(18, 2)) AS catch_up
FROM restated r
FULL OUTER JOIN booked b ON b.bill_id = r.bill_id AND b.month = r.month;
