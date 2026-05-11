# RouteWise: Fuel Efficiency Predictor

RouteWise is a machine learning-powered tool designed to predict vehicle fuel consumption based on driving routes, road grade, and vehicle-specific data. It uses the Vehicle Energy Dataset (VED) and the eVED extension to train a high-accuracy LightGBM model.

## Features

- **Automated Data Acquisition**: Downloads and processes the eVED dataset.
- **Vehicle-Specific Modeling**: Focused on a 2017 Hyundai Elantra profile.
- **Road Grade Enrichment**: Integrates elevation data via Open-Elevation API.
- **Interactive Web Interface**: A Streamlit app for route-based fuel prediction.
- **SHAP Interpretation**: Provides insights into what drives fuel consumption.

## Setup

1. **Clone the repository**:
   ```bash
   git clone <repo-url>
   cd route-wise
   ```

3. **Set up API Keys**:
   - **OpenRouteService (ORS)**: Required for routing and geocoding. Get a free key at [openrouteservice.org](https://openrouteservice.org/).
   - Set the environment variable:
     ```bash
     export ORS_API_KEY="your-api-key-here"  # Linux/macOS
     set ORS_API_KEY="your-api-key-here"     # Windows (CMD)
     $env:ORS_API_KEY="your-api-key-here"    # Windows (PowerShell)
     ```

## Usage


### Training the Model
```bash
python routewise.py train
```

### Predicting via CLI
```bash
python routewise.py predict --origin "37.4221,-122.0841" --destination "37.3318,-122.0312"
```

### Running the Web App
```bash
streamlit run app.py
```

## License
MIT
