"""Seeded scenario mutation checks using a development receipt.

This exercises the decision contract independently of fixture answer files.
"""

from __future__ import annotations

import argparse
import copy
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from backend.domain import RecoveryRequest, recover
from backend.extraction import extract_pdf

ROOT = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))
DAY = datetime(2027, 1, 1, tzinfo=IST)


def at(minutes: int) -> str:
    return (DAY + timedelta(minutes=minutes)).isoformat(timespec="minutes")


def base_request() -> dict:
    directory = ROOT / "fixtures" / "train"
    case = json.loads(
        (directory / "inputs.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    extraction = extract_pdf((directory / case["document"]).read_bytes())
    return {"case": case, "bookings": extraction["bookings"]}


def mutated(base: dict, rng: random.Random) -> dict:
    request = copy.deepcopy(base)
    case = request["case"]
    clock = rng.randrange(360, 1441)
    event_type = rng.choice(["arrival_update"] * 8 + ["cancelled"])
    arrival = rng.choice([None, rng.randrange(481, 2161), 720, 721])
    case["event"].update(
        as_of=at(clock),
        type=event_type,
        new_arrival=at(arrival)
        if arrival is not None and event_type != "cancelled"
        else None,
    )
    case["budget_inr"] = rng.randrange(0, 6001)
    case["policy"] = rng.choice(["D1", "D1", None, "UNKNOWN"])
    case["hold_until"] = at(rng.randrange(1260, 2101))
    case["refund_cutoff"] = at(rng.randrange(420, 781))
    party = rng.randrange(1, 7)
    for booking in request["bookings"]:
        booking["party"] = party
    quotes = []
    for index in range(rng.randrange(0, 9)):
        departure = rng.randrange(600, 2161)
        quotes.append(
            {
                "id": f"FZ-{index}",
                "mode": "Coach",
                "origin": rng.choice(["Delhi"] * 5 + ["Hyderabad"]),
                "destination": rng.choice(["Manali"] * 5 + ["Chandigarh"]),
                "departure": at(departure),
                "arrival": at(departure + rng.randrange(360, 1081)),
                "cash_inr": rng.randrange(0, 7001),
                "seats": rng.randrange(0, 9),
                "expires": at(clock + rng.randrange(-60, 121)),
            }
        )
    case["quotes"] = quotes
    return request


def verify_invariants(raw: dict) -> str:
    request = RecoveryRequest.model_validate(raw)
    case = request.case
    event = case.event
    bookings = {booking.kind: booking for booking in request.bookings}
    result = recover(request)
    assert recover(request) == result
    assert result["total_prepaid_inr"] == sum(
        booking.paid_inr for booking in bookings.values()
    )

    if event.type == "cancelled":
        expected_state = "cancelled"
        feasible = []
    elif event.new_arrival is None:
        expected_state = "clarify"
        feasible = []
    else:
        ready = max(event.new_arrival + timedelta(hours=1), event.as_of)
        feasible = [
            quote
            for quote in case.quotes
            if quote.origin == "Delhi"
            and quote.destination == "Manali"
            and quote.departure >= ready
            and quote.seats >= bookings["Flight"].party
            and quote.expires > event.as_of
            and quote.cash_inr <= case.budget_inr
        ]
        if bookings["Coach"].start >= ready:
            expected_state = "keep"
            feasible = []
        else:
            expected_state = "replace" if feasible else "escalate"
    assert result["state"] == expected_state
    assert {plan["id"] for plan in result["viable"]} == {quote.id for quote in feasible}
    if case.policy != "D1":
        expected_policy = "unknown"
    elif event.type == "cancelled":
        expected_policy = "separate_review"
    elif event.new_arrival is None:
        expected_policy = "unknown"
    elif event.new_arrival - bookings["Flight"].end >= timedelta(hours=6):
        expected_policy = "review"
    else:
        expected_policy = "below_threshold"
    assert result["policy_check"] == expected_policy

    if expected_state == "keep":
        assert result["keep_plan"]["cash_inr"] == 0
        assert (
            datetime.fromisoformat(result["keep_plan"]["departure"])
            == bookings["Coach"].start
        )
        assert (
            datetime.fromisoformat(result["keep_plan"]["arr"]) == bookings["Coach"].end
        )
    else:
        assert result["keep_plan"] is None

    if feasible:
        fastest = min(quote.arrival for quote in feasible)
        lookup = {quote.id: quote for quote in feasible}
        for plan in result["viable"]:
            quote = lookup[plan["id"]]
            assert plan["cash_inr"] == quote.cash_inr
            assert plan["seats"] == quote.seats
            assert plan["origin"] == quote.origin
            assert plan["destination"] == quote.destination
            assert datetime.fromisoformat(plan["departure"]) == quote.departure
            assert datetime.fromisoformat(plan["arr"]) == quote.arrival
            assert datetime.fromisoformat(plan["expires"]) == quote.expires
            assert (
                plan["score"]
                == (
                    quote.cash_inr * 3600
                    + 400 * int((quote.arrival - fastest).total_seconds())
                )
                / 3600
            )
        assert (
            result["rank"]["cheapest"]
            == min(feasible, key=lambda q: (q.cash_inr, q.arrival, q.id)).id
        )
        assert (
            result["rank"]["fastest"]
            == min(feasible, key=lambda q: (q.arrival, q.id)).id
        )
        assert (
            result["rank"]["balanced"]
            == min(
                feasible,
                key=lambda q: (
                    q.cash_inr * 3600 + 400 * (q.arrival - fastest).total_seconds(),
                    q.arrival,
                    q.id,
                ),
            ).id
        )
    else:
        assert not result["rank"]

    for plan in result["viable"] + (
        [result["keep_plan"]] if result["keep_plan"] else []
    ):
        arrival = datetime.fromisoformat(plan["arr"])
        hotel_risk = arrival + timedelta(minutes=30) > case.hold_until
        activity_risk = arrival + timedelta(minutes=90) > bookings["Activity"].start
        assert plan["hotel_contact"] == hotel_risk
        assert plan["activity_at_risk"] == activity_risk
        exposure = bookings["Coach"].paid_inr if expected_state == "replace" else 0
        if hotel_risk:
            exposure += bookings["Hotel"].paid_inr
        if activity_risk:
            exposure += bookings["Activity"].paid_inr
        assert plan["total_at_risk_inr"] == exposure

    possible_refund = (
        expected_state in ("replace", "escalate")
        and event.new_arrival is not None
        and event.as_of < case.refund_cutoff
        and bookings["Flight"].end + timedelta(hours=1)
        <= bookings["Coach"].start
        < event.new_arrival + timedelta(hours=1)
    )
    assert result["potential_refund_inr"] == (
        bookings["Coach"].paid_inr // 2 if possible_refund else None
    )

    reordered = copy.deepcopy(raw)
    reordered["case"]["quotes"].reverse()
    reverse_result = recover(RecoveryRequest.model_validate(reordered))
    assert reverse_result["rank"] == result["rank"]
    assert {item["id"] for item in reverse_result["viable"]} == {
        item["id"] for item in result["viable"]
    }
    return expected_state


def run(iterations: int, seed: int) -> dict:
    rng = random.Random(seed)
    base = base_request()
    counts: dict[str, int] = {}
    start = perf_counter()
    for index in range(iterations):
        scenario = mutated(base, rng)
        try:
            state = verify_invariants(scenario)
        except AssertionError as exc:
            raise AssertionError(
                f"Seed {seed}, scenario {index}: {json.dumps(scenario)}"
            ) from exc
        counts[state] = counts.get(state, 0) + 1
    return {
        "seed": seed,
        "iterations": iterations,
        "state_counts": counts,
        "elapsed_seconds": round(perf_counter() - start, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=20261221)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("At least one iteration is required.")
    print(json.dumps(run(args.iterations, args.seed), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
