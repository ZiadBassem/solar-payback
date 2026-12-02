import requests
import json

# Request pattern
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


if __name__ == "__main__":
    print(get_monthly_irradiance(30.04, 31.24))