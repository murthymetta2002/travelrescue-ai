"""Typed inputs and deterministic recovery for the single supported itinerary."""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

IST = timezone(timedelta(hours=5, minutes=30))
Money = Annotated[int, Field(strict=True, ge=0, le=1_000_000_000)]
Party = Annotated[int, Field(strict=True, gt=0, le=100_000)]
Text = Annotated[str, Field(min_length=1, max_length=500)]


def aware(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Time must include a timezone offset")
    if value.microsecond or value.second:
        raise ValueError("Times must have minute precision")
    if not 1900 <= value.year <= 2200:
        raise ValueError("Time must be between 1900 and 2200")
    return value.astimezone(IST)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RuleConfig(StrictModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    currency: Literal["INR"]
    timezone: Literal["Asia/Kolkata"]
    transfer_min: Party
    hotel_transfer_min: Party
    activity_buffer_min: Party
    value_of_hour_inr: Money
    terms: dict[str, str]


_RULE_BYTES = (
    Path(__file__).resolve().parents[1] / "fixtures" / "rules.json"
).read_bytes()
RULES = RuleConfig.model_validate_json(_RULE_BYTES)
RULE_VERSION = hashlib.sha256(_RULE_BYTES).hexdigest()


class TimedModel(StrictModel):
    @field_validator(
        "start",
        "end",
        "as_of",
        "new_arrival",
        "departure",
        "arrival",
        "expires",
        "refund_cutoff",
        "hold_until",
        mode="before",
        check_fields=False,
    )
    @classmethod
    def require_explicit_timestamp(cls, value):
        if value is not None and not isinstance(value, (str, datetime)):
            raise ValueError("Provide an explicit timezone-aware timestamp")
        if isinstance(value, str) and "T" not in value:
            raise ValueError("Provide a date and time separated by T")
        return value


class Evidence(StrictModel):
    page: int = Field(ge=1)
    quote: str


class Booking(TimedModel):
    id: Text
    kind: Literal["Flight", "Coach", "Hotel", "Activity"]
    route: Text
    start: datetime
    end: datetime
    paid_inr: Money
    party: Party
    evidence: dict[str, Evidence | None] = Field(default_factory=dict)

    _times = field_validator("start", "end")(aware)

    @model_validator(mode="after")
    def chronological(self):
        if self.end <= self.start:
            raise ValueError("Booking end must be after its start")
        return self


class Event(TimedModel):
    booking_id: Text
    as_of: datetime
    type: Literal["arrival_update", "cancelled"]
    new_arrival: datetime | None = None

    _clock = field_validator("as_of")(aware)

    @field_validator("new_arrival")
    @classmethod
    def validate_arrival(cls, value):
        return aware(value) if value is not None else None

    @model_validator(mode="after")
    def cancellation(self):
        if self.type == "cancelled" and self.new_arrival is not None:
            raise ValueError("A cancelled flight cannot have an arrival time")
        return self


class Quote(TimedModel):
    id: Text
    mode: Text
    origin: Text
    destination: Text
    departure: datetime
    arrival: datetime
    cash_inr: Money
    seats: Money
    expires: datetime

    _times = field_validator("departure", "arrival", "expires")(aware)

    @model_validator(mode="after")
    def chronological(self):
        if self.arrival <= self.departure:
            raise ValueError("Quote arrival must follow departure")
        return self


class CaseInput(TimedModel):
    case_id: Text
    document: str = ""
    refund_cutoff: datetime
    event: Event
    hold_until: datetime
    policy: str | None = None
    budget_inr: Money
    quotes: list[Quote] = Field(max_length=100)

    _times = field_validator("refund_cutoff", "hold_until")(aware)

    @model_validator(mode="after")
    def unique_quotes(self):
        if len({q.id for q in self.quotes}) != len(self.quotes):
            raise ValueError("Duplicate quote IDs")
        return self


class RecoveryRequest(StrictModel):
    case: CaseInput
    bookings: list[Booking] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def verify_trip(self):
        by_kind = {b.kind: b for b in self.bookings}
        if len(by_kind) != 4:
            raise ValueError("Exactly one booking of each kind is required")
        if len({b.id for b in self.bookings}) != 4:
            raise ValueError("Booking IDs must be unique")
        if len({b.party for b in self.bookings}) != 1:
            raise ValueError("Party sizes conflict. Verify booking details")
        if self.case.event.booking_id != by_kind["Flight"].id:
            raise ValueError("Update does not match flight booking")
        flight = by_kind["Flight"]
        eta = self.case.event.new_arrival
        if eta is not None and eta <= flight.start:
            raise ValueError("Revised flight arrival must follow scheduled departure")
        if self.case.hold_until > by_kind["Hotel"].end:
            raise ValueError("Hotel room hold cannot extend beyond checkout")
        routes = {kind: booking.route.casefold() for kind, booking in by_kind.items()}
        if routes["Flight"] not in {
            "hyderabad (hyd) to delhi (del)",
            "hyderabad to delhi",
            "hyd to del",
        }:
            raise ValueError("This prototype supports Hyderabad to Delhi flights only")
        if routes["Coach"] != "delhi to manali":
            raise ValueError("This prototype supports Delhi to Manali coaches only")
        if any(
            not re.fullmatch(r"manali\s*[•|:–-]\s*\S.*", routes[kind])
            for kind in ("Hotel", "Activity")
        ):
            raise ValueError("Hotel and activity must be in Manali")
        return self


def stamp(value: datetime | None) -> str | None:
    return value.isoformat(timespec="minutes") if value is not None else None


def policy_result(case: CaseInput, flight: Booking) -> tuple[str, int | None]:
    event = case.event
    delay = (
        None
        if event.new_arrival is None
        else int((event.new_arrival - flight.end).total_seconds() // 60)
    )
    if case.policy != "D1":
        return "unknown", delay
    if event.type == "cancelled":
        return "separate_review", None
    if delay is None:
        return "unknown", None
    return ("review" if delay >= 360 else "below_threshold"), delay


def followup(arrival: datetime, case: CaseInput, activity: Booking) -> dict:
    hotel_at = arrival + timedelta(minutes=RULES.hotel_transfer_min)
    activity_at = arrival + timedelta(minutes=RULES.activity_buffer_min)
    return {
        "arr": stamp(arrival),
        "hotel_arrival": stamp(hotel_at),
        "activity_ready": stamp(activity_at),
        "hotel_contact": hotel_at > case.hold_until,
        "activity_at_risk": activity_at > activity.start,
    }


def recover(request: RecoveryRequest) -> dict:
    """Compute one recovery result. No I/O, model calls, or current system clock."""
    case = request.case
    flight, coach, hotel, activity = (
        next(b for b in request.bookings if b.kind == kind)
        for kind in ("Flight", "Coach", "Hotel", "Activity")
    )
    event = case.event
    policy, delay = policy_result(case, flight)
    eta = event.new_arrival
    readiness = eta + timedelta(minutes=RULES.transfer_min) if eta is not None else None
    result = {
        "case_id": case.case_id,
        "rules_version": RULE_VERSION,
        "policy_check": policy,
        "delay_minutes": delay,
        "readiness": stamp(readiness),
        "scheduled_arrival": stamp(flight.end),
        "revised_arrival": stamp(eta),
        "clock": stamp(event.as_of),
        "viable": [],
        "rejected": [],
        "rank": {},
        "potential_refund_inr": None,
        "keep_plan": None,
        "budget_shortfall_inr": None,
        "total_prepaid_inr": sum(b.paid_inr for b in request.bookings),
        "risks": [],
        "details": "",
    }
    if event.type == "cancelled":
        state = "cancelled"
        result["details"] = (
            "Inbound flight cancelled. Confirm a new inbound journey before selecting Delhi departures."
        )
    elif readiness is None:
        state = "clarify"
        result["details"] = "Confirm the revised flight arrival."
    elif coach.start >= max(readiness, event.as_of):
        state = "keep"
        result["keep_plan"] = {
            "cash_inr": 0,
            "id": coach.id,
            **followup(coach.end, case, activity),
            "departure": stamp(coach.start),
            "arrival": stamp(coach.end),
            "mode": "Original coach",
        }
        result["details"] = (
            "The original coach remains reachable with the transfer buffer."
        )
    else:
        eligible = []
        budget_only = []
        for quote in case.quotes:
            reasons = []
            if (quote.origin.casefold(), quote.destination.casefold()) != (
                "delhi",
                "manali",
            ):
                reasons.append("Wrong route")
            if quote.departure < max(readiness, event.as_of):
                reasons.append("Departure is unreachable")
            if quote.seats < flight.party:
                reasons.append("Insufficient seats")
            if quote.expires <= event.as_of:
                reasons.append("Quote expired")
            if quote.cash_inr > case.budget_inr:
                if not reasons:
                    budget_only.append(quote.cash_inr - case.budget_inr)
                reasons.append("Over budget")
            if reasons:
                result["rejected"].append({"id": quote.id, "reasons": reasons})
            else:
                eligible.append(quote)
        state = "replace" if eligible else "escalate"
        if eligible:
            fastest = min(q.arrival for q in eligible)

            def score_scaled(q):
                return q.cash_inr * 3600 + RULES.value_of_hour_inr * int(
                    (q.arrival - fastest).total_seconds()
                )

            rank = {
                "cheapest": min(
                    eligible, key=lambda q: (q.cash_inr, q.arrival, q.id)
                ).id,
                "fastest": min(eligible, key=lambda q: (q.arrival, q.id)).id,
                "balanced": min(
                    eligible, key=lambda q: (score_scaled(q), q.arrival, q.id)
                ).id,
            }
            result["rank"] = rank
            for quote in eligible:
                result["viable"].append(
                    {
                        **quote.model_dump(mode="json"),
                        **followup(quote.arrival, case, activity),
                        "score": score_scaled(quote) / 3600,
                        "rank_badges": [
                            name
                            for name, identifier in rank.items()
                            if identifier == quote.id
                        ],
                    }
                )
            result["details"] = (
                "The original coach is unreachable. Compare feasible replacement quotes."
            )
        else:
            if budget_only:
                result["budget_shortfall_inr"] = min(budget_only)
            result["details"] = (
                "No available replacement satisfies all travel constraints. Contact support or revise constraints."
            )
        if (
            event.as_of < case.refund_cutoff
            and flight.end + timedelta(minutes=RULES.transfer_min)
            <= coach.start
            < readiness
        ):
            result["potential_refund_inr"] = coach.paid_inr // 2
    result["state"] = state
    if state in ("replace", "escalate"):
        result["risks"].append(
            {
                "id": coach.id,
                "kind": coach.kind,
                "paid_inr": coach.paid_inr,
                "status": "at_risk",
            }
        )
    elif state in ("cancelled", "clarify"):
        for booking in (flight, coach, hotel, activity):
            result["risks"].append(
                {
                    "id": booking.id,
                    "kind": booking.kind,
                    "paid_inr": booking.paid_inr,
                    "status": "pending",
                }
            )
    if state == "escalate":
        for booking in (hotel, activity):
            result["risks"].append(
                {
                    "id": booking.id,
                    "kind": booking.kind,
                    "paid_inr": booking.paid_inr,
                    "status": "pending",
                }
            )
    for plan in result["viable"] + (
        [result["keep_plan"]] if result["keep_plan"] else []
    ):
        plan["risks"] = [
            {"id": b.id, "kind": b.kind, "paid_inr": b.paid_inr, "status": "at_risk"}
            for b, flagged in (
                (hotel, plan["hotel_contact"]),
                (activity, plan["activity_at_risk"]),
            )
            if flagged
        ]
        plan["total_at_risk_inr"] = sum(
            r["paid_inr"] for r in result["risks"] + plan["risks"]
        )
    return result
