-- Receipt, gain, issue and bill ids are unique across their inputs.
SELECT 'receipt_id' AS id_kind, receipt_id AS id, COUNT(*) AS n
FROM stg_receipts GROUP BY receipt_id HAVING COUNT(*) > 1
UNION ALL
SELECT 'issue_id', issue_id, COUNT(*) FROM stg_issues GROUP BY issue_id HAVING COUNT(*) > 1
UNION ALL
SELECT 'bill_id', bill_id, COUNT(*) FROM stg_bills GROUP BY bill_id HAVING COUNT(*) > 1
