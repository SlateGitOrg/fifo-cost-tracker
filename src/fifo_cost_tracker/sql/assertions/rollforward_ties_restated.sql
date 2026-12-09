-- Restated: opening + receipts + landed capitalised - COGS = closing for every SKU-month.
SELECT sku, month, opening, receipts, landed_capitalised, cogs, closing,
       opening + receipts + landed_capitalised - cogs AS computed_closing
FROM rollforward_restated
WHERE opening + receipts + landed_capitalised - cogs <> closing
