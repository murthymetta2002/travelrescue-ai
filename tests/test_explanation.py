import json
from pathlib import Path

import pytest
import requests

from backend import explanation
from backend.domain import RecoveryRequest, recover
from backend.explanation import explain
from backend.extraction import extract_pdf

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scenario():
    folder = ROOT / "fixtures" / "train"
    case = json.loads(
        (folder / "inputs.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    bookings = extract_pdf((folder / case["document"]).read_bytes())["bookings"]
    request = RecoveryRequest.model_validate({"case": case, "bookings": bookings})
    return request.model_dump(mode="json")


def _calculation(request):
    decision = recover(RecoveryRequest.model_validate(request))
    selected = next(
        (
            item
            for item in decision["viable"]
            if item["id"] == decision["rank"]["balanced"]
        ),
        None,
    )
    return decision, selected


def test_selected_plan_has_calculated_costs_and_pending_drafts(scenario):
    decision, selected = _calculation(scenario)
    result = explain(decision, selected, scenario)
    assert result["mode"] == "offline"
    assert "₹1,800" in result["summary"]
    assert "₹5,800" in result["summary"]
    assert "₹900" in result["summary"]
    assert "fictional" in result["summary"].lower()
    assert result["next_actions"][0]["id"] == "quote"
    assert result["next_actions"][1]["id"] == "refund"
    hotel = next(item for item in result["provider_drafts"] if item["id"] == "hotel")
    assert "05:30 IST" in hotel["body"]
    assert "confirm in writing" in hotel["body"]


def test_selected_plan_data_is_resolved_from_canonical_decision(scenario):
    decision, selected = _calculation(scenario)
    forged = {**selected, "cash_inr": 0, "hotel_contact": False}
    assert explain(decision, forged, scenario) == explain(decision, selected, scenario)
    with pytest.raises(ValueError):
        explain(decision, {"id": "unknown"}, scenario)


def test_unselected_replacement_never_assumes_a_plan(scenario):
    decision, _ = _calculation(scenario)
    result = explain(decision, None, scenario)
    assert (
        "review the eligible quotes"
        in " ".join(action["text"] for action in result["next_actions"]).lower()
    )
    assert "hotel" not in [draft["id"] for draft in result["provider_drafts"]]
    assert "new party spending" not in result["summary"].lower()


@pytest.mark.parametrize("state", ("cancelled", "clarify", "keep", "escalate"))
def test_explanation_handles_every_state(scenario, state):
    if state == "cancelled":
        scenario["case"]["event"].update(type="cancelled", new_arrival=None)
    elif state == "clarify":
        scenario["case"]["event"]["new_arrival"] = None
    elif state == "keep":
        scenario["case"]["event"]["new_arrival"] = "2027-01-01T10:00+05:30"
    else:
        scenario["case"]["budget_inr"] = 0
    decision, selected = _calculation(scenario)
    assert decision["state"] == state
    result = explain(decision, selected, scenario)
    assert result["summary"]
    if state == "cancelled":
        assert "alternative inbound journey" in result["next_actions"][0]["text"]
    if state == "keep":
        assert "₹0" in result["summary"]
    if state == "escalate":
        assert "₹1,200" in result["summary"]


def _model_response(choice):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(choice)}
                        ],
                    }
                ],
            }

    return Response()


def test_model_can_select_approved_wording_only(monkeypatch, scenario):
    decision, selected = _calculation(scenario)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    def post(url, **kwargs):
        payload = kwargs["json"]
        assert payload["store"] is False
        assert payload["text"]["format"]["strict"]
        facts = json.loads(payload["input"])["approved_facts"]
        order = ["status"] + list(
            reversed([topic for topic in facts if topic != "status"])
        )
        return _model_response({"style": "reassuring", "order": order})

    monkeypatch.setattr(explanation.requests, "post", post)
    result = explain(decision, selected, scenario, live=True)
    offline = explain(decision, selected, scenario)
    assert result["mode"] == "live"
    assert (
        "On the revised estimate, you would miss the original coach"
        in result["summary"]
    )
    assert "₹1,800" in result["summary"]
    assert result["provider_drafts"] == offline["provider_drafts"]
    assert result["next_actions"] == offline["next_actions"]


