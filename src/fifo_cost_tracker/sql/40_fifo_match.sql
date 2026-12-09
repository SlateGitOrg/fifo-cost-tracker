-- FIFO as a range overlap: an issue consumes the layer quantity that its
-- cumulative range shares with the layer's cumulative range. layer_from and
-- layer_to are the consumed positions inside the layer, [layer_from, layer_to).
CREATE OR REPLACE TABLE fifo_match AS
SELECT i.issue_id, l.receipt_id, i.sku,
       CAST(least(i.cum_end, l.cum_end) - greatest(i.cum_start, l.cum_start) AS INTEGER) AS qty,
       greatest(i.cum_start, l.cum_start) - l.cum_start AS layer_from,
       least(i.cum_end, l.cum_end) - l.cum_start AS layer_to,
       i.issue_ts, i.issue_date, i.issue_month, i.kind, l.receipt_ts, l.receipt_month,
       l.price_micro, l.qty AS layer_qty
FROM issue_ranges i
JOIN layers l
  ON l.sku = i.sku AND i.cum_start < l.cum_end AND l.cum_start < i.cum_end;

CREATE OR REPLACE TABLE exceptions AS
SELECT kind, sku, ref_id, receipt_id, qty FROM stg_exceptions
UNION ALL
SELECT 'negative_stock', sku, issue_id, receipt_id, qty
FROM fifo_match
WHERE receipt_ts > issue_ts
UNION ALL
SELECT 'unmatched', i.sku, i.issue_id, CAST(NULL AS VARCHAR),
       CAST(i.qty - COALESCE(m.matched, 0) AS INTEGER)
FROM issue_ranges i
LEFT JOIN (SELECT issue_id, SUM(qty) AS matched FROM fifo_match GROUP BY issue_id) m
  ON m.issue_id = i.issue_id
WHERE i.qty > COALESCE(m.matched, 0);
