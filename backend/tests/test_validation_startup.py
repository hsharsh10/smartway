import pytest
from sqlalchemy import create_engine, text

from backend.app.db.database import Base
from backend.app.db.migrations import validate_database_schema
from backend.app.models import models  # noqa: F401


def test_validation_detects_missing_schema_without_creating_tables():
    engine = create_engine("sqlite://")
    with pytest.raises(RuntimeError, match="requires migration"):
        validate_database_schema(engine)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM sqlite_master WHERE type='table'")).scalar_one() == 0


def test_validation_accepts_complete_schema_and_rejects_missing_version():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)"))
        for version in ("001_fare_observation_provenance", "002_quote_collection_foundation", "003_dmrc_gtfs_storage"):
            connection.execute(text("INSERT INTO schema_migrations VALUES (:version)"), {"version": version})
    validate_database_schema(engine)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM schema_migrations WHERE version = :version"), {"version": "003_dmrc_gtfs_storage"})
    with pytest.raises(RuntimeError, match="003_dmrc_gtfs_storage"):
        validate_database_schema(engine)
