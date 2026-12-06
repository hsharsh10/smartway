# Stage 3A.2 private quote collection

The empty template is [manual_quotes_template.csv](../app/cli/manual_quotes_template.csv). It contains no observations.

Required fields are `provider_code`, `provider_product_name`, `category_code`, all pickup/drop coordinates, `distance_km`, `duration_min`, `fare_type`, `currency`, timezone-aware `quote_captured_at`, `collector_id`, `collection_session_id`, and `evidence_uri`. `quoted_fare` is required for both `EXACT` and `RANGE` because the existing database column is non-null; range-only input is rejected rather than converted to a midpoint. `fare_min` and `fare_max` are required for `RANGE` and must bracket `quoted_fare`. `EXACT` requires the exact amount and, when supplied, equal minimum and maximum values.

Optional fields are provider distance/duration and their measurement sources, expiry, provider quote ID, evidence SHA-256, discount, surge multiplier/display flag, and notes. Controlled values are `EXACT`/`RANGE`, `PROVIDER`/`SMARTWAY`/`UNKNOWN`, and `INR` for this pilot. Unknown provider measurements remain empty.

## Commands (PowerShell)

Dry-run is the default:

```powershell
python -m backend.app.cli.quote_import --csv .\backend\app\cli\manual_quotes_template.csv --evidence-root .\backend\private_evidence
```

Commit after a clean dry-run:

```powershell
python -m backend.app.cli.quote_import --csv .\path\quotes.csv --evidence-root .\backend\private_evidence --commit
```

Probable duplicates require an explicit second decision:

```powershell
python -m backend.app.cli.quote_import --csv .\path\quotes.csv --evidence-root .\backend\private_evidence --commit --allow-probable-duplicates
```

List, inspect, verify, or reject locally:

```powershell
python -m backend.app.cli.quote_review list --evidence-root .\backend\private_evidence
python -m backend.app.cli.quote_review inspect --observation-id 123 --evidence-root .\backend\private_evidence
python -m backend.app.cli.quote_review verify --observation-id 123 --reviewer-id reviewer-1 --review-method MANUAL_EVIDENCE_REVIEW --reason "Evidence manually checked" --confirm-evidence-reviewed --evidence-root .\backend\private_evidence
python -m backend.app.cli.quote_review reject --observation-id 123 --reviewer-id reviewer-1 --review-method MANUAL_EVIDENCE_REVIEW --reason "Evidence does not match" --evidence-root .\backend\private_evidence
```

The reviewer identifier is an audit value, not authentication. The private evidence directory is outside version control; evidence paths cannot escape it, use external URLs, or use symbolic links. Hashes are recomputed locally and prove file integrity only, not provider authenticity. Redact personal data and payment/account details before retaining screenshots. The pilot proposes 90-day retention, subject to permission and legal review; this stage does not automatically delete evidence.

Every imported row is internally classified as `MANUAL_PROVIDER_QUOTE`, `MANUAL_COLLECTION`, and `UNREVIEWED`. CSV values cannot set verification or authorized API provenance. Manual quotes remain excluded from production Tier 2 and ML even after review.

The current `quoted_fare` non-null schema prevents a true range-only record. The importer reports this explicitly and never stores a range midpoint as an exact quote. SQLite review history is append-only by convention, not tamper-proof; status changes and review events are committed together.

The application startup risk remains separate: importing `main`, pricing, or ML services can initialize models before migrations. These CLIs use only lightweight database and migration modules and do not initialize ML.
