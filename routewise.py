import os
import subprocess
import zipfile
import requests
import sqlite3
import joblib
import argparse
import pandas as pd
import numpy as np
import re
from typing import Optional, Dict, Any, List, Tuple
from haversine import haversine, Unit
from dotenv import load_dotenv

load_dotenv()

# --- Constants ---
EVED_REPO_URL = "https://bitbucket.org/datarepo/eved_dataset.git"
VED_STATIC_URL = "https://github.com/gsoh/VED/raw/master/Data/VED_Static_Data_ICE&HEV.xlsx"
DATA_DIR = "data"
EVED_DIR = os.path.join(DATA_DIR, "eved_dataset")
EXTRACT_DIR = os.path.join(EVED_DIR, "extracted")
STATIC_DATA_PATH = os.path.join(DATA_DIR, "VED_Static_Data_ICE&HEV.xlsx")
CACHE_DB_PATH = os.path.join(DATA_DIR, "elevation_cache.db")
ELEVATION_API_URL = "https://api.open-elevation.com/api/v1/lookup"
ORS_API_KEY = os.getenv("ORS_API_KEY")

COL_LAT, COL_LON = "Matchted Latitude[deg]", "Matched Longitude[deg]"
COL_VEH_ID, COL_TRIP_ID, COL_TIMESTAMP = "VehId", "Trip", "Timestamp(ms)"
COL_FUEL_RATE, COL_MAF, COL_SPEED = "Fuel Rate[L/hr]", "MAF[g/sec]", "Vehicle Speed[km/h]"

TARGET_PROFILE = {"Vehicle Type": "ICE", "Displacement (L)": 2.0, "Transmission Type": "AUTOMATIC", "Drive Wheels": "FWD"}

