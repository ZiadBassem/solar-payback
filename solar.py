import requests
import math

# Egyptian household electricity tariff, effective August 2026 bills.
# Derived from EgyptERA's Aug 2024 schedule + the official 12% increase
# (tier 1 unchanged); confirmed against Vetogate, Sinai News, Youm7, Masrawy.
# Prices in EGP per kWh. Constants prepared with help from Claude.

# Segment 1: total consumption 0–100 kWh
TIER_1_PRICE = 0.68      # first 50 kWh
TIER_2_PRICE = 0.8736    # 51–100 kWh

# Segment 2: total consumption 101–650 kWh (lower tiers no longer apply)
TIER_3_PRICE = 1.064     # first 200 kWh
TIER_4_PRICE = 1.736     # 201–350 kWh
TIER_5_PRICE = 2.184     # 351–650 kWh

# Segment 3: total 651–1000 kWh, all consumption at one price
TIER_6_PRICE = 2.352

# Segment 4: total above 1000 kWh, all consumption at one price
TIER_7_PRICE = 2.89

# Customer service fee (EGP per month), chosen by the band the TOTAL falls in.
# Each pair: (upper limit of the band in kWh, fee).
SERVICE_FEES = [
    (50, 3),
    (100, 6),
    (200, 12),
    (350, 20),
    (650, 50),
    (1000, 60),
    (float("inf"), 100),
]

# Constant Assumptions for Solar Power Calculation
USABLE_ROOF_FRACTION = 0.40   # flat roofs: tanks, dishes, access
PANEL_EFFICIENCY = 0.20       # typical commercial modules
PERFORMANCE_RATIO = 0.78      # heat and dust losses in Cairo
DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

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

# Using The EGP Tariff System, Calculate Fee first
def service_fee(kwh):
    for limit, fee in SERVICE_FEES:
        if kwh <= limit:
            return fee
# Bill calculation adapted with help from Claude
def monthly_bill(kwh):
    """Return the monthly bill in EGP for a given consumption in kWh."""
    if kwh <= 50:
        energy = kwh * TIER_1_PRICE
    elif kwh <= 100:
        energy = 50 * TIER_1_PRICE + (kwh - 50) * TIER_2_PRICE
    elif kwh <= 200:
        energy = kwh * TIER_3_PRICE
    elif kwh <= 350:
        energy = 200 * TIER_3_PRICE + (kwh - 200) * TIER_4_PRICE
    elif kwh <= 650:
        energy = (200 * TIER_3_PRICE + 150 * TIER_4_PRICE
                  + (kwh - 350) * TIER_5_PRICE)
    elif kwh <= 1000:
        energy = kwh * TIER_6_PRICE
    else:
        energy = kwh * TIER_7_PRICE
    return energy + service_fee(kwh)
# reverse from EGP to Kwh
def bill_to_kwh(bill):
    kwh = 0
    while monthly_bill(kwh + 1) <= bill:
        kwh += 1
    return kwh
# Seasonal consumption curve with help from Claude
def monthly_consumption(summer_kwh, winter_kwh):
    """Estimate 12 months of consumption (Jan–Dec) from a summer and a winter reading.

    Winter value in January, summer value in July, blended in between.
    The squared cosine keeps winter flat and the summer peak sharp,
    which errs on the low side (conservative).
    """
    consumption = []
    for month in range(12):
        weight = ((1 - math.cos(2 * math.pi * month / 12)) / 2) ** 2
        consumption.append(winter_kwh + (summer_kwh - winter_kwh) * weight)
    return consumption


if __name__ == "__main__":
    curve = monthly_consumption(600, 200)
    for name, kwh in zip(MONTHS, curve):
        print(name, round(kwh))