# DSS Python recipe (pandas). Exponential smoothing baseline per store and SKU.
import dataiku
import pandas as pd

alpha = float(dataiku.get_custom_variables()["ewm_alpha"])
df = dataiku.Dataset("weekly_store_sku").get_dataframe()
df = df.sort_values(["store_code", "sku_num", "week_start"])
g = df.groupby(["store_code", "sku_num"])["net_amount_sum"]
df["net_lag1"] = g.shift(1)
df["roll4_prev"] = g.transform(lambda s: s.rolling(4, min_periods=1).mean().shift(1))
df["forecast_ewm"] = g.transform(lambda s: s.ewm(alpha=alpha, adjust=False).mean().shift(1))
df["abs_err"] = (df["net_amount_sum"] - df["forecast_ewm"]).abs()
out = df[["sku_num", "store_code", "week_start", "net_amount_sum", "net_lag1", "roll4_prev", "forecast_ewm", "abs_err"]]
dataiku.Dataset("baseline_forecast").write_with_schema(out)