def test_gemini_wording_selection_preserves_facts(monkeypatch, scenario):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    decision, selected = _calculation(scenario)

    def choose(config, instructions, input_text, schema, tokens, timeout):
        facts = json.loads(input_text)["approved_facts"]
        return {"style": "concise", "order": list(facts)}, {
            "provider": "gemini",
            "model_version": "test",
        }

    monkeypatch.setattr(explanation, "gemini_json", choose)
    result = explain(decision, selected, scenario, live=True)
    offline = explain(decision, selected, scenario)
    assert result["mode"] == "live"
    assert result["summary"] == offline["summary"]
    assert result["next_actions"] == offline["next_actions"]
    assert result["model_metadata"]["provider"] == "gemini"


def test_opencode_explanation_uses_gemini_only_if_primary_fails(monkeypatch, scenario):
    monkeypatch.setenv("LLM_PROVIDER", "opencode")
    monkeypatch.setenv("OPENCODE_API_KEY", "synthetic-primary")
    monkeypatch.setenv("OPENCODE_MODEL", "deepseek-v4.1-flash")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-fallback")
    decision, selected = _calculation(scenario)

    def fail(*args):
        raise requests.ConnectionError("test")

    def choose(config, instructions, input_text, schema, tokens, timeout):
        facts = json.loads(input_text)["approved_facts"]
        return {"style": "concise", "order": list(facts)}, {"provider": "gemini"}

    monkeypatch.setattr(explanation, "opencode_json", fail)
    monkeypatch.setattr(explanation, "gemini_json", choose)
    result = explain(decision, selected, scenario, live=True)
    assert result["model_metadata"]["provider"] == "gemini"
    assert "opencode" in result["warnings"][0]

    monkeypatch.setattr(explanation, "gemini_json", fail)
    result = explain(decision, selected, scenario, live=True)
    assert result["mode"] == "offline"
    assert result["summary"] == explain(decision, selected, scenario)["summary"]


@pytest.mark.parametrize(
    "choice",
    [
        {"style": "reassuring", "order": ["status"]},
        {"style": "Invent arbitrary refund", "order": ["status"]},
        {"style": "concise", "order": ["status", "status"]},
    ],
)
def test_invalid_model_selection_uses_exact_offline_summary(
    monkeypatch, scenario, choice
):
    decision, selected = _calculation(scenario)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(
        explanation.requests, "post", lambda *a, **k: _model_response(choice)
    )
    result = explain(decision, selected, scenario, live=True)
    assert result["mode"] == "offline"
    assert result["warnings"]
    assert result["summary"] == explain(decision, selected, scenario)["summary"]


def test_rate_limit_and_no_api_key_are_safe(monkeypatch, scenario):
    decision, selected = _calculation(scenario)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")

    class RateLimited:
        def raise_for_status(self):
            raise requests.HTTPError("429")

    monkeypatch.setattr(explanation.requests, "post", lambda *a, **k: RateLimited())
    limited = explain(decision, selected, scenario, live=True)
    monkeypatch.setattr("backend.llm.load_dotenv", lambda: None)
    monkeypatch.delenv("OPENAI_API_KEY")
    no_key = explain(decision, selected, scenario, live=True)
    assert limited == no_key
    assert limited["mode"] == "offline"
    assert limited["warnings"]


def test_late_hotel_action_requires_confirmation_before_new_spending(scenario):
    decision, selected = _calculation(scenario)
    action = next(
        item
        for item in explain(decision, selected, scenario)["next_actions"]
        if item["id"] == "hotel"
    )
    assert "Before committing to or paying for a replacement" in action["text"]
    assert action["deadline"] == scenario["case"]["hold_until"]


def test_passed_provider_deadlines_are_reported_as_passed(scenario):
    scenario["case"]["hold_until"] = "2027-01-01T07:00:00+05:30"
    activity = next(item for item in scenario["bookings"] if item["kind"] == "Activity")
    activity.update(start="2027-01-01T06:00:00+05:30", end="2027-01-01T09:00:00+05:30")
    decision, selected = _calculation(scenario)
    actions = {
        item["id"]: item["text"]
        for item in explain(decision, selected, scenario)["next_actions"]
    }
    assert "hold deadline has passed" in actions["hotel"]
    assert "activity start has passed" in actions["activity"]
