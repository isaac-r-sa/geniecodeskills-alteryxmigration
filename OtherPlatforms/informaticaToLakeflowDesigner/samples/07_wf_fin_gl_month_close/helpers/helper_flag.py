# Command task (touch an indicator file) and Email task (no SMTP in fevm: row in a notification table + job notification).
dbutils.widgets.text("path", "")
dbutils.widgets.text("message", "")
dbutils.widgets.text("notify", "")
p = dbutils.widgets.get("path")
msg = dbutils.widgets.get("message")
if p:
    dbutils.fs.put(p, msg or "done", overwrite=True)
    print("flag written:", p)
if dbutils.widgets.get("notify"):
    spark.sql("CREATE TABLE IF NOT EXISTS daphnedemos_catalog.mig_cx_infa_01.ctl_notification (sent_at TIMESTAMP, recipient STRING, body STRING)")
    spark.sql(f"INSERT INTO daphnedemos_catalog.mig_cx_infa_01.ctl_notification VALUES (current_timestamp(), 'gl-close-oncall@retail.example', '{msg}')")
    print("notification row written")
