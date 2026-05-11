# RouteWise: Fuel Efficiency Predictor – Project Plan

## Dataset & Target Vehicle

- **Dataset**: Vehicle Energy Dataset (VED), extended version (eVED).
- **Source**:
  - Original reference: `https://github.com/gsoh/VED`
  - Extended (to be used): `https://bitbucket.org/datarepo/eved_dataset.git` (includes corrected GPS)
- **Target Vehicle Profile**: A 2017 Hyundai Elantra (or its technical equivalent). Filter the VED/eVED static data for a vehicle meeting:
  - Engine Type: Gasoline (ICE)
  - Vehicle Class: Compact Sedan or Midsize Sedan
  - Engine Displacement: ~2.0L
  - Transmission: Automatic
  - Drive Wheels: Front-Wheel Drive (FWD)
- **Vehicle Selection**: Programmatically read the static data, find the `VehId` that best matches this profile, and use only that vehicle's trips.

## Success Criteria

- **Automated Data Acquisition**: The script downloads the eVED dataset and extracts dynamic/static files without manual steps.
- **Vehicle-Specific Filtering**: Automatically identifies and isolates trips for a vehicle matching the 2017 Hyundai Elantra profile.
- **API Integration**: Fetches external road grade (%) for each GPS point using a free elevation API.
- **Trip-Level Feature Engineering**: Aggregates point-level data into features: avg_speed, stops_per_km, max_grade, cumulative_grade_change, avg_engine_load.
- **Gradient Boosting Model**: Trains a LightGBM regressor to predict total trip fuel consumption.
- **Model Evaluation**: Achieves MAPE < 12% and reports R².
- **Model Interpretation**: Generates SHAP summary plots.
- **User-Facing Prediction Interface**: An interactive web app (Streamlit) where the user enters two locations and sees the route on a map, along with predicted fuel consumption, fuel economy, and CO₂ emissions.

## Deliverable Interface (End-User Experience)

The final product includes both a training pipeline and a **web application** that mimics the feel of Google Maps' trip planner.

### Web App (Streamlit)

- **Launch**: `streamlit run app.py`
- **Inputs**: Two text fields – “Origin” and “Destination” (addresses or lat,lon).
- **Map**: An interactive Folium map displays the driving route (polyline), start/end markers, and the route’s elevation profile.
- **Results Panel**: Below the map, a card shows:
  - Distance (km)
  - Duration (minutes)
  - Predicted Fuel Consumption (L)
  - Fuel Economy (L/100km)
  - Estimated CO₂ Emissions (kg)
- **Technology**: Streamlit + Folium + existing `routewise.py` functions.

### Command-Line Fallback

The original `predict` subcommand remains available for scripting:
python routewise.py predict --origin "37.4221,-122.0841" --destination "37.3318,-122.0312"

## Project Chunks

### Chunk 0: Environment Setup & Verification

- **Step 0.1**: Generate a `requirements.txt` file with all necessary libraries: `pandas, numpy, scikit-learn, lightgbm, shap, requests, haversine, matplotlib, streamlit, streamlit-folium, folium`. Ensure Python 3.9+ compatibility.
- **Step 0.2**: Create the `README.md` scaffold for the project.

### Chunk 1: Data Acquisition & Vehicle Selection

- **Step 1.1**: **Automated Download**: Write a script to download the eVED dataset. Use `git clone` to download the repository, handle potential cloning errors, and extract the necessary CSV and Excel files.
- **Step 1.2**: **Load Static Data**: Write a function `load_static_data(static_filepath)` that loads `VED_Static_Data_ICE&HEV.xlsx` and returns a DataFrame.
- **Step 1.3**: **Select Target Vehicle**: Write a function `select_target_vehicle(static_df, profile_criteria)` that filters the static data for a vehicle matching the 2017 Hyundai Elantra profile. Print the selected `VehId` and its attributes.
- **Step 1.4**: **Load & Filter Dynamic Data**: Write a function `load_dynamic_data(raw_data_dir, selected_veh_id)` that reads all VED dynamic CSV files, filters for the selected `VehId`, and returns a single combined DataFrame. Validate required columns and no nulls.

### Chunk 2: Road Grade Enrichment via API

- **Step 2.1**: Choose a free elevation API (Open-Elevation). Write `get_elevation(lat_batch, lon_batch)` with batching (max 100 coords per call).
- **Step 2.2**: For each trip, compute grade between consecutive points: `grade(%) = (elevation_diff / haversine_distance) * 100`. Add column `grade_percent`. Handle division by zero.
- **Step 2.3**: Implement a persistent cache (SQLite or dictionary) for API calls.

