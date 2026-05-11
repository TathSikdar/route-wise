import streamlit as st
import folium
from streamlit_folium import st_folium
import pandas as pd
import os
import numpy as np
import datetime
from routewise import RoutePredictor, init_cache

# Page configuration
st.set_page_config(
    page_title="RouteWise | Fuel Efficiency Simulator",
    page_icon="🚗",
    layout="wide"
)

# Custom CSS for a polished dashboard feel
st.markdown("""
    <style>
    .main { background-color: #f8f9fa; }
    .stMetric { 
        background-color: #ffffff; 
        padding: 15px; 
        border-radius: 12px; 
        box-shadow: 0 4px 6px rgba(0,0,0,0.05); 
        border: 1px solid #eee;
    }
    iframe {
        border-radius: 12px !important;
    }
    .section-header { 
        font-size: 1.5rem; 
        font-weight: 600; 
        margin: 1.5rem 0 1rem 0; 
        color: #1f2937; 
    }
    
    /* Target ONLY the top-level sidebar container to prevent recursive 85vh gaps */
    [data-testid="stSidebarContent"] > [data-testid="stVerticalBlock"] {
        display: flex !important;
        flex-direction: column !important;
        height: 85vh !important;
        justify-content: space-between !important;
    }
    
    [data-testid="stSidebarContent"] [data-testid="stVerticalBlock"] [data-testid="stVerticalBlock"] {
        height: auto !important;
        min-height: 0px !important;
        justify-content: flex-start !important;
    }

    [data-testid="stSidebar"] h2 {
        margin-top: 0px !important;
        padding-top: 0px !important;
        margin-bottom: 0.2rem !important;
        font-size: 1.25rem !important;
    }
    .stTextInput > div > div > input { padding: 5px !important; }
    </style>
    """, unsafe_allow_html=True)

def get_segment_color(efficiency):
    """Maps L/100km efficiency to a color for the heatmap."""
    if efficiency < 7.0: return "#2ecc71" # Green (Efficient)
    if efficiency < 11.0: return "#f1c40f" # Yellow/Orange (Moderate)
    return "#e74c3c" # Red (High Consumption)

