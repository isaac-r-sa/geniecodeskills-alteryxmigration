# -*- coding: utf-8 -*-
# Two outputs: fraud alerts (big refunds, fuzzy watchlist hit OR outside the 5 km radius) and store risk summary.
import dataiku
import pandas as pd

ret = dataiku.Dataset("returns_scored").get_dataframe()
HI = int(dataiku.get_custom_variables()["hi_value"])

alerts = ret[(ret["refund_amount"] >= HI) & ((ret["fuzzy_hit"] == "Y") | (ret["within_5km"] == "N"))]
alerts = alerts[["return_id", "reason_item", "purchase_id", "customer_id", "refund_amount", "watch_id",
                 "store_distance_km", "within_5km", "fuzzy_hit"]]

summ = (ret.groupby("purchase_store_id")
           .agg(returns_n=("return_id", "nunique"))
           .reset_index()
           .rename(columns={"purchase_store_id": "store_id"}))
alert_n = (alerts.groupby("purchase_store_id")["return_id"].nunique() if "purchase_store_id" in alerts else
           pd.Series(dtype="int64"))
# alerts carry no store id: join it back from the scored rows (first occurrence per return)
store_of = ret.drop_duplicates("return_id").set_index("return_id")["purchase_store_id"]
alert_n = alerts.assign(store_id=alerts["return_id"].map(store_of)).groupby("store_id")["return_id"].nunique()
summ["alerts_n"] = summ["store_id"].map(alert_n).fillna(0).astype(int)

dataiku.Dataset("fraud_alerts").write_with_schema(alerts)
dataiku.Dataset("store_risk_summary").write_with_schema(summ)
