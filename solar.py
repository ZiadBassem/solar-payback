"""Solar payback engine for Egyptian households.

Everything that isn't web lives here: sunlight data, production, the
Egyptian tariff, consumption estimates, sizing and savings.
app.py imports from this file; it contains no Flask code.
"""

import math

import requests


# ---------------------------------------------------------------------------
# Egyptian household electricity tariff, effective August 2026 bills.
# Derived from EgyptERA's Aug 2024 schedule + the official 12% increase
# (tier 1 unchanged); confirmed against Vetogate, Sinai News, Youm7, Masrawy.
# Prices in EGP per kWh. Constants prepared with help from Claude.
# ---------------------------------------------------------------------------

# Segment 1: total consumption 0–100 kWh
TIER_1_PRICE = 0.68      # first 50 kWh
TIER_2_PRICE = 0.8736    # 51–100 kWh

# Segment 2: total consumption 101–650 kWh (tiers 1 and 2 no longer apply)
TIER_3_PRICE = 1.064     # first 200 kWh
TIER_4_PRICE = 1.736     # 201–350 kWh
TIER_5_PRICE = 2.184     # 351–650 kWh

# Segment 3: total 651–1000 kWh, all consumption at one price
TIER_6_PRICE = 2.352

# Segment 4: total above 1000 kWh, all consumption at one price
TIER_7_PRICE = 2.89

# Customer service fee (EGP per month), chosen by the band the TOTAL falls in.
# Each pair: (upper limit of the band in kWh, fee). The seven bands are the
# seven tariff tiers.
SERVICE_FEES = [
    (50, 3),
    (100, 6),
    (200, 12),
    (350, 20),
    (650, 50),
    (1000, 60),
    (float("inf"), 100),
]

# Upper limit for bill_to_kwh's search. Far above any household's month,
# and keeps a mistyped huge bill from looping forever.
MAX_MONTHLY_KWH = 10_000


# ---------------------------------------------------------------------------
# Solar model assumptions
# ---------------------------------------------------------------------------

USABLE_ROOF_FRACTION = 0.40   # flat roofs: tanks, dishes, access, row spacing
PANEL_EFFICIENCY = 0.20       # typical commercial modules (0.2 kW per m² of panel)
PERFORMANCE_RATIO = 0.78      # heat, dust, wiring and inverter losses in Cairo

DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

NASA_URL = "https://power.larc.nasa.gov/api/temporal/climatology/point"
NASA_FILL_VALUE = -999        # NASA's code for "no data"

# Cities offered in the form: (latitude, longitude). NASA's grid cells are
# about 50 km across, so two decimals is more precision than the data has.
# City coordinates compiled with help from Claude
CITIES = {
    # Greater Cairo
    "Cairo": (30.04, 31.24),
    "Giza": (30.01, 31.21),
    "New Cairo": (30.03, 31.47),
    "6th of October": (29.94, 30.93),
    "Sheikh Zayed": (30.04, 30.98),
    # Delta and canal
    "Alexandria": (31.20, 29.92),
    "Damanhur": (31.03, 30.47),
    "Kafr El Sheikh": (31.11, 30.94),
    "Tanta": (30.79, 31.00),
    "Shebin El Kom": (30.55, 31.01),
    "Benha": (30.47, 31.18),
    "Mansoura": (31.04, 31.38),
    "Zagazig": (30.59, 31.50),
    "Damietta": (31.42, 31.81),
    "Port Said": (31.26, 32.30),
    "Ismailia": (30.60, 32.27),
    "Suez": (29.97, 32.53),
    # Upper Egypt
    "Faiyum": (29.31, 30.84),
    "Beni Suef": (29.07, 31.10),
    "Minya": (28.11, 30.74),
    "Asyut": (27.18, 31.18),
    "Sohag": (26.56, 31.69),
    "Qena": (26.16, 32.72),
    "Luxor": (25.69, 32.64),
    "Aswan": (24.09, 32.90),
    # Coasts, Sinai and desert
    "Marsa Matruh": (31.35, 27.24),
    "Hurghada": (27.26, 33.81),
    "Arish": (31.13, 33.80),
    "El Tor": (28.24, 33.62),
    "Sharm El Sheikh": (27.92, 34.33),
    "Kharga": (25.44, 30.55),
}


# ---------------------------------------------------------------------------
# Money assumptions (defaults; installers will override cost later)
# ---------------------------------------------------------------------------

