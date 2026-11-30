"""Private local review workflow for manually collected observations."""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from backend.app.models.models import FareObservation, FareObservationReview
from backend.app.provenance import FareClassification, VerificationStatus
from backend.app.services.quote_collection_service import IDENTIFIER_RE, QuoteCollectionService


class QuoteReviewService:
    def list_unreviewed(self, db: Session):
        return (db.query(FareObservation)
                .filter(FareObservation.classification == FareClassification.MANUAL_PROVIDER_QUOTE.value,
                        FareObservation.verification_status == VerificationStatus.UNREVIEWED.value)
                .order_by(FareObservation.id).all())

    def inspect(self, db: Session, observation_id: int):
        return db.query(FareObservation).filter(FareObservation.id == observation_id).one_or_none()

    def review(self, db: Session, observation_id: int, *, new_status: str,
               reviewer_identifier: str, review_method: str, reason: str,
               evidence_root, evidence_confirmed: bool = False):
        if not IDENTIFIER_RE.fullmatch(reviewer_identifier or ""):
            raise ValueError("reviewer identifier is invalid")
        if not IDENTIFIER_RE.fullmatch(review_method or ""):
            raise ValueError("review method is invalid")
        if not reason or not reason.strip():
            raise ValueError("review reason is required")
        if new_status not in (VerificationStatus.VERIFIED.value, VerificationStatus.REJECTED.value):
            raise ValueError("unsupported review status")
        if new_status == VerificationStatus.VERIFIED.value and not evidence_confirmed:
            raise ValueError("verification requires explicit evidence review confirmation")

        observation = self.inspect(db, observation_id)
        if observation is None:
            raise ValueError("observation not found")
        if observation.classification != FareClassification.MANUAL_PROVIDER_QUOTE.value:
            raise ValueError("only manual observations may be reviewed here")
        if observation.verification_status != VerificationStatus.UNREVIEWED.value:
            raise ValueError("only unreviewed observations may transition")

        evidence_hash = None
        if observation.evidence_uri:
            collector = QuoteCollectionService(evidence_root)
            try:
                _, evidence_hash = collector._evidence(observation.evidence_uri, observation.evidence_sha256 or "")
            except ValueError:
                if new_status == VerificationStatus.VERIFIED.value:
                    raise
        elif new_status == VerificationStatus.VERIFIED.value:
            raise ValueError("verification requires evidence")

        now = datetime.utcnow()
        event = FareObservationReview(
            observation_id=observation.id,
            previous_verification_status=observation.verification_status,
            new_verification_status=new_status,
            reviewer_identifier=reviewer_identifier,
            review_method=review_method,
            reviewed_at=now,
            review_reason=reason.strip(),
            evidence_checked=bool(evidence_hash),
            evidence_sha256_at_review=evidence_hash,
        )
        observation.verification_status = new_status
        observation.verification_method = review_method
        metadata = {}
        if observation.provenance_metadata:
            try:
                parsed = json.loads(observation.provenance_metadata)
                if isinstance(parsed, dict):
                    metadata = parsed
            except json.JSONDecodeError:
                metadata = {"original_metadata": observation.provenance_metadata}
        metadata.update({"last_review_reason": reason.strip(), "last_reviewer_identifier": reviewer_identifier})
        observation.provenance_metadata = json.dumps(metadata, sort_keys=True)
        db.add(event)
        try:
            db.flush()
            db.commit()
        except Exception:
            db.rollback()
            raise
        return observation, event
