-- Over the whole horizon the two views charge the same COGS to every SKU.
SELECT a.sku, a.cogs AS as_booked_cogs, r.cogs AS restated_cogs
FROM (SELECT sku, SUM(cogs) AS cogs FROM rollforward_as_booked GROUP BY sku) a
JOIN (SELECT sku, SUM(cogs) AS cogs FROM rollforward_restated GROUP BY sku) r
  ON r.sku = a.sku
WHERE a.cogs <> r.cogs