def init_cache():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(CACHE_DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS elevation (lat REAL, lon REAL, elevation REAL, PRIMARY KEY (lat, lon))")
    conn.close()

def get_cached_elevations(coords, decimals=4):
    if not coords: return {}
    conn = sqlite3.connect(CACHE_DB_PATH)
    cursor = conn.cursor()
    unique_rounded = list(set((round(lat, decimals), round(lon, decimals)) for lat, lon in coords))
    results = {}
    for i in range(0, len(unique_rounded), 500):
        batch = unique_rounded[i:i + 500]
        placeholders = ",".join(["(?, ?)"] * len(batch))
        flattened = [item for sublist in batch for item in sublist]
        cursor.execute(f"SELECT lat, lon, elevation FROM elevation WHERE (lat, lon) IN ({placeholders})", flattened)
        for lat, lon, elev in cursor.fetchall(): results[(round(lat, decimals), round(lon, decimals))] = elev
    conn.close()
    return results

def save_to_cache(results, decimals=4):
    if not results: return
    conn = sqlite3.connect(CACHE_DB_PATH)
    data = [(round(lat, decimals), round(lon, decimals), elev) for (lat, lon), elev in results.items()]
    conn.executemany("INSERT OR IGNORE INTO elevation (lat, lon, elevation) VALUES (?, ?, ?)", data)
    conn.commit()
    conn.close()

def get_elevation_batch(coords):
    if not coords: return []
    decimals = 4
    rounded_input = [(round(lat, decimals), round(lon, decimals)) for lat, lon in coords]
    cached = get_cached_elevations(rounded_input, decimals=decimals)
    unique_missing = list(set(c for c in rounded_input if c not in cached))
    if unique_missing:
        print(f"Fetching {len(unique_missing)} unique elevations...")
        for i in range(0, len(unique_missing), 100):
            chunk = unique_missing[i:i + 100]
            try:
                resp = requests.post(ELEVATION_API_URL, json={"locations": [{"latitude": l, "longitude": r} for l, r in chunk]}, timeout=30)
                new_res = {(res["latitude"], res["longitude"]): res["elevation"] for res in resp.json()["results"]}
                save_to_cache(new_res, decimals=decimals)
                for k, v in new_res.items(): cached[(round(k[0], decimals), round(k[1], decimals))] = v
                import time; time.sleep(0.05)
            except: 
                for c in chunk: cached[c] = 0.0
    return [cached.get(c, 0.0) for c in rounded_input]

def compute_grade(df):
    if df.empty: return df
    df = df.copy()
    df["prev_lat"], df["prev_lon"], df["prev_elev"] = df[COL_LAT].shift(1), df[COL_LON].shift(1), df["elevation"].shift(1)
    def calc(row):
        if pd.isna(row["prev_lat"]): return 0.0, 0.0
        dist = haversine((row[COL_LAT], row[COL_LON]), (row["prev_lat"], row["prev_lon"]), unit=Unit.METERS)
        if dist < 1.0: return dist, 0.0
        return dist, max(min(((row["elevation"] - row["prev_elev"]) / dist) * 100, 30.0), -30.0)
    res = df.apply(calc, axis=1)
    df["dist_m"], df["grade_percent"] = zip(*res)
    return df.drop(columns=["prev_lat", "prev_lon", "prev_elev"])

def aggregate_trips(df, veh_metadata=None, anchor_date=None):
    if df.empty: return pd.DataFrame()
    df = df.sort_values([COL_TRIP_ID, COL_TIMESTAMP])
    trips = []
    for trip_id, group in df.groupby(COL_TRIP_ID):
        if len(group) < 20: continue
        total_dist_km = group["dist_m"].sum() / 1000.0
        duration_ms = group[COL_TIMESTAMP].max() - group[COL_TIMESTAMP].min()
        if total_dist_km < 0.3: continue
        
        start_ms = group[COL_TIMESTAMP].min()
        if anchor_date:
            trip_dt = anchor_date + pd.to_timedelta(start_ms, unit='ms')
            hour, day, month, is_weekend = trip_dt.hour, trip_dt.dayofweek, trip_dt.month, (1 if trip_dt.dayofweek >= 5 else 0)
        else: hour, day, month, is_weekend = 12, 0, 6, 0

        avg_speed = group[COL_SPEED].mean()
        std_speed = group[COL_SPEED].std()
        
        group = group.copy()
        group["dt_s"] = group[COL_TIMESTAMP].diff() / 1000.0
        group["v_mps"] = group[COL_SPEED] * (1000.0 / 3600.0)
        group["accel"] = group["v_mps"].diff() / group["dt_s"]
        group["vsp"] = group["v_mps"] * (1.1 * group["accel"].fillna(0) + 9.81 * (group["grade_percent"] / 100.0) + 0.132) + 0.000302 * (group["v_mps"]**3)
        
        trip_data = {
            "trip_id": trip_id, "hour": hour, "day_of_week": day, "month": month, "is_weekend": is_weekend,
            "avg_speed": avg_speed, "std_speed": std_speed if not pd.isna(std_speed) else 0.0, 
            "max_speed": group[COL_SPEED].max(), "max_accel": group["accel"].max() if not pd.isna(group["accel"].max()) else 0.0,
            "pct_urban": (group[COL_SPEED] < 35.0).mean(), "pct_highway": (group[COL_SPEED] > 75.0).mean(),
            "avg_pos_vsp": group[group["vsp"] > 0]["vsp"].mean() if not group[group["vsp"] > 0].empty else 0.0,
            "speed_grade": avg_speed * group["grade_percent"].max(), "idle_ratio": group[group[COL_SPEED] < 1.0]["dt_s"].sum() / (duration_ms / 1000.0),
            "stops_per_km": (group[group[COL_SPEED] < 1.0].shape[0] / total_dist_km) / 10.0,
            "max_grade": group["grade_percent"].max(), "total_gain_m": group["elevation"].diff().clip(lower=0).sum(),
            "total_distance_km": total_dist_km, "duration_minutes": duration_ms / (1000.0 * 60.0)
        }
        
        fuel_rate = group[COL_FUEL_RATE]
        if fuel_rate.isna().all() and COL_MAF in group.columns: fuel_rate = group[COL_MAF] * 0.331
        total_fuel = (fuel_rate * (group[COL_TIMESTAMP].diff() / (1000 * 3600))).sum()
        if pd.isna(total_fuel) or total_fuel <= 0.01: continue
        trip_data["total_fuel_l"] = total_fuel
        
        if veh_metadata: trip_data.update(veh_metadata)
        trips.append(trip_data)
    return pd.DataFrame(trips)

def download_eved_data():
    if not os.path.exists(EVED_DIR):
        print(f"Cloning dataset..."); subprocess.run(["git", "clone", EVED_REPO_URL, EVED_DIR], check=True)
    zip_path = os.path.join(EVED_DIR, "data", "eVED.zip")
    if os.path.exists(zip_path) and not os.path.exists(EXTRACT_DIR):
        with zipfile.ZipFile(zip_path, 'r') as z: z.extractall(EXTRACT_DIR)
    if not os.path.exists(STATIC_DATA_PATH):
        r = requests.get(VED_STATIC_URL); open(STATIC_DATA_PATH, 'wb').write(r.content)

def load_static_data(): return pd.read_excel(STATIC_DATA_PATH)

def select_target_vehicles(static_df, criteria, available_ids=None):
    if available_ids: static_df = static_df[static_df["VehId"].astype(str).isin(available_ids)].copy()
    matches = static_df[static_df["Vehicle Type"] == "ICE"]
    return matches["VehId"].astype(str).unique().tolist() if not matches.empty else [str(static_df.iloc[0]["VehId"])]

def prepare_dataset(selected_veh_ids, static_df, limit_files=None):
    dynamic_dir = os.path.join(EXTRACT_DIR, "eVED")
    files = sorted([f for f in os.listdir(dynamic_dir) if f.endswith(".csv")])[:limit_files]
    all_trips = []
    metadata = {}
    for vid in selected_veh_ids:
        rows = static_df[static_df["VehId"].astype(str) == vid]
        if not rows.empty:
            row = rows.iloc[0]
            m = re.search(r"(\d+\.\d+)L", str(row["Engine Configuration & Displacement"]))
            metadata[float(vid)] = {"weight": float(row["Generalized_Weight"]) if str(row["Generalized_Weight"]) != "NO DATA" else 3500.0, "displacement": float(m.group(1)) if m else 2.0}
    for i, file in enumerate(files):
        print(f"  [{i+1}/{len(files)}] {file}...")
        try: anchor = pd.to_datetime(file.split("_")[1], format="%y%m%d")
        except: anchor = None
        df = pd.read_csv(os.path.join(dynamic_dir, file), low_memory=False)
        for vid in metadata.keys():
            df_veh = df[df[COL_VEH_ID] == vid].copy()
            if df_veh.empty: continue
            df_veh["elevation"] = get_elevation_batch(list(df_veh[[COL_LAT, COL_LON]].itertuples(index=False, name=None)))
            df_veh = compute_grade(df_veh)
            trips = aggregate_trips(df_veh, veh_metadata=metadata[vid], anchor_date=anchor)
            if not trips.empty: all_trips.append(trips)
    return pd.concat(all_trips, ignore_index=True) if all_trips else pd.DataFrame()

def train_model(df, model_path="fuel_model.joblib", tune=False):
    import lightgbm as lgb
    from sklearn.ensemble import RandomForestRegressor
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import mean_absolute_error, r2_score
    
    # 1. Behavioral Labeling
    accel_p75 = df["max_accel"].quantile(0.75)
    std_p75 = df["std_speed"].quantile(0.75)
    accel_p25 = df["max_accel"].quantile(0.25)
    std_p25 = df["std_speed"].quantile(0.25)
    def label_style(row):
        if row["max_accel"] > accel_p75 or row["std_speed"] > std_p75: return 2
        if row["max_accel"] < accel_p25 and row["std_speed"] < std_p25: return 0
        return 1
    df["style_idx"] = df.apply(label_style, axis=1)

    # 2. Stage 1: Traffic Congestion Model
    df["free_flow_min"] = (df["total_distance_km"] / 85.0) * 60.0
    df["traffic_ratio"] = df["duration_minutes"] / df["free_flow_min"]
    df = df[(df["traffic_ratio"] >= 0.5) & (df["traffic_ratio"] <= 5.0)].copy()
    traffic_features = ["hour", "day_of_week", "month", "is_weekend"]
    traffic_model = RandomForestRegressor(n_estimators=100, max_depth=10, random_state=42).fit(df[traffic_features], df["traffic_ratio"])
    print(f"Traffic Model (Stage 1) - Trained.")

    # 3. Stage 2: Fuel Efficiency Model
    df["raw_econ"] = (df["total_fuel_l"] / df["total_distance_km"]) * 100
    df = df[(df["raw_econ"] < 50.0) & (df["raw_econ"] > 1.0)].copy()
    df["target"] = np.log1p(df["raw_econ"])
    fuel_features = ["hour", "day_of_week", "month", "is_weekend", "style_idx", "avg_speed", "std_speed", "max_speed", "max_accel", "pct_urban", "pct_highway", "avg_pos_vsp", "speed_grade", "idle_ratio", "stops_per_km", "max_grade", "total_gain_m", "total_distance_km", "weight", "displacement"]
    X, y = df[fuel_features], df["target"]
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.15, random_state=42)
    
    params = {"objective": "regression", "metric": "mae", "verbosity": -1, "boosting_type": "gbdt", "random_state": 42, "learning_rate": 0.05, "num_leaves": 41, "n_estimators": 1000}
    if tune:
        import optuna
        from sklearn.model_selection import KFold
        def obj(t):
            p = {**params, "learning_rate": t.suggest_float("lr", 0.01, 0.1, log=True), "num_leaves": t.suggest_int("leaves", 20, 150), "feature_pre_filter": False}
            kf = KFold(n_splits=3, shuffle=True, random_state=42)
            maes = []
            for tr, vl in kf.split(X_train):
                m = lgb.train(p, lgb.Dataset(X_train.iloc[tr], label=y_train.iloc[tr]), valid_sets=[lgb.Dataset(X_train.iloc[vl], label=y_train.iloc[vl])], callbacks=[lgb.early_stopping(50, verbose=False)])
                maes.append(mean_absolute_error(y_train.iloc[vl], m.predict(X_train.iloc[vl])))
            return np.mean(maes)
        study = optuna.create_study(direction="minimize"); study.optimize(obj, n_trials=30)
        params.update({"learning_rate": study.best_params["lr"], "num_leaves": study.best_params["leaves"]})

    lgbm = lgb.train(params, lgb.Dataset(X_train, label=y_train), valid_sets=[lgb.Dataset(X_test, label=y_test)], callbacks=[lgb.early_stopping(100)])
    rf = RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42).fit(X_train.fillna(0), y_train)
    joblib.dump({"traffic_model": traffic_model, "lgbm": lgbm, "rf": rf, "features": fuel_features, "traffic_features": traffic_features}, model_path)
    
    p_ens = (np.expm1(lgbm.predict(X_test)) * 0.7) + (np.expm1(rf.predict(X_test.fillna(0))) * 0.3)
    y_true = np.expm1(y_test)
    print(f"\nFinal Ensemble Evaluation:\n  MAE:  {mean_absolute_error(y_true, p_ens):.4f} L/100km\n  R2:   {r2_score(y_true, p_ens):.4f}")
    return lgbm, mean_absolute_error(y_true, p_ens), r2_score(y_true, p_ens)

