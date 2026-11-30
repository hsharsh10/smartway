# SmartWay deployment prerequisites

## Vercel

- Configure the React/Vite project and set VITE_OLA_MAPS_BROWSER_KEY to a browser credential restricted to the deployed origin. Vite exposes VITE_* variables to the browser. Keep server credentials on Render.
- The current Vercel rewrites contain a preconfigured Render hostname. Verify it against the intended service and update it for deployment, or set VITE_API_BASE_URL to the intended backend API base ending in /api/v1 as appropriate.

## Render

- Supply OLA_MAPS_API_KEY as a server-side environment variable. OLA_MAPS_ENABLED and OLA_MAPS_BASE_URL are read by the existing backend configuration.
- Set DATABASE_URL if using a managed database. The app defaults to local SQLite. Verify persistence before relying on stored changes.
- For local Docker Compose, supply POSTGRES_PASSWORD and DATABASE_URL in the shell or an ignored .env file. The URL must use the same database credentials as the db service.
- Local databases and generated model artifacts are excluded. The backend retains its existing model initialization and fallback behavior.

## Private transit data

Provision authorized copies separately, using the repository-relative paths below. This snapshot contains no feed data or private SQLite database.

| Directory | Required files |
| --- | --- |
| backend/data/raw/dmrc/ | agency.txt, calendar.txt, routes.txt, shapes.txt, stops.txt, stop_times.txt, trips.txt |
| backend/data/raw/dtc/ | routes.txt, stops.txt, stop_times.txt, trips.txt |

The existing DTC matcher reads those four files. The local DTC feed also contains agency.txt, calendar.txt, feed_info.txt, and shapes.txt. These are excluded and are optional for the current matcher. Run the existing DMRC import against the deployed database so the app can find the imported topology.

Provider-side credential rotation is separate from source sanitization. Do not reuse previously exposed credentials.
