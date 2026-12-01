"""AI intake: matching rules, the /intake/match endpoint, and access control.

The Claude call is replaced with a fake so tests run offline and cost nothing.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.extensions import db
from app.intake import routes as intake_routes
from app.intake.ai import IntakeError, IntakeResult, Labels, Needs
from app.intake.matching import conflicts, distance_km
from app.models import BedType, IntakeCall, Role, Shelter

SCU = (37.3496, -121.9390)  # Santa Clara University


def make_needs(**overrides):
    base = dict(has_pet=False, pet_description=None, household="unknown", gender="unknown",
                age=None, people_count=1, accessibility_needs=[], urgent_safety_concern=False)
    base.update(overrides)
    return Needs(**base)


def make_result(needs, **overrides):
    labels = Labels(open_beds="camas libres", away="de distancia", pets_welcome="Se aceptan mascotas",
                    pets_unknown="Llame para confirmar mascotas", no_pets="Sin mascotas",
                    hold_bed="Reservar cama", directions="Cómo llegar",
                    no_matches="No hay camas. Llame al 211.")
    base = dict(language_code="es", language_name="Spanish",
                english_translation="I need shelter and I have a small dog",
                needs=needs, reply="Buscando una cama para usted y su perrito.", labels=labels)
    base.update(overrides)
    return IntakeResult(**base)


@pytest.fixture
def fake_ai(monkeypatch):
    """fake_ai(needs) -> make understand_request return that result; returns the list of texts sent."""
    sent = []

    def _install(needs=None, error=None):
        def fake(text):
            sent.append(text)
            if error:
                raise IntakeError(error)
            return make_result(needs or make_needs())
        monkeypatch.setattr(intake_routes, "understand_request", fake)
        return sent
    return _install


@pytest.fixture
def shelters(app):
    """Three shelters near SCU with different pet policies and bed groups."""
    with app.app_context():
        near = Shelter(name="Near No Pets", address="1 A St", city="Santa Clara",
                       latitude=37.352, longitude=-121.94, pets_allowed=False)
        pets = Shelter(name="Far Pets OK", address="2 B St", city="San Jose",
                       latitude=37.30, longitude=-121.85, pets_allowed=True)
        unknown = Shelter(name="Mid Unknown", address="3 C St", city="San Jose", pets_allowed=None)
        db.session.add_all([near, pets, unknown])
        db.session.flush()
        db.session.add_all([
            BedType(shelter_id=near.id, label="Adults", total=10, available=5),
            BedType(shelter_id=pets.id, label="Men 18+", total=10, available=2),
            BedType(shelter_id=pets.id, label="Women 18+", total=10, available=0),
            BedType(shelter_id=unknown.id, label="Families", total=4, available=1),
            BedType(shelter_id=unknown.id, label="Adults", total=4, available=3),
        ])
        db.session.commit()
        return {"near": near.id, "pets": pets.id, "unknown": unknown.id}


def post(client, text="Necesito refugio y tengo un perro pequeño", **extra):
    return client.post("/intake/match", json={"text": text, **extra})


# --- Pure matching helpers ---

def test_distance_km_is_roughly_right():
    # SCU to downtown San Jose is about 4.8 km in a straight line.
    assert 4.5 < distance_km(*SCU, 37.3382, -121.8863) < 5.2


@pytest.mark.parametrize("label,needs,expected", [
    ("Men 18+", make_needs(gender="female"), True),
    ("Men 18+", make_needs(gender="male"), False),
    ("Men 18+", make_needs(), False),                     # unknown gender: keep it
    ("Women", make_needs(gender="male"), True),
    ("Youth ages 11–17", make_needs(age=30), True),
    ("Youth ages 11–17", make_needs(household="youth"), False),
    ("Adults 18+", make_needs(age=16), True),
    ("Adults without minor children", make_needs(household="family_with_children"), True),
    ("Families", make_needs(household="single_adult"), True),
    ("Families", make_needs(household="family_with_children"), False),
])
def test_conflicts(label, needs, expected):
    assert conflicts(label, needs) is expected


# --- Endpoint ---

def test_pet_owner_skips_no_pet_shelters_and_sees_pet_friendly_first(make_user, client_for, fake_ai, shelters):
    fake_ai(make_needs(has_pet=True, pet_description="small dog", gender="male"))
    client = client_for(make_user("seeker@example.com"))

    data = post(client, lat=SCU[0], lon=SCU[1]).get_json()

    names = [m["name"] for m in data["matches"]]
    assert "Near No Pets" not in names                    # pets_allowed=False is filtered out
    assert names[0] == "Far Pets OK"                      # known pet-friendly ranks first
    assert names == ["Far Pets OK", "Mid Unknown"]
    assert data["reply"].startswith("Buscando")
    assert data["labels"]["hold_bed"] == "Reservar cama"
    assert data["used_location"] is True


def test_no_location_still_works_and_full_beds_hidden(make_user, client_for, fake_ai, shelters):
    fake_ai(make_needs(gender="female"))
    client = client_for(make_user("seeker@example.com"))

    data = post(client).get_json()

    assert data["used_location"] is False
    assert all(m["distance_km"] is None for m in data["matches"])
    # "Far Pets OK" only has Men 18+ open (Women 18+ is full), so a woman doesn't see it.
    assert "Far Pets OK" not in [m["name"] for m in data["matches"]]


def test_distance_uses_city_centre_when_shelter_has_no_position(make_user, client_for, fake_ai, shelters):
    fake_ai(make_needs())
    client = client_for(make_user("seeker@example.com"))

    data = post(client, lat=SCU[0], lon=SCU[1]).get_json()

    by_name = {m["name"]: m for m in data["matches"]}
    assert by_name["Mid Unknown"]["distance_is_approx"] is True
    assert by_name["Near No Pets"]["distance_is_approx"] is False
    assert data["matches"][0]["name"] == "Near No Pets"  # closest first


def test_hold_buttons_only_for_seekers(make_user, client_for, fake_ai, shelters):
    fake_ai()
    staff = client_for(make_user("staff@example.com", role=Role.SHELTER_STAFF, shelter_id=shelters["near"]))
    assert post(staff).get_json()["can_hold"] is False

    seeker = client_for(make_user("seeker@example.com"))
    assert post(seeker).get_json()["can_hold"] is True


def test_bad_coordinates_are_ignored(make_user, client_for, fake_ai, shelters):
    fake_ai()
    client = client_for(make_user("seeker@example.com"))
    data = post(client, lat="abc", lon=999).get_json()
    assert data["used_location"] is False


def test_location_is_not_sent_to_ai(make_user, client_for, fake_ai, shelters):
    sent = fake_ai()
    client = client_for(make_user("seeker@example.com"))
    post(client, text="need a bed", lat=SCU[0], lon=SCU[1])
    assert sent == ["need a bed"]


@pytest.mark.parametrize("text,status", [("", 400), ("   ", 400), ("x" * 1001, 400)])
def test_rejects_empty_or_huge_text(make_user, client_for, fake_ai, text, status):
    sent = fake_ai()
    client = client_for(make_user("seeker@example.com"))
    assert post(client, text=text).status_code == status
    assert sent == []


def test_ai_failure_returns_friendly_error(make_user, client_for, fake_ai):
    fake_ai(error="The assistant is busy right now.")
    client = client_for(make_user("seeker@example.com"))
    resp = post(client)
    assert resp.status_code == 502
    assert "busy" in resp.get_json()["error"]


def test_missing_api_key_returns_503(app, make_user, client_for, fake_ai):
    sent = fake_ai()
    app.config["ANTHROPIC_API_KEY"] = None
    client = client_for(make_user("seeker@example.com"))
    assert post(client).status_code == 503
    assert sent == []


def test_user_hourly_limit(app, make_user, client_for, fake_ai):
    sent = fake_ai()
    limit = app.config["INTAKE_USER_HOURLY_LIMIT"]
    client = client_for(make_user("seeker@example.com"))
    codes = [post(client).status_code for _ in range(limit + 1)]
    assert codes[-1] == 429
    assert set(codes[:-1]) == {200}
    assert len(sent) == limit  # the blocked request never reached the API


def test_limit_survives_cleared_cookies(app, make_user, client_for, fake_ai):
    """Counts live in the database, so a fresh session doesn't reset them."""
    fake_ai()
    user = make_user("seeker@example.com")
    for _ in range(app.config["INTAKE_USER_HOURLY_LIMIT"]):
        assert post(client_for(user)).status_code == 200
    assert post(client_for(user)).status_code == 429  # brand-new client, same user


