# Penguin SmartPark

A Youngstown State University parking simulation by Sharjil Islam and Zenifa Islam Saify for CSCI 5801 Software Engineering. Drivers can find eligible lots, check regular and ADA availability, and open Google Maps directions. Parking Services can manage lot details and timed closures. Capacities and occupancy are simulated.

[Hosted demo](https://penguinsmartpark.onrender.com/)

## Run locally

On Windows, double-click **Start-SmartPark.cmd**, or use PowerShell with Python 3.12 or 3.13:

~~~powershell
git clone --branch penguin-smartpark https://github.com/sharjilislam/PenguinSmartPark.git
cd PenguinSmartPark
python -m venv libraries/.venv
.\libraries\.venv\Scripts\python.exe -m pip install -r libraries/requirements.txt
$env:SMARTPARK_ADMIN_PASSWORD = Read-Host "Choose a demo admin password (12+ characters)"
.\libraries\.venv\Scripts\python.exe -m uvicorn backend.smartpark:app --host 127.0.0.1 --port 8000
~~~

Open [Find parking](http://127.0.0.1:8000), [Parking Services](http://127.0.0.1:8000/admin), or [API docs](http://127.0.0.1:8000/docs). Local runs use SQLite.

## Run tests

~~~powershell
.\libraries\.venv\Scripts\python.exe -m pytest tests -q
~~~

The [final test log](reports/pytest_results_final.txt) records 44 passed and 1 skipped. The skipped Web Push case passed separately with a simulated push transport.

## Optional hosting and push alerts

The [Render configuration](render.yaml) uses one FastAPI process. Set the admin password and a PostgreSQL connection string in `DATABASE_URL`. Render's free service can pause its simulation and alerts while idle.

For background alerts, generate keys with `scripts/generate_push_keys.py` and set `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and `VAPID_SUBJECT`. Use HTTPS or desktop localhost. On iPhone, open SmartPark from a Home Screen installation and allow notifications.

## Campus data

Walking estimates use [OpenStreetMap data](https://www.openstreetmap.org/copyright). Lot information references the [YSU campus map](https://ysu.edu/sites/default/files/PPD_Map.pdf) and [parking rules](https://ysu.edu/parking-services/rules-regulations). Some entrances are approximate, and walking paths may include stairs.
