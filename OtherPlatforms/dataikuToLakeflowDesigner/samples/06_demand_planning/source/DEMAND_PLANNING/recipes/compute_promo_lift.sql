-- SQL recipe (Snowflake dialect): best store per SKU and week, with the promo flag.
-- ${snapshot_label} is a standard project variable.
WITH wk AS (
  SELECT sku_num,
         store_code,
         week_start,
         SUM(net_amount)::number(12,2)  AS net_week,
         MAX(promo_flag)                AS promo_any
  FROM DEMAND.SALES_ENRICHED
  GROUP BY sku_num, store_code, week_start
)
SELECT sku_num,
       week_start,
       store_code,
       net_week,
       IFF(promo_any = 1, 'PROMO', 'REGULAR')          AS price_mode,
       DATEADD(day, 6, week_start)                     AS week_end,
       '${snapshot_label}'                             AS snapshot_label
FROM wk
QUALIFY ROW_NUMBER() OVER (PARTITION BY sku_num, week_start ORDER BY net_week DESC, store_code) = 1