def test_user_daily_limit(app, make_user, client_for, fake_ai):
    fake_ai()
    user = make_user("seeker@example.com")
    _add_old_calls(app, user, app.config["INTAKE_USER_DAILY_LIMIT"], hours_ago=3)
    assert post(client_for(user)).status_code == 429


def test_site_daily_limit_applies_across_accounts(app, make_user, client_for, fake_ai):
    sent = fake_ai()
    app.config["INTAKE_SITE_DAILY_LIMIT"] = 3
    for i in range(3):
        assert post(client_for(make_user(f"s{i}@example.com"))).status_code == 200
    assert post(client_for(make_user("new@example.com"))).status_code == 429
    assert len(sent) == 3


def test_old_calls_dont_count(app, make_user, client_for, fake_ai):
    fake_ai()
    user = make_user("seeker@example.com")
    _add_old_calls(app, user, app.config["INTAKE_USER_DAILY_LIMIT"] + 5, hours_ago=25)
    assert post(client_for(user)).status_code == 200


def test_failed_ai_call_still_counts(app, make_user, client_for, fake_ai):
    fake_ai(error="boom")
    user = make_user("seeker@example.com")
    for _ in range(app.config["INTAKE_USER_HOURLY_LIMIT"]):
        assert post(client_for(user)).status_code == 502
    assert post(client_for(user)).status_code == 429


def test_request_text_is_not_stored(app, make_user, client_for, fake_ai):
    fake_ai()
    user = make_user("seeker@example.com")
    post(client_for(user), text="secret details here")
    with app.app_context():
        calls = db.session.scalars(db.select(IntakeCall)).all()
        assert len(calls) == 1 and calls[0].user_id == user
        assert set(IntakeCall.__table__.columns.keys()) == {"id", "user_id", "created_at"}


def _add_old_calls(app, user_id, n, hours_ago):
    when = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    with app.app_context():
        db.session.add_all(IntakeCall(user_id=user_id, created_at=when) for _ in range(n))
        db.session.commit()


def test_requires_login(app, fake_ai):
    sent = fake_ai()
    client = app.test_client()
    assert client.get("/intake/").status_code == 302
    assert post(client).status_code == 302
    assert sent == []


def test_page_renders(make_user, client_for):
    client = client_for(make_user("seeker@example.com"))
    resp = client.get("/intake/")
    assert resp.status_code == 200
    assert b"intake.js" in resp.data
