"""Flask web app for solar-payback. All the math lives in solar.py."""

import sqlite3

import requests
from flask import Flask, render_template, request

import solar

app = Flask(__name__)

DATABASE = "solar.db"
CACHE_MAX_AGE = "-365 days"   # SQLite date offset: re-fetch NASA data older than a year


def init_db():
    """Create the tables if they don't exist yet."""
    db = sqlite3.connect(DATABASE)
    with open("schema.sql") as file:
        db.executescript(file.read())
    db.close()


init_db()


# Cache-then-NASA pattern with help from Claude
def get_irradiance(city):
    """12 monthly sunlight values for `city`.

    Uses the saved copy if it is less than a year old; otherwise asks NASA
    and saves the answer. If NASA is unreachable, an old copy beats nothing.
    """
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        "SELECT kwh_per_m2_day, fetched_at > datetime('now', ?) AS fresh "
        "FROM irradiance WHERE city = ? ORDER BY month",
        (CACHE_MAX_AGE, city),
    ).fetchall()

    cached = []
    for row in rows:
        cached.append(row["kwh_per_m2_day"])

    if len(cached) == 12 and rows[0]["fresh"]:
        db.close()
        return cached

    lat, lon = solar.CITIES[city]
    try:
        monthly = solar.get_monthly_irradiance(lat, lon)
    except requests.RequestException:
        db.close()
        if len(cached) == 12:
            return cached
        raise

    for month, value in enumerate(monthly, start=1):
        db.execute(
            "INSERT OR REPLACE INTO irradiance (city, month, kwh_per_m2_day, fetched_at) "
            "VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            (city, month, value),
        )
    db.commit()
    db.close()
    return monthly


def read_number(name):
    """The form field `name` as a float, or None if it isn't a number."""
    try:
        return float(request.form.get(name, ""))
    except ValueError:
        return None


@app.route("/", methods=["GET", "POST"])
def index():
    """Show the form; on submit, size the system and show the options."""
    cities = sorted(solar.CITIES)
    if request.method == "GET":
        return render_template("index.html", cities=cities, form={})

    form = request.form
    city = form.get("city")
    summer_bill = read_number("summer_bill")
    winter_bill = read_number("winter_bill")
    roof_area = read_number("roof_area")
    cost_per_kw = read_number("cost_per_kw")

    error = None
    if city not in solar.CITIES:
        error = "Choose a city from the list."
    elif summer_bill is None or winter_bill is None or summer_bill < 0 or winter_bill < 0:
        error = "Enter both bills in EGP."
    elif roof_area is None or roof_area <= 0:
        error = "Enter the roof area in square metres."
    elif cost_per_kw is None or cost_per_kw <= 0:
        error = "Enter the installed price per kW in EGP."
    if error:
        return render_template("index.html", cities=cities, form=form, error=error), 400

    try:
        irradiance = get_irradiance(city)
    except (requests.RequestException, ValueError):
        error = "Couldn't get sunlight data for that city right now. Try again later."
        return render_template("index.html", cities=cities, form=form, error=error), 503

    summer_kwh = solar.bill_to_kwh(summer_bill)
    winter_kwh = solar.bill_to_kwh(winter_bill)
    consumption = solar.monthly_consumption(summer_kwh, winter_kwh)
    options = solar.size_options(consumption, irradiance, roof_area, cost_per_kw)
    best = solar.recommended_option(options)

    # Bills before and after, first year, for the recommended size
    summer = winter = None
    if best:
        bills = solar.monthly_bills(consumption, solar.monthly_production(irradiance, best["kw"]))
        summer = bills[6]   # July
        winter = bills[0]   # January

    return render_template(
        "index.html",
        cities=cities,
        form=form,
        summer_kwh=summer_kwh,
        winter_kwh=winter_kwh,
        roof_kw=solar.roof_capacity_kw(roof_area),
        options=options,
        best=best,
        summer=summer,
        winter=winter,
    )
