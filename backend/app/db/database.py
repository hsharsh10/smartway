import os
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./backend/app/mobility.db")
VALIDATION_ONLY = os.getenv("GATIMARG_VALIDATION_ONLY", "").strip().lower() in {"1", "true", "yes", "on"}

if VALIDATION_ONLY:
    url = make_url(DATABASE_URL)
    if url.drivername != "sqlite" or not url.database or url.database == ":memory:":
        raise RuntimeError("Validation-only startup requires an existing SQLite database file")
    db_path = Path(url.database).resolve()
    if not db_path.is_file():
        raise RuntimeError("Validation-only startup requires an existing SQLite database file")
    DATABASE_URL = f"sqlite:///file:{db_path.as_posix()}?mode=ro&uri=true"

# SQLite needs check_same_thread=False
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    echo=False
)

if VALIDATION_ONLY:
    @event.listens_for(engine, "connect")
    def _readonly_connection(connection, _record):
        connection.execute("PRAGMA query_only = ON")

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
