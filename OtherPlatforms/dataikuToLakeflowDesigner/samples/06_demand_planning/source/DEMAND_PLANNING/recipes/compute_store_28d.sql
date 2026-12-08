-- SQL recipe (Snowflake dialect). Partition dependency: Time range last 28 days, relative to target partition.
-- DSS expands ${...} from project variables before execution.
WITH cal AS (
  SELECT DATEADD(day, seq4(), DATE '${min_order_date}') AS day
  FROM TABLE(GENERATOR(ROWCOUNT => DATEDIFF(day, DATE '${min_order_date}', DATE '${analysis_end}') + 1))
),
stores AS (SELECT DISTINCT store_code FROM DEMAND.SALES_CLEAN)
SELECT s.store_code,
       c.day,
       COALESCE(SUM(x.net_amount), 0)              AS net_28d,
       COUNT(DISTINCT x.order_id)                  AS orders_28d,
       COUNT(DISTINCT x.sku_num)                   AS skus_28d
FROM stores s
CROSS JOIN cal c
LEFT JOIN DEMAND.SALES_CLEAN x
       ON x.store_code = s.store_code
      AND x.day BETWEEN DATEADD(day, -27, c.day) AND c.day
GROUP BY s.store_code, c.day
