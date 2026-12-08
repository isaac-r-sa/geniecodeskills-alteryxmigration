# PySpark recipe: per purchase store KPIs
import dataiku
from dataiku import spark as dkuspark
from pyspark.sql import functions as F
from pyspark import SparkContext
from pyspark.sql import SQLContext

sc = SparkContext.getOrCreate()
spark = SQLContext(sc).sparkSession
ret = dkuspark.get_dataframe(spark, dataiku.Dataset("returns_scored"))

kpis = (ret.groupBy("purchase_store_id")
           .agg(F.countDistinct("return_id").alias("returns_n"),
                F.sum("refund_amount").cast("decimal(14,2)").alias("refund_total"),
                F.countDistinct(F.when(F.col("within_5km") == "Y", F.col("return_id"))).alias("within_5km_n"))
           .withColumnRenamed("purchase_store_id", "store_id"))

dkuspark.write_with_schema(dataiku.Dataset("store_return_kpis"), kpis)
