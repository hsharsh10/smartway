"""Private local reviewer CLI; a reviewer identifier is not authentication."""

from __future__ import annotations

import argparse
from pathlib import Path

from backend.app.db.database import SessionLocal, engine
from backend.app.db.migrations import migrate_database
from backend.app.services.quote_review_service import QuoteReviewService


def build_parser():
    parser = argparse.ArgumentParser(description="Review private manual fare observations")
    parser.add_argument("command", choices=("list", "inspect", "verify", "reject"))
    parser.add_argument("--observation-id", type=int)
    parser.add_argument("--evidence-root", default="backend/private_evidence")
    parser.add_argument("--reviewer-id")
    parser.add_argument("--review-method", default="MANUAL_EVIDENCE_REVIEW")
    parser.add_argument("--reason")
    parser.add_argument("--confirm-evidence-reviewed", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    migrate_database(engine)
    service = QuoteReviewService()
    db = SessionLocal()
    try:
        if args.command == "list":
            for observation in service.list_unreviewed(db):
                print(f"{observation.id}: {observation.provider_code}/{observation.category_code} {observation.quoted_fare} INR")
            return 0
        if args.observation_id is None:
            raise ValueError("--observation-id is required")
        observation = service.inspect(db, args.observation_id)
        if observation is None:
            raise ValueError("observation not found")
        if args.command == "inspect":
            print({"id": observation.id, "provider": observation.provider_code,
                   "category": observation.category_code, "status": observation.verification_status,
                   "source": observation.source, "evidence_uri": observation.evidence_uri,
                   "evidence_sha256": observation.evidence_sha256})
            return 0
        if not args.reviewer_id or not args.reason:
            raise ValueError("--reviewer-id and --reason are required")
        status = "VERIFIED" if args.command == "verify" else "REJECTED"
        service.review(db, args.observation_id, new_status=status,
                       reviewer_identifier=args.reviewer_id,
                       review_method=args.review_method, reason=args.reason,
                       evidence_root=Path(args.evidence_root),
                       evidence_confirmed=args.confirm_evidence_reviewed)
        print(f"Observation {args.observation_id} marked {status}")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Review failed: {exc}")
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
