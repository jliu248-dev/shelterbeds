"""AI intake: describe what you need (typed or spoken, any language) and get matched.

GET  /intake/        the page (geolocation + voice run in the browser)
POST /intake/match   JSON {text, lat?, lon?} -> understood needs + matching shelters
"""
import time

from flask import current_app, jsonify, render_template, request, session, url_for
from flask_login import current_user

from app.beds.holds import active_hold_for, expire_stale_holds
from app.decorators import approved_required
from app.intake import bp
from app.intake.ai import IntakeError, understand_request
from app.intake.matching import find_matches
from app.models import Role

MAX_TEXT_LENGTH = 1000
# Light per-session guard against someone hammering the paid API.
RATE_LIMIT_COUNT = 10
RATE_LIMIT_WINDOW = 60  # seconds


@bp.route("/")
@approved_required
def index():
    return render_template("intake/index.html",
                           ai_enabled=bool(current_app.config.get("ANTHROPIC_API_KEY")))


def _rate_limited():
    now = time.time()
    recent = [t for t in session.get("intake_calls", []) if now - t < RATE_LIMIT_WINDOW]
    if len(recent) >= RATE_LIMIT_COUNT:
        session["intake_calls"] = recent
        return True
    session["intake_calls"] = recent + [now]
    return False


def _coord(value, limit):
    """A float within [-limit, limit], or None for missing/garbage input."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if -limit <= f <= limit else None


def _error(message, status):
    return jsonify({"error": message}), status


@bp.route("/match", methods=["POST"])
@approved_required
def match():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return _error("Please type or say what you need.", 400)
    if len(text) > MAX_TEXT_LENGTH:
        return _error(f"Please keep it under {MAX_TEXT_LENGTH} characters.", 400)
    if not current_app.config.get("ANTHROPIC_API_KEY"):
        return _error("The assistant isn't set up on this server. Please browse beds instead.", 503)
    if _rate_limited():
        return _error("Too many requests. Please wait a minute and try again.", 429)

    lat, lon = _coord(data.get("lat"), 90), _coord(data.get("lon"), 180)
    if lat is None or lon is None:
        lat = lon = None

    try:
        result = understand_request(text)
    except IntakeError as e:
        return _error(str(e), 502)

    expire_stale_holds()  # release expired holds so counts are current
    matches = find_matches(result.needs, lat, lon)

    is_seeker = current_user.role == Role.SEEKER
    can_hold = is_seeker and active_hold_for(current_user) is None

    return jsonify({
        "language": {"code": result.language_code, "name": result.language_name},
        "english_translation": result.english_translation,
        "reply": result.reply,
        "needs": result.needs.model_dump(),
        "labels": result.labels.model_dump(),
        "used_location": lat is not None,
        "can_hold": can_hold,
        "matches": [
            {
                "shelter_id": m.shelter.id,
                "name": m.shelter.name,
                "city": m.shelter.city,
                "serves": m.shelter.serves,
                "address": m.shelter.full_address,
                "url": url_for("shelters.detail", shelter_id=m.shelter.id),
                "pets_allowed": m.shelter.pets_allowed,
                "distance_km": m.distance_km,
                "distance_is_approx": m.distance_is_approx,
                "open_beds": m.open_beds,
                "beds": [
                    {"label": b.label, "available": b.available,
                     "hold_url": url_for("beds.hold_bed", bed_type_id=b.bed_type_id)}
                    for b in m.beds
                ],
            }
            for m in matches
        ],
    })
