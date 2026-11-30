# Database migration notes

The application currently supports an explicit, additive SQLite migration for
fare-observation provenance. Startup runs `migrate_database(engine)` before
seeding. Existing SQLite files are backed up once to
`<database>.pre-provenance.bak`; the migration adds only nullable columns and
records its version in `schema_migrations`. It can be run repeatedly without
changing observation row counts or existing `source` values.

For PostgreSQL, do not run the SQLite migration module. Apply the same column
additions through the deployment's versioned migration tool, using nullable
columns and a transaction where supported. Create indexes after the columns
are present, verify row counts and source values, and deploy the application
only after the migration has completed. PostgreSQL migration execution is
documented here but is intentionally not deployed by this application change.

## Stage 3A.1 quote collection foundation

Migration `002_quote_collection_foundation` adds nullable collection metadata to
`fare_observations` and creates the additive `fare_observation_reviews` table.
Existing rows, source values, classifications and synthetic records are not
rewritten. Existing SQLite files receive a one-time
`<database>.pre-stage3a1.bak` backup; the earlier
`<database>.pre-provenance.bak` backup is never overwritten.

`quoted_fare`, `distance_km` and `duration_min` remain the normalized GatiMarg
observation values. Provider-specific fields retain values displayed by the
provider when available. `fare_min` and `fare_max` represent a displayed range
and must not be converted into an exact quote. Nullable measurement-source
fields mean the source is unknown; they do not imply GatiMarg ownership.

The review table is intended to be append-only. Future review operations must
update an observation status and append the review event transactionally. SQLite
does not provide tamper-proof audit storage, so database access must remain
restricted operationally.

Initial private evidence and import locations should be outside version control,
for example `backend/private_evidence/` and `backend/private_imports/`. Evidence
retention is 90 days subject to applicable permissions. No importer or reviewer
operation is implemented in Stage 3A.1.