def main():
    st.title("🚗 RouteWise: Fuel Efficiency Simulator")
    st.markdown("Optimize your trip using physics-based AI and custom vehicle profiles.")

    init_cache()
    predictor = RoutePredictor(model_path="fuel_model.joblib")

    if "results" not in st.session_state:
        st.session_state.results = None
    
    if "default_date" not in st.session_state:
        st.session_state.default_date = datetime.date.today()
    if "default_time" not in st.session_state:
        st.session_state.default_time = datetime.datetime.now().time()

    # Sidebar
    with st.sidebar:
        with st.container():
            st.header("📍 Trip Planning")
            origin = st.text_input("Origin", placeholder="e.g., Ann Arbor, MI")
            destination = st.text_input("Destination", placeholder="e.g., Detroit, MI")
        
        with st.container():
            st.header("⏰ Scheduling")
            schedule_type = st.selectbox("Departure Type", ["Leave now", "Depart at", "Arrive by"])
            if schedule_type == "Leave now":
                departure_dt = pd.Timestamp.now()
            else:
                c1, c2 = st.columns(2)
                with c1: d = st.date_input("Date", st.session_state.default_date)
                with c2: t = st.time_input("Time", st.session_state.default_time)
                departure_dt = pd.Timestamp(datetime.datetime.combine(d, t))
            
        with st.container():
            st.header("🗺️ Route Preferences")
            avoid_highway = st.checkbox("Avoid Highways")
            avoid_toll = st.checkbox("Avoid Toll Roads")
            avoid_ferry = st.checkbox("Avoid Ferries")
            avoids = []
            if avoid_highway: avoids.append("highways")
            if avoid_toll: avoids.append("tollways")
            if avoid_ferry: avoids.append("ferries")
        
        with st.container():
            st.header("🚘 Virtual Garage")
            v_class = st.selectbox("Vehicle Class", ["Compact (3000 lbs)", "Midsize/SUV (3800 lbs)", "Full-size Truck (5000 lbs)"])
            weight_map = {"Compact (3000 lbs)": 3000.0, "Midsize/SUV (3800 lbs)": 3800.0, "Full-size Truck (5000 lbs)": 5000.0}
            engine_size = st.slider("Engine Displacement (L)", 1.0, 6.0, 2.0, step=0.1)
            style = st.select_slider("Driving Style", options=["Eco", "Normal", "Aggressive"], value="Normal")
        
        with st.container():
            st.header("💰 Cost Settings")
            price_unit = st.radio("Price Unit", ["$/Liter", "$/Gallon"], index=0, horizontal=True)
            default_price = 0.95 if price_unit == "$/Liter" else 3.50
            fuel_price = st.number_input(f"Fuel Price", value=default_price, step=0.05)

        predict_button = st.button("Simulate Trip", type="primary", use_container_width=True)

    if predict_button:
        if not origin or not destination:
            st.error("Please provide both an origin and a destination.")
        elif not os.path.exists("fuel_model.joblib"):
            st.warning("⚠️ Model not trained. Run `python routewise.py train` in your terminal.")
        else:
            with st.spinner("Analyzing physics and generating heatmap..."):
                try:
                    target_dt = departure_dt
                    if schedule_type == "Arrive by":
                        from routewise import geocode_address, get_route
                        o_c = geocode_address(origin)
                        d_c = geocode_address(destination)
                        temp_route = get_route(o_c, d_c, avoid=avoids if avoids else None)
                        target_dt = target_dt - pd.Timedelta(seconds=temp_route["duration_s"])

                    st.session_state.results = predictor.predict_trip(
                        origin, destination, 
                        weight=weight_map[v_class], 
                        displacement=engine_size, 
                        style=style,
                        avoid=avoids if avoids else None,
                        departure_time=target_dt
                    )
                except Exception as e:
                    st.error(f"Simulation failed: {e}")

    if st.session_state.results:
        res = st.session_state.results
        trip_cost = (res['fuel_l'] * 0.264172) * fuel_price if price_unit == "$/Gallon" else res['fuel_l'] * fuel_price

        # 1. Heatmap Map
        st.subheader("Simulated Route & Fuel Heatmap")
        m = folium.Map(location=res['route_coords'][0], zoom_start=12)
        
        # Draw Heatmap Segments
        for seg in res['segments']:
            color = get_segment_color(seg['efficiency'])
            folium.PolyLine(seg['coords'], color=color, weight=6, opacity=0.9, popup=f"{seg['efficiency']:.1f} L/100km").add_to(m)
            
        folium.Marker(res['route_coords'][0], icon=folium.Icon(color="green", icon="play")).add_to(m)
        folium.Marker(res['route_coords'][-1], icon=folium.Icon(color="red", icon="stop")).add_to(m)
        sw, ne = [min(p[0] for p in res['route_coords']), min(p[1] for p in res['route_coords'])], [max(p[0] for p in res['route_coords']), max(p[1] for p in res['route_coords'])]
        m.fit_bounds([sw, ne])
        st_folium(m, use_container_width=True, height=500, key="sim_map_heatmap")

        # Legend for Heatmap
        st.markdown("""
            <div style="display: flex; gap: 20px; font-size: 0.8rem; justify-content: center; margin-bottom: 20px;">
                <span><b style="color: #2ecc71;">⬤</b> Efficient (&lt;7)</span>
                <span><b style="color: #f1c40f;">⬤</b> Moderate (7-11)</span>
                <span><b style="color: #e74c3c;">⬤</b> High Consumption (&gt;11)</span>
            </div>
        """, unsafe_allow_html=True)

        # 2. Metrics Row
        st.markdown('<div class="section-header">Simulation Insights</div>', unsafe_allow_html=True)
        col1, col2, col3, col4, col5 = st.columns(5)
        col1.metric("Distance", f"{res['distance_km']:.1f} km")
        col2.metric("Efficiency", f"{res['fuel_economy_l_100km']:.2f} L/100km")
        col3.metric("Total Fuel", f"{res['fuel_l']:.2f} L")
        col4.metric("Estimated Cost", f"${trip_cost:.2f}")
        col5.metric("CO₂ Impact", f"{res['co2_kg']:.2f} kg")
        
        st.divider()
        c1, c2, c3 = st.columns(3)
        with c1: st.caption(f"**Cost Context:** ${fuel_price:.2f} per {price_unit.split('/')[-1]}")
        with c2: st.caption(f"**Target Time:** {res['scheduled_dt'].strftime('%b %d, %I:%M %p')}")
        with c3: st.caption("**Model Info:** Two-stage AI pipeline (Traffic Model + Fuel Ensemble).")

        # 3. Elevation Chart
        st.subheader("⛰️ Terrain Elevation Profile")
        chart_data = pd.DataFrame({
            "Distance (km)": np.arange(0, len(res['elevations'])) * (res['distance_km'] / len(res['elevations'])),
            "Elevation (m)": res['elevations']
        }).set_index("Distance (km)")
        st.area_chart(chart_data, height=200, use_container_width=True)
    else:
        st.info("👈 Configure your vehicle and route preferences in the sidebar to begin.")

if __name__ == "__main__":
    main()
