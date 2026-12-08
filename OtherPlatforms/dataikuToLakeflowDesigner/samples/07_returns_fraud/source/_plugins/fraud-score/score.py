# plugin recipe body (Python). Inputs: customer_return_profile row. Output: same row + fraud_score + risk_band.
def fraud_score(row, p):
    cnt = min(row["count"], p["capCount"]) * p["weightCount"]
    hv = row["high_value_returns"] * p["weightHighValue"]
    multi = p["multiStoreBonus"] if row["purchase_store_id_distinct"] >= p["multiStoreMin"] else 0
    far = p["farStorePenalty"] if (row["store_distance_km_avg"] or 0) > p["farStoreKm"] else 0
    return round(cnt + hv + multi + far, 2)

def risk_band(score, p):
    return "HIGH" if score >= p["bandHigh"] else "MEDIUM" if score >= p["bandMedium"] else "LOW"
