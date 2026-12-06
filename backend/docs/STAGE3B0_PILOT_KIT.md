# Stage 3B.0 Delhi NCR pilot kit

This kit is preparation only. The benchmark template is the empty [benchmark_predictions_template.csv](../app/cli/benchmark_predictions_template.csv). It contains no predictions or provider quotes. The existing manual quote template remains [manual_quotes_template.csv](../app/cli/manual_quotes_template.csv).

## Final baseline

- Complete backend suite: **99 passed**.
- Working database observations: **1,200**.
- Manual observations in the working database: **0**.
- Review records in the working database: **0**.
- No ML training, quote import, or historical-row modification was performed for this preparation stage.

## Supported provider/category registry

Use the exact codes and product names below. The importer validates the provider/category pair against this registry.

| Provider | Code | Product name | Normalized category | Pilot use |
|---|---|---|---|---|
| Uber | `uber` | Uber Go | `uber_go` / Cab | Yes |
| Uber | `uber` | Uber Auto | `uber_auto` / Auto | Yes |
| Uber | `uber` | Uber Moto | `uber_moto` / Bike | Yes |
| Ola | `ola` | Ola Mini | `ola_mini` / Cab | Yes |
| Ola | `ola` | Ola Auto | `ola_auto` / Auto | Yes |
| Rapido | `rapido` | Rapido Bike | `rapido_bike` / Bike | Yes |
| Rapido | `rapido` | Rapido Auto | `rapido_auto` / Auto | Yes |
| Rapido | `rapido` | Rapido Cab | `rapido_cab` / Cab | Yes |

There is no registered Ola Bike, Rapido product beyond these three entries, or inDrive category. Do not invent a product/category code when a provider app does not display that product.

The route search endpoint is `POST /api/v1/routes/search`. Fare estimation is `POST /api/v1/fares/estimate`. The manual observation endpoint is not used for this pilot; collection goes through the private CSV workflow.

## 48-observation collection matrix

Collect six observations for each registered provider/category combination: one short, medium, and long route during morning peak, and the same three route lengths during afternoon off-peak. This gives 8 categories × 6 observations = 48 observations.

| Route key | Example corridor and coordinates | Target segment | Notes |
|---|---|---:|---|
| S | Connaught Place/Rajiv Chowk `(28.6328,77.2197)` → India Gate `(28.6129,77.2295)` | Short | Record the actual routed distance; do not force a distance bucket. |
| M | Hauz Khas `(28.5431,77.2064)` → Rajiv Chowk `(28.6328,77.2197)` | Medium | Use the same endpoints for comparable provider quotes. |
| L | Connaught Place/Rajiv Chowk `(28.6328,77.2197)` → DLF Cyber City `(28.4967,77.0903)` | Long | Cross Delhi–Gurugram boundary; record provider-displayed distance/duration when shown. |

For each of the eight categories, collect:

| Time window | Routes | Observations per category |
|---|---|---:|
| Morning peak, 08:00–11:00 Asia/Kolkata | S, M, L | 3 |
| Afternoon off-peak, 14:00–16:00 Asia/Kolkata | S, M, L | 3 |

The exact time should vary within each window. Use two collection sessions if practical: 24 observations in one session and 24 in another, with different dates or times. This is a diagnostic benchmark, not enough data for production ML training.

## Benchmark capture and leakage control

Create one benchmark row before opening or recording the corresponding provider quote:

1. Start the application and search the selected route.
2. Record the exact pickup/drop coordinates, prediction timestamp, route fare, range, source, confidence, distance, duration, geometry source, pricing fingerprint, and model version in the benchmark CSV.
3. Save the provider quote reference in `provider_quote_reference`, but do not import the quote yet.
4. Capture the provider's displayed fare, category/product, distance/duration, capture time, expiry if shown, surge/discount indicators, and redacted evidence.
5. Add the provider quote to a separate copy of the manual quote CSV, linking it to the benchmark sample through `provider_quote_id` or `notes`.
6. Run dry-run validation. Review the output. Commit only after the prediction capture is complete and the benchmark copy has been preserved.

Never make the benchmark prediction after importing the corresponding observation. Do not verify the manual quote before making the prediction. Manual quotes remain excluded from production Tier 2 and ML even after verification, so this sequencing prevents both direct and reviewed-data leakage.

The benchmark template fields are:

- `benchmark_sample_id`: stable unique value such as `B3B0-001`.
- `collection_session_id`: safe identifier such as `delhi-pilot-2026-11-24-am`.
- `provider_code`, `category_code`: exact registry codes above.
- `pickup_lat`, `pickup_lon`, `drop_lat`, `drop_lon`: decimal degrees, for example `28.6328` and `77.2197`.
- `prediction_captured_at`: timezone-aware ISO-8601, for example `2026-11-24T09:15:00+05:30`.
- `smartway_estimated_fare`, `smartway_range_min`, `smartway_range_max`: INR values as displayed by the API.
- `fare_source`: exact API value such as `ESTIMATED_FALLBACK`, `ML_PREDICTED`, or `OBSERVED`.
- `confidence`: `High`, `Medium`, or `Low` when provided.
- `route_distance_km`, `route_duration_min`: values from the route response.
- `geometry_source`: `GOOGLE_ROUTES`, `OSRM`, `SYNTHETIC_CORRIDOR`, or `UNKNOWN`.
- `pricing_config_fingerprint`: reproducible configuration/version identifier; do not invent one if the running build does not expose it.
- `model_version`: model metadata version when the response is genuinely ML-backed; otherwise leave blank.
- `provider_quote_reference`: link/reference to the later manual observation, not the fare itself.

