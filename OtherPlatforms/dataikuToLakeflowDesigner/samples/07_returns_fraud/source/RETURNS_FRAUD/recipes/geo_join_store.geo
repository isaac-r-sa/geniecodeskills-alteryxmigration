{
  "joinType": "LEFT",
  "keys": [
    {
      "left": "purchase_id",
      "right": "purchase_id"
    }
  ],
  "geo": {
    "leftLat": "return_lat",
    "leftLon": "return_lon",
    "rightLat": "store_lat",
    "rightLon": "store_lon",
    "distanceColumn": "store_distance_km",
    "unit": "KM"
  },
  "selectedColumns": [
    {
      "name": "purchase_store_id",
      "table": 1
    },
    {
      "name": "customer_id",
      "table": 1
    }
  ]
}