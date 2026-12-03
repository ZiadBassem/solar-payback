"""Flask web app for solar-payback. All the math lives in solar.py."""

import math
import os
import secrets
import sqlite3
from functools import wraps

import requests
from flask import Flask, flash, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import solar

app = Flask(__name__)

# Sessions are signed with this key. Set SECRET_KEY on a real server; the
# random fallback only means everyone is logged out when the server restarts.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DATABASE = "solar.db"
CACHE_MAX_AGE = "-365 days"   # SQLite date offset: re-fetch NASA data older than a year
CITY_NAMES = sorted(solar.CITIES)
MIN_PASSWORD_LENGTH = 8


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def init_db():
    """Create the tables if they don't exist yet."""
    db = sqlite3.connect(DATABASE)
    with open("schema.sql") as file:
        db.executescript(file.read())
    db.close()


init_db()


# Query helper with help from Claude
def query(sql, *args):
    """Run one SQL statement with `?` placeholders and return its rows."""
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        rows = db.execute(sql, args).fetchall()
        db.commit()
    finally:
        db.close()
    return rows


# Cache-then-NASA pattern with help from Claude
def get_irradiance(city):
    """12 monthly sunlight values for `city`.

    Uses the saved copy if it is less than a year old; otherwise asks NASA
    and saves the answer. If NASA is unreachable, an old copy beats nothing.
    """
    rows = query(
        "SELECT kwh_per_m2_day, fetched_at > datetime('now', ?) AS fresh "
        "FROM irradiance WHERE city = ? ORDER BY month",
        CACHE_MAX_AGE, city,
    )
    cached = []
    for row in rows:
        cached.append(row["kwh_per_m2_day"])

    if len(cached) == 12 and rows[0]["fresh"]:
        return cached

    lat, lon = solar.CITIES[city]
    try:
        monthly = solar.get_monthly_irradiance(lat, lon)
    except requests.RequestException:
        if len(cached) == 12:
            return cached
        raise

    for month, value in enumerate(monthly, start=1):
        query(
            "INSERT OR REPLACE INTO irradiance (city, month, kwh_per_m2_day, fetched_at) "
            "VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            city, month, value,
        )
    return monthly


# ---------------------------------------------------------------------------
# Calculator
# ---------------------------------------------------------------------------

def read_inputs(form):
    """Check the calculator inputs. Returns (inputs, error); one is None."""
    inputs = {"city": form.get("city")}
    for name in ("summer_bill", "winter_bill", "roof_area", "cost_per_kw"):
        try:
            value = float(form.get(name, ""))
        except (TypeError, ValueError):
            value = None
        if value is not None and not math.isfinite(value):
            value = None    # float() also accepts "nan" and "inf"
        inputs[name] = value

    if inputs["city"] not in solar.CITIES:
        return None, "Choose a city from the list."
    for name in ("summer_bill", "winter_bill"):
        if inputs[name] is None or inputs[name] < 0:
            return None, "Enter both bills in EGP."
    if inputs["roof_area"] is None or inputs["roof_area"] <= 0:
        return None, "Enter the roof area in square metres."
    if inputs["cost_per_kw"] is None or inputs["cost_per_kw"] <= 0:
        return None, "Enter the installed price per kW in EGP."
    return inputs, None


def assess(inputs):
    """Run the engine on checked inputs. Raises if sunlight data is unavailable."""
    irradiance = get_irradiance(inputs["city"])
    summer_kwh = solar.bill_to_kwh(inputs["summer_bill"])
    winter_kwh = solar.bill_to_kwh(inputs["winter_bill"])
    consumption = solar.monthly_consumption(summer_kwh, winter_kwh)
    options = solar.size_options(
        consumption, irradiance, inputs["roof_area"], inputs["cost_per_kw"]
    )
    best = solar.recommended_option(options)

    # Bills before and after, first year, for the recommended size
    summer = winter = None
    if best:
        bills = solar.monthly_bills(
            consumption, solar.monthly_production(irradiance, best["kw"])
        )
        summer = bills[6]   # July
        winter = bills[0]   # January

    return {
        "summer_kwh": summer_kwh,
        "winter_kwh": winter_kwh,
        "roof_kw": solar.roof_capacity_kw(inputs["roof_area"]),
        "options": options,
        "best": best,
        "summer": summer,
        "winter": winter,
    }


