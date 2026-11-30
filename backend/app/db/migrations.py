"""Small, repeatable schema migrations for the application's SQLite database.

PostgreSQL deployments should run the equivalent additive migration through a
versioned migration tool before starting the application. This module is kept
SQLite-specific because the local application currently uses SQLite by default.
"""

from datetime import datetime, timezone
import os
import shutil
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from backend.app.db.database import Base

PROVENANCE_MIGRATION = "001_fare_observation_provenance"
QUOTE_COLLECTION_MIGRATION = "002_quote_collection_foundation"
DMRC_GTFS_MIGRATION = "003_dmrc_gtfs_storage"


def validate_database_schema(engine: Engine) -> None:
    """Check schema compatibility without creating or modifying anything."""
    from backend.app.models import models  # noqa: F401 - register all application models

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    missing = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            missing.append(table.name)
            continue
        columns = {column["name"] for column in inspector.get_columns(table.name)}
        missing.extend(f"{table.name}.{column.name}" for column in table.columns if column.name not in columns)
    if "schema_migrations" not in tables:
        missing.append("schema_migrations")
    else:
        with engine.connect() as connection:
            applied = set(connection.execute(text("SELECT version FROM schema_migrations")).scalars())
        missing.extend(version for version in (PROVENANCE_MIGRATION, QUOTE_COLLECTION_MIGRATION, DMRC_GTFS_MIGRATION) if version not in applied)
    if missing:
        raise RuntimeError("Database schema requires migration: " + ", ".join(missing))
PROVENANCE_COLUMNS = {
    "classification": "VARCHAR(50)",
    "verification_status": "VARCHAR(20)",
    "verification_method": "VARCHAR(50)",
    "quote_captured_at": "DATETIME",
    "ingested_at": "DATETIME",
    "quote_expires_at": "DATETIME",
    "evidence_uri": "VARCHAR(500)",
    "evidence_sha256": "VARCHAR(64)",
    "collector_id": "VARCHAR(100)",
    "collection_session_id": "VARCHAR(100)",
    "provider_quote_id": "VARCHAR(200)",
    "provenance_metadata": "TEXT",
}

QUOTE_COLLECTION_COLUMNS = {
    "provider_product_name": "VARCHAR(120)",
    "currency": "VARCHAR(10)",
    "fare_min": "FLOAT",
    "fare_max": "FLOAT",
    "fare_type": "VARCHAR(10)",
    "provider_distance_km": "FLOAT",
    "provider_duration_min": "FLOAT",
    "distance_source": "VARCHAR(20)",
    "duration_source": "VARCHAR(20)",
    "discount_amount": "FLOAT",
    "surge_displayed": "BOOLEAN",
    "duplicate_fingerprint": "VARCHAR(64)",
}


def _sqlite_database_path(engine: Engine) -> Path | None:
    database = engine.url.database
    if not database or database == ":memory:":
        return None
    return Path(database).resolve()


def _backup_sqlite_database(engine: Engine) -> Path | None:
    return _backup_sqlite_database_with_suffix(engine, ".pre-provenance.bak")


def _backup_sqlite_database_with_suffix(engine: Engine, suffix: str) -> Path | None:
    database_path = _sqlite_database_path(engine)
    if database_path is None or not database_path.exists():
        return None
    backup_path = database_path.with_name(database_path.name + suffix)
    if not backup_path.exists():
        shutil.copy2(database_path, backup_path)
    return backup_path


