# RouteWise: High-Fidelity Fuel Efficiency Simulator

RouteWise is a professional-grade trip analysis engine that uses physics-informed machine learning to predict fuel consumption and carbon impact. It moves beyond simple averages by utilizing a cascaded two-stage AI pipeline and spatial discretization to capture the micro-physics of driving.

---

## 🏗️ Technical Architecture

### 1. Data Foundation & Preprocessing
The model is trained on the **Extended Vehicle Energy Dataset (eVED)**, which captures one year of high-resolution GPS and CAN-bus data from 264 ICE vehicles in Ann Arbor, MI.
*   **Static Metadata**: Integrated vehicle mass (Generalized Weight) and Engine Displacement (L) to model power-to-weight energy requirements.
*   **Terrain Enrichment**: Integrated 3D coordinate strings with the Open-Elevation API, utilizing a persistent SQLite cache with coordinate rounding (4 decimal places) to optimize API hit-rates and ensure accurate grade calculation.

### 2. Cascaded Two-Stage AI Pipeline
To eliminate hardcoded assumptions, RouteWise uses a sequential inference architecture:

#### **Stage 1: Temporal Traffic Model (Random Forest)**
*   **Objective**: Predict a `traffic_ratio` ($\frac{\text{Actual Duration}}{\text{Free-Flow Duration}}$).
*   **Mechanism**: Learns latent temporal patterns (Rush hour peaks, weekend leisure flow, night-time free flow) using cyclical features (`hour`, `day_of_week`, `is_weekend`).
*   **Target**: A data-driven ratio where $1.0$ represents a constant 85 km/h cruise.

#### **Stage 2: Physics-Informed Ensemble (LightGBM + Random Forest)**
*   **Objective**: Predict `log1p(Fuel Economy)` ($L/100km$).
*   **Mechanism**: A 70/30 weighted blend of Gradient Boosting and Bagging.
*   **Target Transformation**: Uses a **Logarithmic Scale** to handle the positive skew and exponential nature of aerodynamic drag data, ensuring the model respects multiplicative physics.

---

## 🧬 Feature Engineering & Mechanics

### **Spatial Discretization (The Segment Engine)**
Instead of evaluating a route as a single average, the engine performs **1km discretization**. 
*   The route is sliced into small segments.
*   The AI calculates local terrain physics (hills, valleys) and local traffic impact for each slice.
*   This enables the **Fuel Heatmap** visualization (Green/Yellow/Red) by predicting efficiency for every specific road segment.

### **Vehicle Specific Power (VSP)**
We utilize a simplified VSP formula as a primary physical feature:
$$VSP \approx V \cdot (1.1a + 9.81\sin(\theta) + 0.132) + 0.000302V^3$$
This feature allows the model to account for:
1.  **Inertia**: Energy required for acceleration.
2.  **Grade**: Potential energy changes on inclines.
3.  **Drag**: Aerodynamic resistance scaling with the cube of velocity ($v^3$).

### **Behavioral Latent Space**
"Driving Styles" are learned through statistical labeling. Every trip in the training set is categorized based on the **Interquartile Range (IQR)** of its speed variance (`std_speed`) and peak acceleration (`max_accel`), allowing the model to distinguish between Eco and Aggressive behavioral profiles.

---

## 🛠️ Machine Learning Operations (MLOps)

*   **Optimization**: Integrated **Optuna** for Bayesian hyperparameter search.
*   **Validation**: Uses **3-Fold Cross-Validation** during the tuning phase to ensure the model generalizes across the disparate vehicle classes in the fleet.
*   **Interpretability**: Includes a **SHAP (SHapley Additive exPlanations)** module to visualize global feature importance, ensuring "Black Box" transparency.

---

## 🚀 Usage

### Training the Fleet
To train the data-driven pipeline on 30 weeks of driving data with automated tuning:
```powershell
python routewise.py train --files 30 --tune
```

### Running the Simulator
Launch the high-resolution dashboard to plan routes and compare vehicle profiles:
```powershell
streamlit run app.py
```

### Features at a Glance:
*   **Virtual Garage**: Dynamic sliders for 1.0L - 6.0L engines and vehicle mass presets.
*   **Smart Scheduling**: "Leave now", "Depart at", or "Arrive by" (time-travel traffic analysis).
*   **Route Avoidances**: Toggle highways, tolls, and ferries.
*   **Terrain Profile**: Full-width area chart showing altitude changes aligned with fuel usage.
*   **Economic Analysis**: Reactive cost calculator supporting $/Liter and $/Gallon.

---
**Core Performance**: Initial $R^2$ baseline: **0.42** | Final State-of-the-Art $R^2$: **0.84**