def show_assessment(form, error=None):
    """Render the calculator page for `form`, with results when it is valid."""
    inputs, input_error = read_inputs(form)
    if input_error:
        return render_template(
            "index.html", cities=CITY_NAMES, form=form, error=input_error
        ), 400
    try:
        results = assess(inputs)
    except (requests.RequestException, ValueError):
        message = "Couldn't get sunlight data for that city right now. Try again later."
        return render_template(
            "index.html", cities=CITY_NAMES, form=form, error=message
        ), 503
    return render_template(
        "index.html", cities=CITY_NAMES, form=form, error=error, **results
    )


@app.route("/", methods=["GET", "POST"])
def index():
    """Show the form; on submit, size the system and show the options."""
    if request.method == "GET":
        return render_template("index.html", cities=CITY_NAMES, form={})
    return show_assessment(request.form)


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------

# Adapted from CS50 Finance's login_required
def login_required(view):
    """Send visitors who aren't logged in to the login page."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if session.get("user_id") is None:
            return redirect("/login")
        return view(*args, **kwargs)
    return wrapper


@app.route("/register", methods=["GET", "POST"])
def register():
    """Create an account and log it in."""
    if request.method == "GET":
        return render_template("register.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    confirmation = request.form.get("confirmation", "")

    error = None
    if not username:
        error = "Choose a username."
    elif len(password) < MIN_PASSWORD_LENGTH:
        error = f"Use a password of at least {MIN_PASSWORD_LENGTH} characters."
    elif password != confirmation:
        error = "The passwords don't match."
    if error:
        return render_template("register.html", error=error, username=username), 400

    try:
        query(
            "INSERT INTO users (username, hash) VALUES (?, ?)",
            username, generate_password_hash(password),
        )
    except sqlite3.IntegrityError:
        error = "That username is taken."
        return render_template("register.html", error=error, username=username), 400

    user = query("SELECT id FROM users WHERE username = ?", username)[0]
    session.clear()
    session["user_id"] = user["id"]
    session["username"] = username
    flash("Account created.")
    return redirect("/")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Log a user in."""
    session.clear()
    if request.method == "GET":
        return render_template("login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    rows = query("SELECT id, hash FROM users WHERE username = ?", username)
    if len(rows) != 1 or not check_password_hash(rows[0]["hash"], password):
        error = "Wrong username or password."
        return render_template("login.html", error=error, username=username), 403

    session["user_id"] = rows[0]["id"]
    session["username"] = username
    return redirect("/")


@app.route("/logout")
def logout():
    """Log the user out."""
    session.clear()
    return redirect("/")


# ---------------------------------------------------------------------------
# Saved scenarios
# ---------------------------------------------------------------------------

@app.route("/save", methods=["POST"])
@login_required
def save():
    """Save the calculator inputs under a name."""
    inputs, error = read_inputs(request.form)
    name = request.form.get("name", "").strip()
    if error:
        return show_assessment(request.form)
    if not name:
        return show_assessment(request.form, error="Give the scenario a name to save it.")

    query(
        "INSERT INTO scenarios "
        "(user_id, name, city, summer_bill, winter_bill, roof_area, cost_per_kw) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        session["user_id"], name, inputs["city"], inputs["summer_bill"],
        inputs["winter_bill"], inputs["roof_area"], inputs["cost_per_kw"],
    )
    flash(f"Saved \"{name}\".")
    return redirect("/scenarios")


@app.route("/scenarios")
@login_required
def scenarios():
    """List the user's saved scenarios with their current results."""
    rows = query(
        "SELECT * FROM scenarios WHERE user_id = ? ORDER BY created_at DESC, id DESC",
        session["user_id"],
    )
    saved = []
    for row in rows:
        try:
            best = assess(dict(row))["best"]
            available = True
        except (requests.RequestException, ValueError):
            best = None
            available = False
        saved.append({"scenario": row, "best": best, "available": available})
    return render_template("scenarios.html", saved=saved)


@app.route("/scenarios/<int:scenario_id>")
@login_required
def open_scenario(scenario_id):
    """Open a saved scenario in the calculator."""
    rows = query(
        "SELECT * FROM scenarios WHERE id = ? AND user_id = ?",
        scenario_id, session["user_id"],
    )
    if not rows:
        flash("That scenario doesn't exist.")
        return redirect("/scenarios")
    return show_assessment(dict(rows[0]))


@app.route("/scenarios/<int:scenario_id>/delete", methods=["POST"])
@login_required
def delete_scenario(scenario_id):
    """Delete one of the user's scenarios."""
    query(
        "DELETE FROM scenarios WHERE id = ? AND user_id = ?",
        scenario_id, session["user_id"],
    )
    flash("Scenario deleted.")
    return redirect("/scenarios")
