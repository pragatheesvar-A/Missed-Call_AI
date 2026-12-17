"""Deterministic lead qualification: score (0-100), stage and reasons.

Everything in :func:`evaluate` is a pure function of explicit inputs and explicit rules. There is
no AI, randomness, clock or database access in it. The AI conversation engine may *extract facts*
(name, service, location, dates, urgency, intent) but it never decides qualification.

What the score means: how complete and serviceable a request is. It is NOT a prediction that the
customer will buy, and no reason text may say otherwise (a test enforces this).
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from app.db.models import Business, BusinessSettings, Conversation, Customer, Lead
from app.domain import CLOSED_LEAD_STATUSES, Stage
from app.services.ai.schemas import REQUIRED_FIELDS

RULES_VERSION = "1.0"
QUALIFIED_MIN_SCORE = 70
URGENT_LEVELS = ("high", "emergency")

Outcome = Literal["qualified", "unqualified", "in_progress"]

DISCLAIMER = (
    "The score measures how complete and serviceable a request is. It does not predict whether "
    "the customer will buy."
)

# --------------------------------------------------------------------------------------------
# scoring table (weights sum to 100)
# --------------------------------------------------------------------------------------------

WEIGHTS: dict[str, int] = {
    "phone_valid": 10,
    "customer_name": 5,
    "service_identified": 15,
    "service_offered": 5,
    "location_provided": 10,
    "service_area_match": 10,
    "preferred_date": 10,
    "preferred_time": 10,
    "urgency": 5,
    "customer_intent": 15,
    "customer_replied": 5,
}
LABELS: dict[str, str] = {
    "phone_valid": "Valid phone number",
    "customer_name": "Customer name",
    "service_identified": "Service identified",
    "service_offered": "Service matches what the business offers",
    "location_provided": "Location provided",
    "service_area_match": "Location within the service area",
    "preferred_date": "Preferred date",
    "preferred_time": "Preferred time",
    "urgency": "Time-sensitive request",
    "customer_intent": "Customer intent",
    "customer_replied": "Customer replied",
}
INTENT_POINTS: dict[str, int] = {
    "book_visit": 15,
    "ask_price": 8,
    "ask_info": 5,
    "complaint": 0,
    "other": 0,
    "unclear": 0,
}
INTENT_TEXT: dict[str, str] = {
    "book_visit": "wants a visit",
    "ask_price": "is asking about price",
    "ask_info": "is asking for information",
    "complaint": "is making a complaint",
    "other": "message is about something else",
    "unclear": "not yet clear",
}

_E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")

# words that say nothing about *which* service or place is meant
_GENERIC_SERVICE = frozenset(
    "repair repairs service services servicing installation install installing fix fixing maintenance "
    "problem problems issue issues work need needs please new old not the and for my is are with "
    "unit home house".split()
)
_GENERIC_PLACE = frozenset(
    "layout nagar road street main cross block sector phase flat apartment apartments apt building "
    "near area city colony extension stage floor the and of in at opposite behind next".split()
)
_SERVICE_LEXICON: dict[str, frozenset[str]] = {
    "ac_service": frozenset(
        "ac aircon air conditioner conditioning cooling cooler compressor gas refill split window "
        "inverter thermostat filter coil duct hvac chiller".split()
    ),
    "plumbing": frozenset(
        "tap pipe leak leaking drain drainage toilet flush sink basin water geyser tank plumber "
        "plumbing bathroom shower faucet sewer".split()
    ),
    "electrical": frozenset(
        "wiring wire switch socket fan light lights mcb fuse circuit electric electrical "
        "electrician meter bulb board".split()
    ),
    "appliance_repair": frozenset(
        "washing machine fridge refrigerator microwave oven dishwasher dryer washer tv television "
        "mixer appliance freezer cooktop chimney".split()
    ),
}


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def _tokens(text: str, generic: frozenset[str]) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {_stem(w) for w in words if len(w) >= 2 and w not in generic}


def service_vocabulary(industry: str, configured: list[str]) -> set[str]:
    """Words that identify a service this business offers: its configured services if it has any,
    otherwise the industry's standard vocabulary."""
    if configured:
        vocab: set[str] = set()
        for name in configured:
            vocab |= _tokens(name, _GENERIC_SERVICE)
        return vocab
    return {_stem(w) for w in _SERVICE_LEXICON.get(industry, frozenset())}


