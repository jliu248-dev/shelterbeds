"""Server-side usage limits for AI search, so the Claude API bill stays bounded.

Counts are kept in the database (not the session cookie, which a user can clear
or replay). Three limits apply, all set in config.py:

- per user per hour   (stops one person hammering the button)
- per user per day
- whole site per day  (seekers are approved automatically, so someone could make
                       many accounts; this caps total spend no matter what)

A call is recorded *before* the API request, so failed requests still count.
"""
from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import func, select

from app.extensions import db
from app.models import IntakeCall


class LimitReached(Exception):
    """The message is safe to show the user."""


def _count(since, user_id=None):
    q = select(func.count(IntakeCall.id)).where(IntakeCall.created_at >= since)
    if user_id is not None:
        q = q.where(IntakeCall.user_id == user_id)
    return db.session.scalar(q)


def check_and_record(user_id):
    """Raise LimitReached if any limit is hit; otherwise record this call."""
    cfg = current_app.config
    now = datetime.now(timezone.utc)
    hour_ago, day_ago = now - timedelta(hours=1), now - timedelta(days=1)

    if _count(day_ago) >= cfg["INTAKE_SITE_DAILY_LIMIT"]:
        current_app.logger.warning("Intake: site-wide daily limit reached")
        raise LimitReached("AI search has hit today's limit. Please browse open beds instead.")
    if _count(day_ago, user_id) >= cfg["INTAKE_USER_DAILY_LIMIT"]:
        raise LimitReached("You've reached today's AI search limit. Please browse open beds instead.")
    if _count(hour_ago, user_id) >= cfg["INTAKE_USER_HOURLY_LIMIT"]:
        raise LimitReached("Too many searches. Please wait a bit and try again.")

    db.session.add(IntakeCall(user_id=user_id, created_at=now))
    db.session.commit()
