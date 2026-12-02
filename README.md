# Penguin SmartPark

A Youngstown State University campus parking **simulation** by Sharjil Islam and Zenifa Islam Saify for CSCI 5801 Software Engineering.

## Project layout

- **frontend/** contains the web pages, styles, JavaScript, and service worker.
- **backend/** contains the FastAPI application and parking logic.
- **server/** contains the Windows startup module.
- **libraries/** contains the dependency list and local Python environment.
- **data/** contains campus map data and local SQLite databases.
- **tests/**, **scripts/**, and **reports/** contain tests, utilities, and test evidence.

## Run locally

On Windows, double-click **Start-SmartPark.cmd**. Follow the password prompt if this is your first setup. The launcher reuses a password already saved for your Windows account.

From this repository in PowerShell, with Python 3.12 or 3.13 installed:

```powershell
python -m venv libraries/.venv
.\libraries\.venv\Scripts\python.exe -m pip install -r libraries/requirements.txt
$env:SMARTPARK_ADMIN_PASSWORD = Read-Host "Choose a strong Parking Services demo password (12+ characters)"
.\libraries\.venv\Scripts\python.exe -m uvicorn backend.smartpark:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 for the driver view, /admin for Parking Services, or /docs for the API. The app creates a local SQLite database by default. Set DATABASE_URL to a PostgreSQL connection string to use PostgreSQL. Run one server process so exactly one simulator and alert worker operate on the database.

Drivers choose their user type and building. The optional ADA toggle switches the space type used to filter and rank lots. The browser saves preferences on the device. Choose a result to see the directions link and enable alerts. Google Maps opens the selected lot's verified entrance when available, or an approximate point near the lot when the entrance has not been verified. SmartPark refreshes availability every 15 seconds.

Parking Services signs in with the server-configured password. The dashboard can edit permit categories and vehicle entrance details, update total and ADA capacity, close a lot with a reason, and set an estimated reopening time. Reopening takes effect automatically. Capacities cannot be reduced below current simulated occupancy. To stop only the simulator, set SMARTPARK_SIMULATION=0 before starting the server.

## Enable background notifications

Generate one VAPID key pair per deployment. Run the following locally and keep the private key out of Git:

```powershell
.\libraries\.venv\Scripts\python.exe scripts/generate_push_keys.py your-email@example.com
```

Set the printed VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, and VAPID_SUBJECT values as environment variables, then start the server. An HTTPS origin is required for testing on another device. Desktop localhost can also register the service worker. On iOS, open the app from a Home Screen installation before enabling push.

After selecting a lot, click **Enable parking alerts** and allow browser notifications. The background worker sends a low-space warning at 5% or less of the selected space type’s capacity, while at least one space remains and a full warning at zero. The watch applies to the selected regular or ADA spaces and expires one hour after selection. The notification opens SmartPark so the driver can choose another lot and open directions manually.

For a phone demo, run FastAPI on the laptop and use Cloudflare Quick Tunnel:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Open the generated HTTPS URL. Keep the laptop awake and both processes running. The URL is temporary and accessible to anyone who has it, so set a strong admin password before sharing it.

## Free hosting

The Render blueprint in render.yaml runs FastAPI. Use a free Neon PostgreSQL connection string for DATABASE_URL and configure the admin and Web Push environment values in Render. Render Free idles after 15 minutes without inbound traffic, which pauses the simulation and push worker until the service wakes. Use the laptop demo to test notifications reliably after closing the page. This repository does not provision either provider account.

## Campus data

The bundled campus dataset contains 33 labeled parking facilities, 17 named destinations, and a pedestrian network from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). The [YSU campus map](https://ysu.edu/sites/default/files/PPD_Map.pdf) and [parking rules](https://ysu.edu/parking-services/rules-regulations) provide context for the lot designations. The M30 vehicle entrance uses [YSU's published address](https://ysu.edu/pipino/venue-parking). Other directions points and pedestrian anchors can be approximate. Permit mappings are interpreted from published and mapped labels. Parking signs and YSU Parking Services are authoritative.

Demo capacities are synthetic and all current occupancy is simulated. Walking time is derived from connected mapped paths at 80 meters per minute. ADA parking selection filters space availability. The walking estimates may include stairs or other inaccessible segments. A missing route displays as unavailable. See scripts/import_campus.py for the extract bounds and import logic.

## Verify

```powershell
.\libraries\.venv\Scripts\python.exe -m pytest tests -q
```

The earlier coursework API remains runnable at backend.main:app. Use backend.smartpark:app for the complete driver and admin application.