def service_matches(service: str, industry: str, configured: list[str]) -> bool | None:
    """True/False, or None when the business has nothing to compare against."""
    vocab = service_vocabulary(industry, configured)
    if not vocab:
        return None
    return bool(_tokens(service, _GENERIC_SERVICE) & vocab)


def area_matches(location: str, service_area: str) -> bool:
    return bool(_tokens(location, _GENERIC_PLACE) & _tokens(service_area, _GENERIC_PLACE))


# --------------------------------------------------------------------------------------------
# inputs and outputs
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class QualificationInput:
    phone: str
    opted_out: bool
    customer_name: str | None
    service: str | None
    location: str | None
    preferred_date: date | None
    preferred_time: str | None
    urgency: str | None
    intent: str | None
    status: str  # workflow status of the lead
    needs_human: bool
    handoff_reason: str | None
    customer_replied: bool
    industry: str
    configured_services: tuple[str, ...] = ()
    service_area: str | None = None


@dataclass(frozen=True)
class Reason:
    code: str
    kind: Literal["stage", "blocker", "met", "partial", "unmet", "not_applicable", "missing"]
    text: str
    points: int = 0
    max: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "kind": self.kind,
            "text": self.text,
            "points": self.points,
            "max": self.max,
        }


@dataclass(frozen=True)
class QualificationResult:
    score: int
    stage: Stage
    outcome: Outcome
    reasons: list[Reason] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    rules_version: str = RULES_VERSION

    def reasons_json(self) -> list[dict[str, Any]]:
        return [r.as_dict() for r in self.reasons]


# --------------------------------------------------------------------------------------------
# the rules
# --------------------------------------------------------------------------------------------


def _factor(
    code: str, earned: int, detail: str, *, applicable: bool = True
) -> tuple[Reason, int, int]:
    """Returns (reason, points earned, points that were on offer)."""
    maximum = WEIGHTS[code]
    if not applicable:
        return Reason(code, "not_applicable", f"{LABELS[code]}: {detail}", 0, 0), 0, 0
    kind: Literal["met", "partial", "unmet"] = (
        "met" if earned == maximum else "partial" if earned > 0 else "unmet"
    )
    return Reason(code, kind, f"{LABELS[code]}: {detail}", earned, maximum), earned, maximum


