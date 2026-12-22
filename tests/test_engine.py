import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.domain import RecoveryRequest, recover


@pytest.fixture
def sample():
    path = Path(__file__).resolve().parents[1] / "fixtures" / "train" / "inputs.jsonl"
    case = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    bookings = [
        ["Flight", "Hyderabad (HYD) to Delhi (DEL)", "01T08:00", "01T10:00", 6500],
        ["Coach", "Delhi to Manali", "01T13:00", "02T00:00", 1800],
        ["Hotel", "Manali • Pine Lodge", "01T21:00", "02T11:00", 4000],
        ["Activity", "Manali • Guided walk", "02T09:00", "02T11:00", 3500],
    ]
    return {
        "case": case,
        "bookings": [
            {
                "id": f"T01-{index}",
                "kind": kind,
                "route": route,
                "party": 1,
                "start": f"2027-01-{start}+05:30",
                "end": f"2027-01-{end}+05:30",
                "paid_inr": paid,
            }
            for index, (kind, route, start, end, paid) in enumerate(bookings, 1)
        ],
    }


def run(sample):
    return recover(RecoveryRequest.model_validate(sample))


def test_worked_example(sample):
    result = run(sample)
    assert result["state"] == "replace"
    assert result["rank"] == {
        "cheapest": "T01-Q1",
        "balanced": "T01-Q2",
        "fastest": "T01-Q3",
    }
    assert result["total_prepaid_inr"] == 15800
    assert result["potential_refund_inr"] == 900
    options = {q["id"]: q for q in result["viable"]}
    assert options["T01-Q2"]["score"] == 2600
    assert options["T01-Q2"]["cash_inr"] == 1800
    assert options["T01-Q2"]["total_at_risk_inr"] == 5800
    assert not options["T01-Q3"]["hotel_contact"]


def test_exact_original_connection(sample):
    sample["case"]["event"]["new_arrival"] = "2027-01-01T12:00+05:30"
    assert run(sample)["state"] == "keep"
    sample["case"]["hold_until"] = "2027-01-02T00:29+05:30"
    assert run(sample)["keep_plan"]["hotel_contact"]
    sample["case"]["event"]["new_arrival"] = "2027-01-01T12:01+05:30"
    assert run(sample)["state"] == "replace"


def test_expiry_cutoff_and_time_past(sample):
    sample["case"]["event"]["as_of"] = "2027-01-01T07:50+05:30"
    assert run(sample)["state"] == "escalate"
    sample["case"]["event"]["as_of"] = "2027-01-01T10:00+05:30"
    assert run(sample)["potential_refund_inr"] is None
    for quote in sample["case"]["quotes"]:
        quote["expires"] = "2027-01-01T21:00+05:30"
    sample["case"]["event"]["as_of"] = "2027-01-01T20:00+05:30"
    assert run(sample)["state"] == "escalate"


def test_cancelled_and_clarify(sample):
    sample["case"]["event"]["new_arrival"] = None
    assert run(sample)["state"] == "clarify"
    sample["case"]["event"]["type"] = "cancelled"
    result = run(sample)
    assert result["state"] == "cancelled"
    assert result["policy_check"] == "separate_review"
    assert result["viable"] == [] and result["rank"] == {}
    assert result["potential_refund_inr"] is None


def test_budget_and_wrong_route(sample):
    sample["case"]["budget_inr"] = 1000
    assert run(sample)["budget_shortfall_inr"] == 200
    sample["case"]["quotes"][0]["origin"] = "Hyderabad"
    assert run(sample)["budget_shortfall_inr"] == 800
    sample["case"]["budget_inr"] = 1800
    result = run(sample)
    assert result["state"] == "replace"
    assert set(result["rank"].values()) == {"T01-Q2"}
    assert "Wrong route" in result["rejected"][0]["reasons"]


def test_rank_tie_and_policy_unknown(sample):
    quote = copy.deepcopy(sample["case"]["quotes"][1])
    quote["id"] = "AA"
    sample["case"]["quotes"].append(quote)
    sample["case"]["budget_inr"] = quote["cash_inr"]
    sample["case"]["policy"] = "Unknown terms"
    result = run(sample)
    assert result["rank"]["fastest"] == "AA"
    assert result["policy_check"] == "unknown"


def test_missed_coach_due_to_clock_not_delay(sample):
    sample["case"]["event"].update(
        new_arrival="2027-01-01T10:00+05:30",
        as_of="2027-01-01T14:00+05:30",
    )
    sample["case"]["refund_cutoff"] = "2027-01-01T15:00+05:30"
    assert run(sample)["potential_refund_inr"] is None


@pytest.mark.parametrize(
    "change",
    [
        lambda x: x["case"]["event"].update(new_arrival="2027-01-01T07:00+05:30"),
        lambda x: x["case"]["event"].update(booking_id="other"),
        lambda x: x["case"]["event"].update(new_arrival="2027-01-01T17:00"),
        lambda x: x["case"]["event"].update(new_arrival=1798810000),
        lambda x: x["case"]["event"].update(type="cancelled"),
        lambda x: x["bookings"][0].update(party=2),
        lambda x: x["bookings"][1].update(id="T01-1"),
        lambda x: x["bookings"][2].update(route="Manalipur Resort"),
        lambda x: x["case"].update(budget_inr=-1),
        lambda x: x["case"].update(budget_inr=10**100),
        lambda x: x["case"].update(hold_until="2027-01-02T12:00+05:30"),
        lambda x: x["case"]["quotes"][0].update(seats=True),
        lambda x: x["case"]["quotes"][1].update(id="T01-Q1"),
    ],
)
def test_invalid_inputs(sample, change):
    change(sample)
    with pytest.raises(ValidationError):
        run(sample)