Keep the benchmark CSV separate from `manual_quotes_template.csv`. Never add benchmark rows to `fare_observations`.

## Windows PowerShell workflow

From the repository root, install dependencies only if the environment is not already set up:

```powershell
python -m pip install -r .\backend\requirements.txt
Set-Location .\frontend
npm install
Set-Location ..
```

Start the backend in one PowerShell window:

```powershell
Set-Location C:\Users\pc\Downloads\vision-track-main
python -m backend.app.seed_data.seed
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

Start the frontend in a second PowerShell window:

```powershell
Set-Location C:\Users\pc\Downloads\vision-track-main\frontend
npm run dev
```

Open `http://localhost:5173`, select a route, and capture the displayed route response before collecting the provider quote. For a reproducible API capture, use a JSON request such as:

```powershell
$request = @{
  origin_name = "Connaught Place"
  origin_lat = 28.6328
  origin_lon = 77.2197
  dest_name = "India Gate"
  dest_lat = 28.6129
  dest_lon = 77.2295
  travel_datetime = "2026-11-24T09:15:00+05:30"
  mode_preference = "cab_auto_only"
  priority = "best_overall"
} | ConvertTo-Json

$response = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/routes/search `
  -ContentType "application/json" -Body $request
$response | ConvertTo-Json -Depth 20 | Set-Content .\backend\private_imports\B3B0-001-route-response.json
```

Create the private directories if needed; their contents must remain outside version control:

```powershell
New-Item -ItemType Directory -Force .\backend\private_evidence | Out-Null
New-Item -ItemType Directory -Force .\backend\private_imports | Out-Null
```

After recording the prediction and redacted evidence, validate the manual quote CSV without writing:

```powershell
python -m backend.app.cli.quote_import `
  --csv .\backend\private_imports\pilot_quotes.csv `
  --evidence-root .\backend\private_evidence
```

Commit only after reviewing the dry-run output:

```powershell
python -m backend.app.cli.quote_import `
  --csv .\backend\private_imports\pilot_quotes.csv `
  --evidence-root .\backend\private_evidence --commit
```

List and inspect imported observations:

```powershell
python -m backend.app.cli.quote_review list --evidence-root .\backend\private_evidence
python -m backend.app.cli.quote_review inspect --observation-id 123 --evidence-root .\backend\private_evidence
```

Verification requires a reviewer identity, reason, evidence recheck, and explicit confirmation. The identifier is not authentication:

```powershell
python -m backend.app.cli.quote_review verify `
  --observation-id 123 `
  --reviewer-id reviewer-1 `
  --review-method MANUAL_EVIDENCE_REVIEW `
  --reason "Evidence manually checked against displayed quote" `
  --confirm-evidence-reviewed `
  --evidence-root .\backend\private_evidence
```

Reject a quote without making it eligible:

```powershell
python -m backend.app.cli.quote_review reject `
  --observation-id 123 `
  --reviewer-id reviewer-1 `
  --review-method MANUAL_EVIDENCE_REVIEW `
  --reason "Evidence does not match the submitted observation" `
  --evidence-root .\backend\private_evidence
```

## Manual quote fields and formatting

Use the exact fields in [manual_quotes_template.csv](../app/cli/manual_quotes_template.csv). Coordinates and amounts must be finite. Use `INR`, `EXACT`, and a positive `quoted_fare` for an exact quote. Use `PROVIDER`, `SMARTWAY`, or `UNKNOWN` only for measurement-source fields. Timestamps must include a timezone, such as `2026-11-24T09:15:00+05:30`; they are normalized to naive UTC internally. Keep `evidence_uri` relative to the private evidence directory and provide a SHA-256 hash when possible.

The provider product name is the displayed product name, while `category_code` is the normalized registry code. Do not substitute a product name or category from another provider.

## Range-only provider quotes

Do not put a range-only quote into the current importer. Because the existing database requires `quoted_fare`, the importer rejects a row with only `fare_min` and `fare_max` rather than storing a midpoint. Record the range in the benchmark/pilot notes or a separate private range-capture file with the sample ID, provider reference, capture time, minimum, maximum, and evidence reference. Keep it out of `fare_observations` until a separately approved schema/policy change supports first-class range-only records.

## Practical limitations

- Provider apps may show different products, discounts, surge text, quote expiry, or route measurements at different times; record exactly what is displayed.
- Manual collection is subject to account/device/location conditions and is not equivalent to an authorized provider API quote.
- A 48-observation pilot is a diagnostic benchmark, not evidence for retraining or production calibration.
- No scraping, reverse-engineered API, credential sharing, or terms-violating collection is permitted.
- Do not upload screenshots, private paths, account identifiers, or unredacted personal information to the repository.
