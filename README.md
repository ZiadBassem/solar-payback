# Solar Payback

#### Video Demo: https://youtu.be/Hf-Obcftmlo

#### Description:

Solar Payback is a web app that tells an Egyptian household whether rooftop solar is worth it for them, and how big the system should be. You enter your city, one summer electricity bill, one winter electricity bill, the size of your roof, and the installer's price per kW. The app turns the bills back into kWh, estimates your consumption for the whole year, works out what panels on your roof would produce each month, and compares every system size from 0.5 kW upwards. For each size it shows the cost, the savings in the first year, how many years it takes to pay for itself, and the profit over the 25-year life of the panels. It recommends one size, and shows what your July and January bills would be with it. If you register, you can save scenarios (for example "my flat" and "my parents' house") and compare them side by side.

I built it because most solar calculators I found either ignore how Egyptian electricity is actually billed or quietly assume you should cover your whole roof. In Egypt that question is unusually interesting, because the tariff is tiered with large jumps between segments, so the first kWh that solar removes are the most expensive ones you pay for.

## How it works

### Sunlight

Sunlight data comes from NASA POWER's climatology API, which is free and needs no key. For a given latitude and longitude it returns the long-term average (2001–2025) of daily solar energy reaching the ground for each month, in kWh/m²/day (the `ALLSKY_SFC_SW_DWN` parameter). That number equals "peak sun hours": the number of hours per day at the 1000 W/m² that panels are rated at. NASA marks missing data with -999, so the code checks for that value and raises an error rather than doing math on it.

The values are for a horizontal surface, while real panels are tilted towards the sun. Over a year that makes my estimate slightly low, which is the safe direction for a tool that tells people to spend money.

### Production

One kW of panels produces `sun hours × days in the month × performance ratio` kWh in a month. The performance ratio of 0.78 covers losses from heat, dust, wiring and the inverter, which are all significant in Egypt. A roof's capacity is `area × 0.40 usable × 0.20 panel efficiency`, so a 100 m² roof holds about 8 kW. Only 40% of a flat Egyptian roof is usually free once you account for water tanks, satellite dishes, access and spacing between panel rows. For Cairo this gives about 1,626 kWh per kW per year, which sits inside the 1,600–1,800 range published for Cairo. All these assumptions are named constants at the top of `solar.py`.

### The tariff

The household tariff (August 2026 bills) is the Egyptian Electricity Regulatory Agency's August 2024 table with every price except the first tier raised by exactly 12%. I checked the result to the decimal against several Arabic news sources. Several English sites published different figures; I rejected them because they are not a 12% increase on the official table, and many online calculators also bill incorrectly by ignoring how the segments work.

The structure matters more than the prices. Consumption is billed in segments: up to 100 kWh the cheap tiers apply; from 101 to 650 kWh the first two tiers disappear and you start at a higher price; from 651 to 1000 kWh every kWh costs the same higher price; above 1000 kWh every kWh costs the top price. On top of that, a monthly service fee is set by the band your total falls in. This creates cliffs: going from 650 to 651 kWh adds about 413 EGP to the bill, and from 1000 to 1001 about 581 EGP. A small solar system that pulls a household back below one of those lines saves far more than the kWh alone suggest, and this is what the calculator is built around.

### From bill to kWh

People know their bill in pounds, not their consumption in kWh, so `bill_to_kwh` reverses the tariff. It returns the largest whole number of kWh whose bill does not exceed what the user entered. Anything above that (late fees, arrears, estimated readings or a typo) is treated as not being electricity, which again keeps the estimate on the low side. A test converts every consumption from 0 to 2000 kWh to a bill and back, and checks that it returns the same number.

### The year from two bills

Asking for twelve readings is a lot on a first visit, and many homes use prepaid meters without paper bills, so the calculator asks for one summer and one winter bill. It places the winter value in January and the summer value in July and blends between them with a squared cosine. Squaring keeps the winter months flat and makes the summer peak narrow, so the curve underestimates rather than overestimates consumption.

### Sizing and the recommendation

