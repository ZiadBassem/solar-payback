"""Flask web app for solar-payback. All the math lives in solar.py."""

import sqlite3

import requests
from flask import Flask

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
