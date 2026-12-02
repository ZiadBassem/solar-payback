import requests

# Constant Assumptions for Solar Power Calculation
USABLE_ROOF_FRACTION = 0.40   # flat roofs: tanks, dishes, access
PANEL_EFFICIENCY = 0.20       # typical commercial modules
PERFORMANCE_RATIO = 0.78      # heat and dust losses in Cairo
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

# Extract paramter data from NASA for SOLAR information
def get_monthly_irradiance(lat, lon):
    url = "https://power.larc.nasa.gov/api/temporal/climatology/point"
    params = {
        "parameters": "ALLSKY_SFC_SW_DWN",
        "community": "RE",
        "latitude": lat,
        "longitude": lon,
        "format": "JSON",
    }
    response = requests.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    # Extract the monthly solar energy hitting ground
    values = data["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"]
    MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    monthly = []
    for month in MONTHS:
        monthly.append(values[month])
    return monthly
# Transform Solar Power to Electricity for Calculation
def monthly_production(irradiance, roof_area):
    """Return kWh produced in each of the 12 months."""
    production = []
    for sun, days in zip(irradiance, DAYS_IN_MONTH):
        kwh = (sun * days * roof_area * USABLE_ROOF_FRACTION
               * PANEL_EFFICIENCY * PERFORMANCE_RATIO)
        production.append(kwh)
    return production


if __name__ == "__main__":
    irradiance = get_monthly_irradiance(30.04, 31.24)
    print(monthly_production(irradiance, 100))