### Chunk 3: Feature Engineering per Trip

- **Step 3.1**: For each `trip_id`, aggregate: avg_speed, max_speed, stops_per_km (speed < 1 km/h for ≥2 consecutive seconds), avg_engine_load, max_grade, min_grade, cumulative_grade_change (`sum(|grade_diff|)`), total_distance_km (sum of haversine distances), duration_minutes.
- **Step 3.2**: Compute target: `total_fuel_l` = integral of `Fuel Rate[L/hr]` over the trip.
- **Step 3.3**: Create final training DataFrame with one row per trip and columns: `[trip_id, avg_speed, max_speed, stops_per_km, avg_engine_load, max_grade, min_grade, cumulative_grade_change, total_distance_km, duration_minutes, total_fuel_l]`.

### Chunk 4: Model Training with LightGBM

- **Step 4.1**: Train/test split (80/20), no trip leakage.
- **Step 4.2**: Train LightGBM regressor: `num_leaves=31, learning_rate=0.05, n_estimators=100, early_stopping_rounds=10`.
- **Step 4.3**: Evaluate with MAPE (target <12%) and R².
- **Step 4.4**: Plot feature importance (gain). Save model as `routewise_model.pkl`.

### Chunk 5: Model Interpretation with SHAP

- **Step 5.1**: Create SHAP TreeExplainer, compute SHAP values for test set.
- **Step 5.2**: Generate summary bar and beeswarm plots, save as PNG.
- **Step 5.3**: Write brief analysis of feature drivers.

### Chunk 6: Prediction Backend (Shared Logic for CLI & Web)

_(This was previously the “User-Facing Prediction Interface”; now repurposed as the backend that both CLI and Streamlit call.)_

- **Step 6.1**: **Geocoding**: Write `geocode_address(address: str) -> tuple[float, float]`. Use OpenRouteService Geocoding API (primary) with Nominatim fallback. Handle errors.
- **Step 6.2**: **Route Retrieval**: Write `get_route(origin_coords, dest_coords, api_key) -> dict`. Call ORS Directions API with `elevation=true`. Return distance, duration, waypoint coords, elevations.
- **Step 6.3**: **Route Feature Extraction**: Write `extract_route_features(route_data: dict) -> pd.DataFrame`. Transform waypoints into a single-row DataFrame with the same features used in training.
- **Step 6.4**: **Prediction Function**: Write `predict_trip(origin, destination, model_path='routewise_model.pkl') -> dict`. Orchestrate geocoding, routing, feature extraction, and model prediction. Return results dictionary.
- **Step 6.5**: **Output Formatting**: Write `format_prediction(results: dict) -> str` for CLI output (kept for backward compatibility).

### Chunk 7: Google Maps‑Style Web Interface (Streamlit App)

- **Step 7.1**: **App Scaffold**: Create `app.py`. Set page title, layout. Add a header and sidebar if desired.
- **Step 7.2**: **Input Widgets**: Add two `st.text_input` fields with default placeholder addresses (e.g., San Francisco, CA → Oakland, CA). Add a “Predict Trip” button.
- **Step 7.3**: **Call Backend**: On button click, validate inputs, call the `predict_trip()` function (from Chunk 6). Manage loading states with `st.spinner`.
- **Step 7.4**: **Map Display**:
  - Use `folium` to create a map centred on the route.
  - Add start marker (green), end marker (red).
  - Add the route as a `folium.PolyLine` with a tooltip.
  - Display the map via `streamlit-folium.st_folium()`.
  - If elevation data exists, consider a small elevation profile using `st.line_chart`.
- **Step 7.5**: **Results Panel**: Show the prediction metrics in a clean card layout using `st.metric` or custom HTML. Display distance, duration, fuel consumption, economy, and CO₂.
- **Step 7.6**: **Error Handling**: Friendly error messages for invalid addresses, network issues, missing API key, model not trained.

## Deliverables

- `routewise.py`: Core pipeline with `train` and `predict` subcommands.
- `app.py`: Streamlit web application.
- `routewise_model.pkl`: Trained LightGBM model (generated by `train`).
- `requirements.txt`: All dependencies.
- `README.md`: Project documentation, setup instructions, configuration of API key, and how to run both the CLI and the web app.
- SHAP plots (`.png`) as images.