def migrate_sqlite_database(engine: Engine) -> None:
    """Create the current schema or add provenance columns without data rewrites."""
    if engine.dialect.name != "sqlite":
        raise ValueError("migrate_sqlite_database only supports SQLite engines")

    inspector = inspect(engine)
    if "fare_observations" not in inspector.get_table_names():
        Base.metadata.create_all(bind=engine)

    inspector = inspect(engine)
    existing_columns = {column["name"] for column in inspector.get_columns("fare_observations")}
    missing_columns = [name for name in PROVENANCE_COLUMNS if name not in existing_columns]
    if missing_columns:
        _backup_sqlite_database(engine)
    row_count_before = None
    source_values_before = None

    with engine.connect() as connection:
        connection.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version VARCHAR(100) PRIMARY KEY, applied_at DATETIME NOT NULL)"
        ))
        migration_exists = connection.execute(
            text("SELECT 1 FROM schema_migrations WHERE version = :version"),
            {"version": PROVENANCE_MIGRATION},
        ).first() is not None

        if missing_columns:
            row_count_before = connection.execute(
                text("SELECT COUNT(*) FROM fare_observations")
            ).scalar_one()
            source_values_before = connection.execute(
                text("SELECT id, source FROM fare_observations ORDER BY id")
            ).all()
            for name in missing_columns:
                connection.execute(text(
                    f"ALTER TABLE fare_observations ADD COLUMN {name} {PROVENANCE_COLUMNS[name]}"
                ))
            connection.commit()

        if not migration_exists:
            connection.execute(
                text("INSERT INTO schema_migrations(version, applied_at) VALUES (:version, :applied_at)"),
                {"version": PROVENANCE_MIGRATION,
                 "applied_at": datetime.now(timezone.utc).replace(tzinfo=None)},
            )
            connection.commit()

        if row_count_before is not None:
            row_count_after = connection.execute(
                text("SELECT COUNT(*) FROM fare_observations")
            ).scalar_one()
            source_values_after = connection.execute(
                text("SELECT id, source FROM fare_observations ORDER BY id")
            ).all()
            if row_count_before != row_count_after or source_values_before != source_values_after:
                raise RuntimeError("Fare observation migration changed row count or source values")

        # Stage 3A.1: additive collection metadata and review history.
        inspector = inspect(engine)
        existing_columns = {column["name"] for column in inspector.get_columns("fare_observations")}
        missing_collection_columns = [
            name for name in QUOTE_COLLECTION_COLUMNS if name not in existing_columns
        ]
        review_table_exists = "fare_observation_reviews" in inspector.get_table_names()
        collection_migration_exists = connection.execute(
            text("SELECT 1 FROM schema_migrations WHERE version = :version"),
            {"version": QUOTE_COLLECTION_MIGRATION},
        ).first() is not None

        if not collection_migration_exists and (missing_collection_columns or not review_table_exists):
            _backup_sqlite_database_with_suffix(engine, ".pre-stage3a1.bak")
            row_count_before = connection.execute(
                text("SELECT COUNT(*) FROM fare_observations")
            ).scalar_one()
            source_values_before = connection.execute(
                text("SELECT id, source FROM fare_observations ORDER BY id")
            ).all()
            for name in missing_collection_columns:
                connection.execute(text(
                    f"ALTER TABLE fare_observations ADD COLUMN {name} {QUOTE_COLLECTION_COLUMNS[name]}"
                ))
            connection.execute(text(
                "CREATE TABLE IF NOT EXISTS fare_observation_reviews ("
                "id INTEGER PRIMARY KEY, "
                "observation_id INTEGER NOT NULL, "
                "previous_verification_status VARCHAR(20), "
                "new_verification_status VARCHAR(20) NOT NULL, "
                "reviewer_identifier VARCHAR(100) NOT NULL, "
                "review_method VARCHAR(50) NOT NULL, "
                "reviewed_at DATETIME NOT NULL, "
                "review_reason TEXT, "
                "evidence_checked BOOLEAN NOT NULL DEFAULT 0, "
                "evidence_sha256_at_review VARCHAR(64), "
                "FOREIGN KEY(observation_id) REFERENCES fare_observations(id)"
                ")"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_fare_observations_duplicate_fingerprint "
                "ON fare_observations(duplicate_fingerprint)"
            ))
            connection.commit()
            row_count_after = connection.execute(
                text("SELECT COUNT(*) FROM fare_observations")
            ).scalar_one()
            source_values_after = connection.execute(
                text("SELECT id, source FROM fare_observations ORDER BY id")
            ).all()
            if row_count_before != row_count_after or source_values_before != source_values_after:
                raise RuntimeError("Collection migration changed row count or source values")

        if not collection_migration_exists:
            connection.execute(
                text("INSERT INTO schema_migrations(version, applied_at) VALUES (:version, :applied_at)"),
                {"version": QUOTE_COLLECTION_MIGRATION,
                 "applied_at": datetime.now(timezone.utc).replace(tzinfo=None)},
            )
            connection.commit()

        # Additive DMRC GTFS storage. Importing the dataset itself remains an
        # explicit operation in dmrc_gtfs_importer and is never run at startup.
        dmrc_migration_exists = connection.execute(
            text("SELECT 1 FROM schema_migrations WHERE version = :version"),
            {"version": DMRC_GTFS_MIGRATION},
        ).first() is not None
        if not dmrc_migration_exists:
            from backend.app.models.models import (
                DmrcDatasetImport, DmrcRoute, DmrcServiceCalendar,
                DmrcShapePoint, DmrcStop, DmrcStopTime, DmrcTrip,
            )
            Base.metadata.create_all(bind=engine, tables=[
                DmrcDatasetImport.__table__, DmrcStop.__table__, DmrcRoute.__table__,
                DmrcServiceCalendar.__table__, DmrcTrip.__table__,
                DmrcStopTime.__table__, DmrcShapePoint.__table__,
            ])
            connection.execute(
                text("INSERT INTO schema_migrations(version, applied_at) VALUES (:version, :applied_at)"),
                {"version": DMRC_GTFS_MIGRATION,
                 "applied_at": datetime.now(timezone.utc).replace(tzinfo=None)},
            )
            connection.commit()

        # Small composite indexes for repeated nearest-transit lookups. Index
        # creation is additive and does not rewrite or migrate station data.
        existing_tables = set(inspect(engine).get_table_names())
        if "transit_stations" in existing_tables:
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_transit_stations_line_sequence "
                "ON transit_stations(line_name, sequence_order)"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_transit_stations_coordinates "
                "ON transit_stations(latitude, longitude)"
            ))
        if "bus_stops" in existing_tables:
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_bus_stops_coordinates "
                "ON bus_stops(latitude, longitude)"
            ))
        connection.commit()


def migrate_database(engine: Engine) -> None:
    """Run the supported database migrations before application seeding."""
    if engine.dialect.name == "sqlite":
        migrate_sqlite_database(engine)
        return
    raise RuntimeError(
        "PostgreSQL migration is not deployed by this application; run the documented "
        "additive migration before startup."
    )
