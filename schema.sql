-- Database for solar-payback.
-- Code holds the rules (tariff, assumptions, cities); the database holds
-- data that arrives while the site runs.

-- Cache of NASA POWER sunlight, one row per city per month.
-- Re-fetched from NASA when fetched_at is more than a year old.
CREATE TABLE IF NOT EXISTS irradiance (
    city TEXT NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    kwh_per_m2_day REAL NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (city, month)
);

-- Accounts. Passwords are stored only as salted hashes.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    hash TEXT NOT NULL
);

-- Saved assessments. Only the inputs are stored: results are recalculated
-- when a scenario is opened, so they follow tariff changes automatically.
CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    summer_bill REAL NOT NULL,
    winter_bill REAL NOT NULL,
    roof_area REAL NOT NULL,
    cost_per_kw REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS scenarios_by_user ON scenarios (user_id);