COST_PER_KW = 20_000          # EGP, installed (panels, inverter, mounting, labour)
PANEL_LIFE_YEARS = 25         # typical panel warranty
INVERTER_LIFE_YEARS = 12      # string inverters last 10–15 years; Egypt's heat → low end
INVERTER_SHARE = 0.20         # replacement inverter ≈ 20% of the installed price
DEGRADATION = 0.005           # panels lose about 0.5% of output each year
SIZE_STEP_KW = 0.5            # sizes offered: 0.5, 1.0, 1.5 ... kW
MAX_EXTRA_PAYBACK = 15        # years: extra panels must earn back their own cost by then


# ---------------------------------------------------------------------------
# Sunlight
# ---------------------------------------------------------------------------

# Request pattern and month extraction
def get_monthly_irradiance(lat, lon):
    """Return 12 long-term monthly averages (Jan–Dec) of daily solar energy
    on a horizontal surface, in kWh/m²/day, from NASA POWER climatology."""
    params = {
        "parameters": "ALLSKY_SFC_SW_DWN",
        "community": "RE",
        "latitude": lat,
        "longitude": lon,
        "format": "JSON",
    }
    response = requests.get(NASA_URL, params=params, timeout=30)
    response.raise_for_status()
    data = response.json()

    values = data["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"]
    monthly = []
    for month in MONTHS:
        value = values[month]
        if value == NASA_FILL_VALUE:
            raise ValueError(f"NASA has no solar data for {month} at ({lat}, {lon})")
        monthly.append(value)
    return monthly


# ---------------------------------------------------------------------------
# Production
# ---------------------------------------------------------------------------

# Production model with help from Claude
def production_per_kw(irradiance):
    """kWh produced by 1 kW of panels in each of the 12 months.

    NASA's kWh/m²/day equals peak sun hours, and panels are rated at
    1000 W/m², so 1 kW of panels makes sun × days × losses kWh a month.
    """
    per_kw = []
    for sun, days in zip(irradiance, DAYS_IN_MONTH):
        per_kw.append(sun * days * PERFORMANCE_RATIO)
    return per_kw


def monthly_production(irradiance, kw):
    """kWh produced in each of the 12 months by a system of `kw` kilowatts."""
    production = []
    for kwh_per_kw in production_per_kw(irradiance):
        production.append(kwh_per_kw * kw)
    return production


def roof_capacity_kw(roof_area):
    """Maximum kW of panels a roof of `roof_area` m² can hold."""
    return roof_area * USABLE_ROOF_FRACTION * PANEL_EFFICIENCY


# ---------------------------------------------------------------------------
# Tariff
# ---------------------------------------------------------------------------

def service_fee(kwh):
    """Monthly customer service fee in EGP for a month's total consumption."""
    for limit, fee in SERVICE_FEES:
        if kwh <= limit:
            return fee


# Bill calculation
def monthly_bill(kwh):
    """Monthly bill in EGP for a given consumption in kWh."""
    if kwh < 0:
        raise ValueError("consumption cannot be negative")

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


# Reverse search
def bill_to_kwh(bill):
    """Largest whole kWh whose bill does not exceed `bill` EGP.

    Anything above that (late fees, arrears, estimated readings, typos)
    is treated as not electricity, which keeps the estimate conservative.
    """
    kwh = 0
    while kwh < MAX_MONTHLY_KWH and monthly_bill(kwh + 1) <= bill:
        kwh += 1
    return kwh


# ---------------------------------------------------------------------------
# Consumption
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Sizing and savings
# ---------------------------------------------------------------------------

# Sizing and savings with help from Claude
def no_excess_size_kw(consumption, irradiance, roof_area):
    """Largest system that never produces more than the household uses in
    any month, capped by the roof. A lower bound for the size search."""
    limits = []
    for use, made in zip(consumption, production_per_kw(irradiance)):
        limits.append(use / made)
    return min(min(limits), roof_capacity_kw(roof_area))


def monthly_bills(consumption, production):
    """Each month's kWh and bill, without solar and with solar.

    Production above a month's consumption earns nothing (no net metering in v1).
    """
    months = []
    for use, made in zip(consumption, production):
        grid_use = max(0, use - made)
        months.append({
            "kwh_before": use,
            "kwh_after": grid_use,
            "bill_before": monthly_bill(use),
            "bill_after": monthly_bill(grid_use),
        })
    return months


def yearly_savings(consumption, production):
    """EGP saved over a year: bills without solar minus bills with solar."""
    total = 0
    for month in monthly_bills(consumption, production):
        total += month["bill_before"] - month["bill_after"]
    return total


# ---------------------------------------------------------------------------
# Payback and size options
# ---------------------------------------------------------------------------

# Lifetime savings, payback and size search with help from Claude
def savings_by_year(consumption, production):
    """EGP saved in each year of the panels' life, as output degrades."""
    savings = []
    for year in range(PANEL_LIFE_YEARS):
        factor = (1 - DEGRADATION) ** year
        degraded = []
        for made in production:
            degraded.append(made * factor)
        savings.append(yearly_savings(consumption, degraded))
    return savings


