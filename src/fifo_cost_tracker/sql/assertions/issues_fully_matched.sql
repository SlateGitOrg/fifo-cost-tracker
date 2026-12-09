-- Every issue is fully matched, or its unmatched quantity is listed as an exception.
SELECT i.issue_id, i.sku, i.qty,
       COALESCE(m.matched, 0) AS matched,
       COALESCE(e.unmatched, 0) AS listed_unmatched
FROM issue_ranges i
LEFT JOIN (SELECT issue_id, SUM(qty) AS matched FROM fifo_match GROUP BY issue_id) m
  ON m.issue_id = i.issue_id
LEFT JOIN (SELECT ref_id, SUM(qty) AS unmatched FROM exceptions
           WHERE kind = 'unmatched' GROUP BY ref_id) e
  ON e.ref_id = i.issue_id
WHERE i.qty - COALESCE(m.matched, 0) <> COALESCE(e.unmatched, 0)
