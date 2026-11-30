"""Dry-run-first private CSV importer for manual quote collection."""

from __future__ import annotations

import argparse
from pathlib import Path

from backend.app.db.database import SessionLocal, engine
from backend.app.db.migrations import migrate_database
from backend.app.services.quote_collection_service import QuoteCollectionService


def build_parser():
    parser = argparse.ArgumentParser(description="Validate/import private manual fare quotes")
    parser.add_argument("--csv", required=True, dest="csv_path")
    parser.add_argument("--evidence-root", default="backend/private_evidence")
    parser.add_argument("--commit", action="store_true", help="write validated rows; dry-run is the default")
    parser.add_argument("--allow-probable-duplicates", action="store_true")
    return parser


def _run(args) -> int:
    migrate_database(engine)
    service = QuoteCollectionService(Path(args.evidence_root))
    db = SessionLocal()
    try:
        valid, errors = service.validate_csv(args.csv_path, db)
        if errors:
            for error in errors:
                print(error)
            print(f"Validation failed: {len(errors)} error(s)")
            db.rollback()
            return 2
        if not args.commit:
            print(f"Dry-run valid rows: {len(valid)}; no database writes performed")
            return 0

        # Revalidate against the current database immediately before commit.
        db.rollback()
        valid, errors = service.validate_csv(args.csv_path, db)
        if errors:
            for error in errors:
                print(error)
            db.rollback()
            return 2
        inserted, messages = service.insert_validated(
            db, valid, allow_probable_duplicates=args.allow_probable_duplicates
        )
        db.commit()
        for message in messages:
            print(message)
        print(f"Committed rows: {inserted}; exact duplicates skipped: {len(valid) - inserted}")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Import rolled back: {exc}")
        return 1
    finally:
        db.close()


def main(argv=None):
    return _run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