def payback_years(cost, savings):
    """Years until total savings cover the cost, or None if they never do."""
    saved = 0
    for year, saving in enumerate(savings):
        if saving > 0 and saved + saving >= cost:
            return year + (cost - saved) / saving
        saved += saving
    return None


def size_options(consumption, irradiance, roof_area, cost_per_kw=COST_PER_KW):
    """Every size worth considering, from SIZE_STEP_KW up to the roof's limit.

    Stops once a bigger system saves nothing more: from there on,
    extra panels only add cost. `cost_per_kw` is the installer's price.
    """
    options = []
    previous_savings = 0
    steps = int(roof_capacity_kw(roof_area) / SIZE_STEP_KW)
    for step in range(1, steps + 1):
        kw = step * SIZE_STEP_KW
        savings = savings_by_year(consumption, monthly_production(irradiance, kw))
        if savings[0] <= previous_savings:
            break
        previous_savings = savings[0]

        cost = kw * cost_per_kw
        inverter_cost = cost * INVERTER_SHARE

        # Money left each year after paying for the inverter replacement
        net_savings = list(savings)
        net_savings[INVERTER_LIFE_YEARS] -= inverter_cost

        options.append({
            "kw": kw,
            "cost": cost,
            "inverter_cost": inverter_cost,
            "net_savings": net_savings,
            "first_year_savings": savings[0],
            "payback_years": payback_years(cost, net_savings),
            "lifetime_profit": sum(net_savings) - cost,
        })
    return options


def recommended_option(options):
    """The size to recommend, or None if no size ever pays back.

    Start from the smallest size that pays back, then move up only when
    the extra panels earn back their own extra cost within MAX_EXTRA_PAYBACK
    years. Stops us selling panels that barely beat leaving money in the bank.
    """
    best = None
    for option in options:
        if option["payback_years"] is None:
            continue
        if best is None:
            best = option
            continue

        extra_cost = option["cost"] - best["cost"]
        extra_savings = []
        for bigger, smaller in zip(option["net_savings"], best["net_savings"]):
            extra_savings.append(bigger - smaller)
        extra_payback = payback_years(extra_cost, extra_savings)
        if extra_payback is not None and extra_payback <= MAX_EXTRA_PAYBACK:
            best = option
    return best


# ---------------------------------------------------------------------------
# Self-test: python solar.py
# ---------------------------------------------------------------------------

def _run_tests(irradiance):
    """Check the tariff against hand calculations, then run Cairo end to end."""
    expected_bills = {80: 66.21, 400: 632.40, 650: 1178.40, 651: 1591.15, 700: 1706.40}
    for kwh, bill in expected_bills.items():
        assert round(monthly_bill(kwh), 2) == bill, (kwh, monthly_bill(kwh))

    expected_kwh = {632.40: 400, 1178.40: 650, 1300: 650, 90: 100, 1: 0}
    for bill, kwh in expected_kwh.items():
        assert bill_to_kwh(bill) == kwh, (bill, bill_to_kwh(bill))

    for kwh in range(2001):
        assert bill_to_kwh(monthly_bill(kwh)) == kwh, kwh

    curve = monthly_consumption(600, 200)
    assert round(curve[0]) == 200 and round(curve[3]) == 300 and round(curve[6]) == 600

    print("all tariff and curve tests passed")

    size = no_excess_size_kw(curve, irradiance, 100)
    production = monthly_production(irradiance, size)
    print("no-excess size:", round(size, 2), "kW")
    print("July production:", round(production[6]), "kWh")
    print("savings:", round(yearly_savings(curve, production)), "EGP/year")

    assert payback_years(100, [40, 40, 40]) == 2.5
    assert payback_years(100, [10, 10]) is None
    assert payback_years(100, [40, 40, -50, 40, 40]) == 4.75

    options = size_options(curve, irradiance, 100)
    best = recommended_option(options)
    print()
    print("  kW     cost  saves/yr  payback  25-yr profit")
    for option in options:
        payback = option["payback_years"]
        payback_text = f"{payback:5.1f} yr" if payback else "  never"
        marker = "  <- recommended" if option is best else ""
        print(f"{option['kw']:4.1f} {option['cost']:8,.0f} "
              f"{option['first_year_savings']:9,.0f}  {payback_text} "
              f"{option['lifetime_profit']:13,.0f}{marker}")


if __name__ == "__main__":
    lat, lon = CITIES["Cairo"]
    _run_tests(get_monthly_irradiance(lat, lon))
