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
