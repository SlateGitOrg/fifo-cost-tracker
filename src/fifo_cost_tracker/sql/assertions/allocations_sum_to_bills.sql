-- Allocations sum to each bill to the cent; a bill with no allocation fails too.
SELECT b.bill_id, b.amount_cents, COALESCE(SUM(a.alloc_cents), 0) AS allocated_cents
FROM stg_bills b
LEFT JOIN landed_alloc a ON a.bill_id = b.bill_id
GROUP BY b.bill_id, b.amount_cents
HAVING COALESCE(SUM(a.alloc_cents), 0) <> b.amount_cents
