-- The bridge of every bill nets to zero across months.
SELECT bill_id, SUM(bridge) AS net_bridge
FROM bridge
GROUP BY bill_id
HAVING SUM(bridge) <> 0
