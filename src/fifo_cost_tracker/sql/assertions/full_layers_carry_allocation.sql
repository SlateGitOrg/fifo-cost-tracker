-- A fully consumed layer carries exactly its receipt value and every allocation.
WITH used AS (
    SELECT receipt_id, SUM(qty) AS qty FROM fifo_match GROUP BY receipt_id
),
full_layers AS (
    SELECT l.receipt_id, l.value_cents FROM layers l
    JOIN used u ON u.receipt_id = l.receipt_id AND u.qty = l.qty
),
base AS (
    SELECT receipt_id, SUM(base_cents) AS cents FROM match_cost GROUP BY receipt_id
),
landed AS (
    SELECT receipt_id, bill_id, SUM(landed_cents) AS cents FROM match_landed GROUP BY ALL
)
SELECT f.receipt_id, 'base' AS component, '' AS bill_id, f.value_cents AS expected_cents,
       b.cents AS charged_cents
FROM full_layers f JOIN base b ON b.receipt_id = f.receipt_id
WHERE b.cents <> f.value_cents
UNION ALL
SELECT a.receipt_id, 'landed', a.bill_id, a.alloc_cents, COALESCE(n.cents, 0)
FROM landed_alloc a
JOIN full_layers f ON f.receipt_id = a.receipt_id
LEFT JOIN landed n ON n.receipt_id = a.receipt_id AND n.bill_id = a.bill_id
WHERE COALESCE(n.cents, 0) <> a.alloc_cents