def evaluate(data: QualificationInput) -> QualificationResult:
    factors: list[tuple[Reason, int, int]] = []

    def add(code: str, earned: int, detail: str, *, applicable: bool = True) -> None:
        factors.append(_factor(code, earned, detail, applicable=applicable))

    # -- blockers: the only things that make a lead UNQUALIFIED ---------------------------------
    blockers: list[str] = []
    phone_ok = bool(_E164.match(data.phone or ""))
    if not phone_ok:
        blockers.append("The phone number is not valid.")
    if data.opted_out:
        blockers.append("The customer has opted out of messages.")
    if data.intent == "not_interested":
        blockers.append("The customer said they no longer want the service.")

    # -- factors ---------------------------------------------------------------------------------
    add(
        "phone_valid",
        WEIGHTS["phone_valid"] if phone_ok else 0,
        "yes" if phone_ok else "invalid format",
    )
    add(
        "customer_name",
        WEIGHTS["customer_name"] if data.customer_name else 0,
        data.customer_name or "not provided yet",
    )
    add(
        "service_identified",
        WEIGHTS["service_identified"] if data.service else 0,
        data.service or "not provided yet",
    )

    if data.service:
        match = service_matches(data.service, data.industry, list(data.configured_services))
        if match is None:
            add(
                "service_offered",
                0,
                "the business has no service list to compare with",
                applicable=False,
            )
        elif match:
            add("service_offered", WEIGHTS["service_offered"], "matches a listed service")
        else:
            add(
                "service_offered",
                0,
                "could not be matched to a listed service; the team will confirm",
            )
    else:
        vocab = service_vocabulary(data.industry, list(data.configured_services))
        add("service_offered", 0, "no service given yet", applicable=bool(vocab))

    add(
        "location_provided",
        WEIGHTS["location_provided"] if data.location else 0,
        data.location or "not provided yet",
    )
    if not data.service_area:
        add("service_area_match", 0, "the business has not set a service area", applicable=False)
    elif not data.location:
        add("service_area_match", 0, "no location given yet")
    elif area_matches(data.location, data.service_area):
        add("service_area_match", WEIGHTS["service_area_match"], "matches the service area")
    else:
        add(
            "service_area_match",
            0,
            "could not be matched to the service area; the team will confirm",
        )

    add(
        "preferred_date",
        WEIGHTS["preferred_date"] if data.preferred_date else 0,
        data.preferred_date.isoformat() if data.preferred_date else "not provided yet",
    )
    add(
        "preferred_time",
        WEIGHTS["preferred_time"] if data.preferred_time else 0,
        data.preferred_time or "not provided yet",
    )
    urgent = data.urgency in URGENT_LEVELS
    add(
        "urgency",
        WEIGHTS["urgency"] if urgent else 0,
        f"marked {data.urgency}" if urgent else "not flagged as urgent",
    )
    intent = data.intent or "unclear"
    add(
        "customer_intent",
        INTENT_POINTS.get(intent, 0),
        f"customer {INTENT_TEXT.get(intent, 'not yet clear')}"
        if intent != "not_interested"
        else "customer said they no longer want the service",
    )
    add(
        "customer_replied",
        WEIGHTS["customer_replied"] if data.customer_replied else 0,
        "yes" if data.customer_replied else "no reply yet",
    )

    earned = sum(f[1] for f in factors)
    on_offer = sum(f[2] for f in factors)
    # Factors that cannot apply to this business are left out of both sides, so an owner who has
    # not configured a service area is not penalised for it.
    score = round(100 * earned / on_offer) if on_offer else 0
    score = max(0, min(100, score))

    known = {
        "customer_name": data.customer_name,
        "service_requested": data.service,
        "location": data.location,
        "preferred_date": data.preferred_date,
        "preferred_time": data.preferred_time,
    }
    missing = [name for name in REQUIRED_FIELDS if not known[name]]

    if blockers:
        outcome: Outcome = "unqualified"
    elif not missing and score >= QUALIFIED_MIN_SCORE:
        outcome = "qualified"
    else:
        outcome = "in_progress"

    stage = _stage(data, outcome)
    reasons: list[Reason] = [_stage_reason(stage, data, outcome, score, missing, blockers)]
    reasons += [Reason("blocker", "blocker", text) for text in blockers]
    if missing and outcome != "unqualified":
        reasons.append(
            Reason(
                "missing_details",
                "missing",
                "Still needed: " + ", ".join(m.replace("_", " ") for m in missing),
            )
        )
    reasons += [f[0] for f in factors]
    return QualificationResult(
        score=score,
        stage=stage,
        outcome=outcome,
        reasons=reasons,
        missing=missing,
        blockers=blockers,
    )


def _stage(data: QualificationInput, outcome: Outcome) -> Stage:
    """Priority order: closed > booked > urgent > needs a person > booking requested >
    unqualified > qualified > contacted > new."""
    if data.status in CLOSED_LEAD_STATUSES:
        return "CLOSED"
    if data.status == "booked":
        return "BOOKED"
    if outcome != "unqualified" and data.urgency in URGENT_LEVELS:
        return "URGENT"
    if data.needs_human:
        return "NEEDS_HUMAN"
    if outcome == "qualified" and data.intent == "book_visit":
        return "BOOKING_REQUESTED"
    if outcome == "unqualified":
        return "UNQUALIFIED"
    if outcome == "qualified":
        return "QUALIFIED"
    if data.status in ("contacted", "engaged", "qualified"):
        return "CONTACTED"
    return "NEW"


def _stage_reason(
    stage: Stage,
    data: QualificationInput,
    outcome: Outcome,
    score: int,
    missing: list[str],
    blockers: list[str],
) -> Reason:
    text = {
        "NEW": "No contact has been made with this customer yet.",
        "CONTACTED": (
            "The customer has been contacted; "
            + (
                f"{len(missing)} of 5 visit details are still missing."
                if missing
                else "the details are on file."
            )
        ),
        "QUALIFIED": (
            f"All 5 visit details are on file and the score is {score}/100 (minimum {QUALIFIED_MIN_SCORE})."
        ),
        "BOOKING_REQUESTED": (
            "The customer asked for a visit and all 5 details are on file. Waiting for the team to "
            "schedule it; no appointment exists yet."
        ),
        "URGENT": f"The request is marked {data.urgency}, so it is shown first.",
        "NEEDS_HUMAN": "The assistant asked for a person to take over"
        + (f" ({data.handoff_reason})." if data.handoff_reason else "."),
        "UNQUALIFIED": "This lead cannot proceed: " + " ".join(blockers),
        "BOOKED": "An appointment has been booked.",
        "CLOSED": f"The lead is closed ({data.status}).",
    }[stage]
    return Reason(f"stage_{stage.lower()}", "stage", text)


