"""Match extracted needs against shelters with open beds. Plain Python, no AI.

Eligibility is read from the bed group label (e.g. "Men 18+", "Women",
"Families") and the shelter's "serves" text. We only rule a bed out on a clear
conflict; anything unclear stays in the list so staff can decide.
"""
import math
import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import selectinload

from app.models import Shelter

# Rough city centres, used when a shelter has no exact map position yet.
CITY_CENTRES = {
    "san jose": (37.3382, -121.8863),
    "santa clara": (37.3541, -121.9552),
    "sunnyvale": (37.3688, -122.0363),
    "mountain view": (37.3861, -122.0839),
    "palo alto": (37.4419, -122.1430),
    "milpitas": (37.4323, -121.8996),
    "cupertino": (37.3230, -122.0322),
    "campbell": (37.2872, -121.9500),
    "gilroy": (37.0058, -121.5683),
    "morgan hill": (37.1305, -121.6544),
}

MAX_RESULTS = 5


@dataclass
class BedOption:
    bed_type_id: int
    label: str
    available: int


@dataclass
class Match:
    shelter: Shelter
    beds: list[BedOption]
    distance_km: Optional[float] = None
    distance_is_approx: bool = False
    reasons: list[str] = field(default_factory=list)

    @property
    def open_beds(self):
        return sum(b.available for b in self.beds)


def distance_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometres (haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def shelter_position(shelter):
    """(lat, lon, is_approx) or None if we can't place the shelter at all."""
    if shelter.latitude is not None and shelter.longitude is not None:
        return shelter.latitude, shelter.longitude, False
    centre = CITY_CENTRES.get((shelter.city or "").strip().lower())
    if centre:
        return centre[0], centre[1], True
    return None


def _words(text):
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def _is_minor(needs):
    if needs.age is not None:
        return needs.age < 18
    return needs.household == "youth"


def _is_adult(needs):
    if needs.age is not None:
        return needs.age >= 18
    return needs.household in ("single_adult", "couple", "family_with_children")


def conflicts(text, needs):
    """True if a label like 'Men 18+' clearly rules this person out."""
    w = _words(text)
    lowered = (text or "").lower()

    serves_men = bool(w & {"men", "male", "males", "man"})
    serves_women = bool(w & {"women", "female", "females", "woman"})
    if serves_men and not serves_women and needs.gender == "female":
        return True
    if serves_women and not serves_men and needs.gender == "male":
        return True

    youth_only = bool(w & {"youth", "teen", "teens", "minors"}) or bool(re.search(r"\b1[0-7]\s*[–-]\s*1[0-7]\b", lowered))
    if youth_only and _is_adult(needs):
        return True
    adults_only = "18+" in lowered or "adults" in w or "adult" in w
    if adults_only and not youth_only and _is_minor(needs):
        return True

    if needs.household == "family_with_children":
        if "without minor children" in lowered or "without children" in lowered:
            return True
        if (serves_men or serves_women) and not (w & {"family", "families", "children"}):
            return True
    if needs.household == "single_adult" and (w & {"families", "family"}) and not (w & {"single", "singles", "adults"}):
        return True
    return False


def find_matches(needs, lat=None, lon=None):
    """Shelters with open beds this person is eligible for, best first."""
    shelters = Shelter.query.options(selectinload(Shelter.bed_types)).all()
    have_location = lat is not None and lon is not None
    matches = []

    for s in shelters:
        if needs.has_pet and s.pets_allowed is False:
            continue
        if conflicts(s.serves, needs):
            continue
        beds = [
            BedOption(b.id, b.label, b.available)
            for b in sorted(s.bed_types, key=lambda b: b.label.lower())
            if b.available > 0 and not conflicts(b.label, needs)
        ]
        if not beds:
            continue

        m = Match(shelter=s, beds=beds)
        if have_location:
            pos = shelter_position(s)
            if pos:
                m.distance_km = round(distance_km(lat, lon, pos[0], pos[1]), 1)
                m.distance_is_approx = pos[2]
        if needs.has_pet:
            m.reasons.append("pets_welcome" if s.pets_allowed else "pets_unknown")
        matches.append(m)

    def sort_key(m):
        pet_rank = 0 if (not needs.has_pet or m.shelter.pets_allowed) else 1
        dist = m.distance_km if m.distance_km is not None else float("inf")
        return (pet_rank, dist, -m.open_beds, m.shelter.name)

    matches.sort(key=sort_key)
    return matches[:MAX_RESULTS]
