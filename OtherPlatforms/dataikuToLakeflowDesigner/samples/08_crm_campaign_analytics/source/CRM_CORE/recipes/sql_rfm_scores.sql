-- Redshift dialect (connection redshift_crm)
SELECT customer_id, country_iso, txn_date_max, n_txn, amount_sum, avg_amount, spend_running_max,
       store_id_distinct, refund_count, avg_gap_days, r_score, f_score, m_score,
       r_score::VARCHAR || f_score::VARCHAR || m_score::VARCHAR AS rfm_code,
       PERCENT_RANK() OVER (ORDER BY amount_sum) AS m_pct,
       DENSE_RANK() OVER (ORDER BY amount_sum DESC) AS value_dense_rank
FROM (
  SELECT customer_id, country_iso, txn_date_max, count AS n_txn,
         ROUND(CAST(amount_eur_sum AS NUMERIC(18,2)), 2) AS amount_sum, amount_eur_avg AS avg_amount,
         amount_eur_running_max AS spend_running_max, store_id_distinct,
         is_refund_sum AS refund_count, txn_date_lagdiff1_avg AS avg_gap_days,
         NTILE(5) OVER (ORDER BY txn_date_max, customer_id) AS r_score,
         NTILE(5) OVER (ORDER BY count, customer_id) AS f_score,
         NTILE(5) OVER (ORDER BY ROUND(CAST(amount_eur_sum AS NUMERIC(18,2)), 2), customer_id) AS m_score
  FROM group_rfm_out
) g;