For each size in 0.5 kW steps up to the roof's capacity, the engine calculates the bill with and without solar for every month of every year of the panels' life. Panels lose 0.5% of their output each year, and the inverter is replaced once, around year 12, at about 20% of the installed price. Production above a month's consumption earns nothing, because v1 does not model net metering. The loop stops as soon as a bigger system saves nothing extra.

Choosing which size to recommend was the hardest design decision. The size with the most 25-year profit is often one where the last extra panels barely earn back what they cost. In my Cairo test case, 2.5 kW makes the most profit on paper, but going from 2.0 to 2.5 kW means paying 10,000 EGP more for panels that need almost 18 years to earn that money back, and once you account for inflation they lose money. So the recommendation starts from the smallest size that pays for itself and only moves up when the extra panels earn back their own extra cost within 15 years (`MAX_EXTRA_PAYBACK`). I checked this against Egypt's current inflation, interest rates and electricity-subsidy plans, and the rule picks the same size that makes the most money in today's pounds under a realistic middle scenario. The full table is always shown, so the customer can still choose a bigger system knowingly.

## Files

- `solar.py` contains the whole engine and no web code: NASA data, production, the tariff, bill-to-kWh, the consumption curve, sizing, payback and the recommendation. Running `python solar.py` runs its self-tests (tariff values checked by hand, the round trip, the curve and payback) and prints the size table for Cairo. Keeping it separate from Flask means it can be tested on its own and reused later, for example by an installer tool.
- `app.py` is the Flask app: routes for the calculator, registration, login, logout, saving, listing, opening and deleting scenarios. It also holds the sunlight cache and a small `query()` helper so every database call is written the same way, with `?` placeholders.
- `schema.sql` defines three tables: `irradiance` (the NASA cache), `users` (usernames and password hashes) and `scenarios` (saved inputs, linked to `users`).
- `templates/` holds `layout.html` (header, navigation and messages), `index.html` (the form and results), `login.html`, `register.html` and `scenarios.html`.
- `static/styles.css` holds the styling on top of Bootstrap.
- `requirements.txt` lists the Python packages.

## Design decisions

**Rules in code, data in the database.** The tariff, assumptions and city list live in `solar.py`. They change about once a year, and when they do, a code change is tested and recorded in git history. The database only holds data that arrives while the site runs: NASA's answers and users' scenarios.

**Caching NASA.** NASA takes a few seconds per request and its data barely changes, so each city's sunlight is saved in SQLite with the date it was fetched. A cache hit is instant; data older than a year is fetched again; and if NASA is unreachable, the old copy is used rather than failing.

**Saving inputs, not results.** A saved scenario stores only the city, bills, roof and price. Results are recalculated each time it is opened, so when the tariff changes, every saved scenario follows automatically instead of showing outdated numbers.

**Erring towards the customer.** Whenever an estimate is uncertain (sunlight on a flat surface, unexplained extra money on a bill, the shape of the consumption curve, unused surplus power), I chose the assumption that makes solar look slightly worse rather than better. The goal is the most savings per pound invested, not zero grid use.

## Limitations and future work

- A full assessment mode using twelve monthly readings instead of two.
- Tilted-panel production (for example with pvlib) and a consumption curve shaped by real temperatures (NASA's T2M data) instead of a fixed cosine.
- Net metering, which Egypt allows for small systems, as an option that credits surplus power.
- Battery storage as a separate scenario that also has to pay for itself.
- An installer interface with their own prices and quotes.
- For a public deployment: a fixed `SECRET_KEY`, CSRF protection and a production server.

## Running it

```
python -m venv .venv
.venv\Scripts\activate          (Windows; on macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
flask run
```

`python solar.py` runs the engine's tests.

## Acknowledgements

Sunlight data: NASA POWER (power.larc.nasa.gov). Tariff: the Egyptian Electricity Regulatory Agency's published schedule and the August 2026 increase. `login_required` is adapted from CS50 Finance. I used Claude (an AI assistant) for research and for help writing parts of the code; those parts are marked with comments in the source.
