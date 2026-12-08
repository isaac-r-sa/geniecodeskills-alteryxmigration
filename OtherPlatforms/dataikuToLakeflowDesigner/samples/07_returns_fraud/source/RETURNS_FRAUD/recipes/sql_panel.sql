-- SQL script recipe (PostgreSQL). DSS expands ${...} project variables before execution.
DROP TABLE IF EXISTS tmp_returns_distinct;
CREATE TEMP TABLE tmp_returns_distinct AS
SELECT DISTINCT ON (return_id) return_id, purchase_store_id, return_day::date AS return_date, reason_text
FROM returns_scored
WHERE return_day::date BETWEEN DATE '${analysis_start}' AND DATE '${analysis_end}'
ORDER BY return_id, reason_item;

INSERT INTO fraud_daily_panel (store_id, panel_date, returns_n, damaged_n)
SELECT s.store_id,
       d::date,
       COUNT(r.return_id)                                                AS returns_n,
       COUNT(r.return_id) FILTER (WHERE r.reason_text ILIKE '%damag%')   AS damaged_n
FROM stores_prep s
CROSS JOIN generate_series(DATE '${analysis_start}', DATE '${analysis_end}', INTERVAL '1 day') AS d
LEFT JOIN tmp_returns_distinct r
       ON r.purchase_store_id = s.store_id AND r.return_date = d::date
GROUP BY s.store_id, d::date;
