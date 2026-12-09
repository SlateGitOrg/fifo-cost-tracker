-- No layer is consumed beyond its quantity.
SELECT l.receipt_id, l.sku, l.qty, SUM(m.qty) AS consumed
FROM layers l
JOIN fifo_match m ON m.receipt_id = l.receipt_id
GROUP BY l.receipt_id, l.sku, l.qty
HAVING SUM(m.qty) > l.qty
