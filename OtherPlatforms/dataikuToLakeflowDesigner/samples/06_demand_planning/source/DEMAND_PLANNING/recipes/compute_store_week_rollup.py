# DSS PySpark recipe. Store x week rollup.
import dataiku
import pyspark.sql.functions as F
from dataiku import spark as dkuspark
from pyspark import SparkContext
from pyspark.sql import SQLContext

sc = SparkContext.getOrCreate()
sqlc = SQLContext(sc)
df = dkuspark.get_dataframe(sqlc, dataiku.Dataset("weekly_store_sku"))
out = (df.groupBy("store_code", "week_start")
         .agg(F.sum("net_amount_sum").alias("net_total"),
              F.countDistinct("sku_num").alias("skus"),
              F.avg("net_amount_sum").alias("avg_net_per_sku"),
              F.max("has_promo").alias("any_promo")))
dkuspark.write_with_schema(dataiku.Dataset("store_week_rollup"), out)