def describe_rules() -> dict[str, Any]:
    """The rule table, for showing owners exactly how scores are produced."""
    return {
        "version": RULES_VERSION,
        "disclaimer": DISCLAIMER,
        "qualified_min_score": QUALIFIED_MIN_SCORE,
        "required_details": list(REQUIRED_FIELDS),
        "factors": [{"code": c, "label": LABELS[c], "points": w} for c, w in WEIGHTS.items()],
        "intent_points": INTENT_POINTS,
        "blockers": [
            "Invalid phone number",
            "Customer opted out of messages",
            "Customer said they no longer want the service",
        ],
        "stage_priority": [
            "CLOSED",
            "BOOKED",
            "URGENT",
            "NEEDS_HUMAN",
            "BOOKING_REQUESTED",
            "UNQUALIFIED",
            "QUALIFIED",
            "CONTACTED",
            "NEW",
        ],
        "notes": [
            "Factors that cannot apply to a business (e.g. no service area set) are left out of the score.",
            "Service and area matching lower the score when they cannot be confirmed, but never "
            "disqualify a lead on their own.",
        ],
    }


# --------------------------------------------------------------------------------------------
# persistence helpers (still deterministic; only read/write ORM attributes)
# --------------------------------------------------------------------------------------------


def build_input(
    lead: Lead,
    customer: Customer,
    conversation: Conversation | None,
    *,
    customer_replied: bool,
    business: Business,
    settings: BusinessSettings | None,
) -> QualificationInput:
    configured = tuple(
        str(s.get("name", "")).strip()
        for s in (settings.services if settings else [])
        if str(s.get("name", "")).strip()
    )
    return QualificationInput(
        phone=customer.phone,
        opted_out=customer.opted_out_at is not None,
        customer_name=lead.customer_name,
        service=lead.service_type,
        location=lead.location,
        preferred_date=lead.preferred_date,
        preferred_time=lead.preferred_time,
        urgency=lead.urgency,
        intent=lead.customer_intent,
        status=lead.status,
        needs_human=bool(conversation and conversation.needs_human),
        handoff_reason=conversation.handoff_reason if conversation else None,
        customer_replied=customer_replied,
        industry=business.industry,
        configured_services=configured,
        service_area=(settings.service_area or "").strip() or None if settings else None,
    )


def apply_result(lead: Lead, result: QualificationResult, *, sync_status: bool) -> dict[str, Any]:
    """Store the result on the lead. Returns what changed (for logs / API responses).

    ``sync_status`` lets the rules move the workflow status between engaged and qualified. It is
    used for automated flows (missed call, AI turns); an owner's manual status edit is respected.
    """
    changes: dict[str, Any] = {}
    if lead.qualification_score != result.score:
        changes["qualification_score"] = result.score
    if lead.qualification_state != result.stage:
        changes["qualification_state"] = result.stage
    lead.qualification_score = result.score
    lead.qualification_state = result.stage
    lead.qualification_reasons = result.reasons_json()
    lead.qualification_rules_version = result.rules_version
    lead.qualification_evaluated_at = datetime.now(UTC)
    lead.qualification_status = {
        "qualified": "qualified",
        "unqualified": "disqualified",
        "in_progress": "pending",
    }[result.outcome]

    if sync_status:
        if result.outcome == "qualified" and lead.status in ("new", "contacted", "engaged"):
            lead.status = "qualified"
            lead.qualified_at = lead.qualified_at or datetime.now(UTC)
            changes["lead_status"] = "qualified"
        elif result.outcome != "qualified" and lead.status == "qualified":
            lead.status = "engaged"
            lead.qualified_at = None
            changes["lead_status"] = "engaged"
    return changes
