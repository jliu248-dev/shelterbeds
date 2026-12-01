from datetime import datetime, timezone

from app.extensions import db


def _now():
    return datetime.now(timezone.utc)


class IntakeCall(db.Model):
    """One AI search. Stored so usage limits hold across server instances and restarts.

    Only who searched and when are saved. The request text is never stored.
    """

    __tablename__ = "intake_calls"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now, index=True)