class RoutePredictor:
    def __init__(self, model_path="fuel_model.joblib"):
        if os.path.exists(model_path):
            self.ens = joblib.load(model_path)
            if not isinstance(self.ens, dict): self.ens = None
        else: self.ens = None

    def predict_trip(self, origin, dest, weight=3500.0, displacement=2.0, style="Normal", avoid: Optional[List[str]] = None, departure_time: Optional[pd.Timestamp] = None):
        if not self.ens: raise ValueError("Model not found. Please train first.")
        o_coords, d_coords = geocode_address(origin), geocode_address(dest)
        route = get_route(o_coords, d_coords, avoid=avoid)
        df_r = compute_grade(pd.DataFrame(route["coords"], columns=[COL_LAT, COL_LON]).assign(elevation=route["elevations"]))
        
        # 1. Traffic Stage: Global Temporal Context
        dt = departure_time if departure_time else pd.Timestamp.now()
        traffic_feat = pd.DataFrame([{"hour": dt.hour, "day_of_week": dt.dayofweek, "month": dt.month, "is_weekend": 1 if dt.dayofweek >= 5 else 0}])
        traffic_ratio = self.ens["traffic_model"].predict(traffic_feat)[0] if "traffic_model" in self.ens else 1.0
        
        # 2. Physics Stage: Segment-Level Analysis (~1km chunks)
        # We group coordinates into small segments to capture local physics
        df_r["cum_dist"] = df_r["dist_m"].cumsum()
        df_r["segment_id"] = (df_r["cum_dist"] // 1000).astype(int) # 1km segments
        
        segments_data = []
        total_fuel_l = 0.0
        total_dist_km = 0.0
        
        # Model Helpers
        style_multi = {"Eco": 0.8, "Normal": 1.0, "Aggressive": 1.3}
        cong = max(0, traffic_ratio - 1.0)
        
        for seg_id, group in df_r.groupby("segment_id"):
            if len(group) < 2: continue
            
            seg_dist_km = group["dist_m"].sum() / 1000.0
            if seg_dist_km < 0.01: continue
            
            # Apportion duration from total base duration
            seg_ratio = seg_dist_km / (route["distance_m"] / 1000.0)
            seg_base_dur_min = (route["duration_s"] / 60.0) * seg_ratio
            seg_adj_dur_min = seg_base_dur_min * traffic_ratio
            seg_avg_v = (seg_dist_km / (seg_adj_dur_min / 60.0)) if seg_adj_dur_min > 0 else 0
            
            v_mps = seg_avg_v / 3.6
            max_accel = (1.1 + (cong * 1.8)) * style_multi[style]
            avg_accel_eff = 0.5 + (cong * 1.0)
            avg_pos_vsp = v_mps * (1.1 * avg_accel_eff + 0.132) + 0.000302 * (v_mps**3)
            avg_pos_vsp *= style_multi[style]
            
            feat = pd.DataFrame([{
                "hour": dt.hour, "day_of_week": dt.dayofweek, "month": dt.month, "is_weekend": 1 if dt.dayofweek >= 5 else 0,
                "style_idx": {"Eco": 0, "Normal": 1, "Aggressive": 2}[style],
                "avg_speed": seg_avg_v, "std_speed": (4.0 + (cong * 18.0)) * style_multi[style],
                "max_speed": seg_avg_v * 1.3, "max_accel": max_accel,
                "pct_urban": 0.8 if seg_avg_v < 35 else 0.2, "pct_highway": 0.8 if seg_avg_v > 75 else 0.1,
                "avg_pos_vsp": avg_pos_vsp, "speed_grade": seg_avg_v * group["grade_percent"].max(), 
                "idle_ratio": (0.05 + (cong * 0.45)) * style_multi[style], "stops_per_km": (0.1 + (cong * 3.0)) * style_multi[style],
                "max_grade": group["grade_percent"].max(), "total_gain_m": group["grade_percent"].diff().clip(lower=0).sum(), # heuristic gain
                "total_distance_km": seg_dist_km, "weight": weight, "displacement": displacement
            }])
            
            p_lgb = np.expm1(self.ens["lgbm"].predict(feat[self.ens["features"]])[0])
            p_rf = np.expm1(self.ens["rf"].predict(feat[self.ens["features"]].fillna(0))[0])
            seg_econ = (p_lgb * 0.7) + (p_rf * 0.3)
            seg_fuel = (seg_econ / 100.0) * seg_dist_km
            
            total_fuel_l += seg_fuel
            total_dist_km += seg_dist_km
            
            segments_data.append({
                "coords": list(group[[COL_LAT, COL_LON]].itertuples(index=False, name=None)),
                "efficiency": seg_econ
            })

        final_econ = (total_fuel_l / total_dist_km) * 100 if total_dist_km > 0 else 0
        return {
            "origin": origin, "destination": dest, 
            "distance_km": total_dist_km, "duration_min": (route["duration_s"]/60.0) * traffic_ratio, 
            "fuel_l": max(0.05, total_fuel_l), "fuel_economy_l_100km": final_econ, 
            "co2_kg": total_fuel_l * 2.31, "route_coords": route["coords"], 
            "elevations": route["elevations"], "segments": segments_data,
            "scheduled_dt": dt
        }

def geocode_address(addr):
    if "," in addr:
        try: return float(addr.split(",")[0]), float(addr.split(",")[1])
        except: pass
    if ORS_API_KEY:
        try:
            r = requests.get("https://api.openrouteservice.org/geocode/search", params={"api_key": ORS_API_KEY, "text": addr, "size": 1})
            if r.json().get("features"): return r.json()["features"][0]["geometry"]["coordinates"][1], r.json()["features"][0]["geometry"]["coordinates"][0]
        except: pass
    r = requests.get("https://nominatim.openstreetmap.org/search", params={"q": addr, "format": "json", "limit": 1}, headers={"User-Agent": "RW/1.0"})
    if r.json(): return float(r.json()[0]["lat"]), float(r.json()[0]["lon"])
    raise ValueError(f"Geocode failed: {addr}")

def get_route(o, d, avoid: Optional[List[str]] = None):
    if not ORS_API_KEY: raise ValueError("ORS_API_KEY is missing in your .env file.")
    url = "https://api.openrouteservice.org/v2/directions/driving-car/geojson"
    headers = {"Authorization": ORS_API_KEY, "Content-Type": "application/json"}
    body = {"coordinates": [[o[1], o[0]], [d[1], d[0]]], "elevation": True}
    if avoid: body["options"] = {"avoid_features": avoid}
    resp = requests.post(url, headers=headers, json=body)
    if resp.status_code != 200:
        error_msg = resp.json().get("error", {}).get("message", "Unknown API error")
        raise ValueError(f"Route Service Error: {error_msg}")
    data = resp.json()
    if "features" not in data or not data["features"]: raise ValueError("No route found.")
    feature = data["features"][0]
    return {"coords": [(p[1], p[0]) for p in feature["geometry"]["coordinates"]], "elevations": [p[2] for p in feature["geometry"]["coordinates"]], "distance_m": feature["properties"]["summary"]["distance"], "duration_s": feature["properties"]["summary"]["duration"]}

def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    t = sub.add_parser("train")
    t.add_argument("--files", type=int, default=20); t.add_argument("--tune", action="store_true")
    pr = sub.add_parser("predict")
    pr.add_argument("--origin", required=True); pr.add_argument("--destination", required=True)
    a = p.parse_args()
    if a.cmd == "train":
        init_cache(); download_eved_data(); static = load_static_data()
        dynamic_dir = os.path.join(EXTRACT_DIR, "eVED")
        ids = pd.read_csv(os.path.join(dynamic_dir, sorted(os.listdir(dynamic_dir))[0]))[COL_VEH_ID].dropna().astype(int).astype(str).unique().tolist()
        targets = select_target_vehicles(static, TARGET_PROFILE, available_ids=ids)
        df = prepare_dataset(targets, static, limit_files=a.files)
        if not df.empty: train_model(df, tune=a.tune)
    elif a.cmd == "predict":
        try:
            res = RoutePredictor().predict_trip(a.origin, a.destination)
            print(f"\nFuel: {res['fuel_l']:.2f} L ({res['fuel_economy_l_100km']:.2f} L/100km)")
        except Exception as e: print(f"Failed: {e}")
    else: p.print_help()

if __name__ == "__main__": main()
