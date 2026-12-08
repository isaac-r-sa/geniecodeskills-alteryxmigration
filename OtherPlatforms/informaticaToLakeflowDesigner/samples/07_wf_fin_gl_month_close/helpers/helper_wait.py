# Event Wait / Timer replacement (Lakeflow has no in-job Event Wait): polls a Volume indicator file or sleeps.
import time
dbutils.widgets.text("path", "")
dbutils.widgets.text("timeout", "60")
dbutils.widgets.text("mode", "event")
mode = dbutils.widgets.get("mode")
t = int(dbutils.widgets.get("timeout"))
if mode == "timer":
    time.sleep(t)
    print("timer done", t, "s")
else:
    p = dbutils.widgets.get("path")
    for _ in range(t):
        try:
            dbutils.fs.ls(p)
            print("indicator found:", p)
            break
        except Exception:
            time.sleep(1)
    else:
        raise Exception(f"indicator not found after {t}s: {p}")
