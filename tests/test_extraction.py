"""Extraction tests exercise provenance, missing fields and offline fallback."""

import copy
import json

import pytest

from backend import extraction

RECEIPT = """FLIGHT / DEMO-1
Hyderabad (HYD) to Delhi (DEL)
From 01 Jan 2027 08:00
Arrival 01 Jan 2027 10:00
Paid INR 6,500 • Party size 1
COACH / DEMO-2
Delhi to Manali
From 01 Jan 2027 13:00
Arrival 02 Jan 2027 00:00
Paid INR 1,800 • Party size 1
HOTEL / DEMO-3
Manali • Pine Lodge
Start 01 Jan 2027 21:00
Until 02 Jan 2027 11:00
Paid INR 4,000 • Party size 1
ACTIVITY / DEMO-4
Manali • Guided walk
Start 02 Jan 2027 09:00
Until 02 Jan 2027 11:00
Paid INR 3,500 • Party size 1"""


def test_offline_extraction_preserves_evidence():
    result = extraction.extract_text(RECEIPT)
    assert result["mode"] == "offline"
    assert not result["questions"]
    assert [booking["kind"] for booking in result["bookings"]] == [
        "Flight",
        "Coach",
        "Hotel",
        "Activity",
    ]
    coach = result["bookings"][1]
    assert coach["paid_inr"] == 1800
    assert coach["end"] == "2027-01-02T00:00+05:30"
    for booking in result["bookings"]:
        for evidence in booking["evidence"].values():
            assert evidence["page"] == 1
            assert evidence["quote"] in RECEIPT


def test_gemini_extraction_still_requires_verified_evidence(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    raw = extraction.extract_text(RECEIPT)["bookings"]
    raw[0]["paid_inr"] = 1
    monkeypatch.setattr(
        extraction,
        "gemini_json",
        lambda *args: (
            {"bookings": raw},
            {"provider": "gemini", "model_version": "test"},
        ),
    )
    result = extraction.extract_text(RECEIPT, live=True)
    assert result["mode"] == "live"
    assert result["bookings"][0]["paid_inr"] is None
    assert result["questions"]
    assert result["model_metadata"]["provider"] == "gemini"


def test_model_layout_whitespace_is_grounded_to_original_citation():
    receipt = RECEIPT.replace("Paid INR 6,500", "Paid   INR 6,500")
    raw = extraction.extract_text(receipt)["bookings"]
    raw[0]["evidence"]["paid_inr"]["quote"] = raw[0]["evidence"]["paid_inr"][
        "quote"
    ].replace("Paid   INR", "Paid INR")
    raw[2]["route"] = raw[2]["route"].replace("•", "-")
    raw[2]["evidence"]["route"]["quote"] = raw[2]["route"]
    checked = extraction._verify(raw, [receipt], "live")
    assert not checked["questions"]
    assert checked["bookings"][0]["evidence"]["paid_inr"]["quote"].startswith(
        "Paid   INR"
    )
    assert checked["bookings"][2]["route"] == "Manali • Pine Lodge"
    assert checked["bookings"][2]["evidence"]["route"]["quote"] == "Manali • Pine Lodge"


def test_opencode_failure_uses_gemini_fallback(monkeypatch):
    import requests

    monkeypatch.setenv("LLM_PROVIDER", "opencode")
    monkeypatch.setenv("OPENCODE_API_KEY", "synthetic-key")
    monkeypatch.setenv("OPENCODE_MODEL", "deepseek-v4.1-flash")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-fallback")
    raw = extraction.extract_text(RECEIPT)["bookings"]

    def fail(*args):
        raise requests.ConnectionError("test")

    monkeypatch.setattr(extraction, "opencode_json", fail)
    monkeypatch.setattr(
        extraction,
        "gemini_json",
        lambda *args: (
            {"bookings": raw},
            {"provider": "gemini", "model": "test-model"},
        ),
    )
    result = extraction.extract_text(RECEIPT, live=True)
    assert result["mode"] == "live"
    assert result["model_metadata"]["provider"] == "gemini"
    assert "opencode" in result["warnings"][0]
    assert not result["questions"]


def test_booking_kind_case_is_normalized_with_source_evidence():
    raw = extraction.extract_text(RECEIPT)["bookings"]
    for item in raw:
        item["kind"] = item["kind"].upper()
    checked = extraction._verify(raw, [RECEIPT], "live")
    assert not checked["questions"]
    assert [item["kind"] for item in checked["bookings"]] == [
        "Flight",
        "Coach",
        "Hotel",
        "Activity",
    ]


def test_missing_critical_fields_need_confirmation():
    result = extraction.extract_text(RECEIPT.replace("Arrival 01 Jan 2027 10:00\n", ""))
    assert result["bookings"][0]["end"] is None
    assert any("confirm end" in question for question in result["questions"])


def test_conflicting_amount_is_not_guessed():
    result = extraction.extract_text(
        RECEIPT.replace("Paid INR 6,500", "Paid INR 6,000\nPaid INR 6,500")
    )
    assert result["bookings"][0]["paid_inr"] is None
    assert result["questions"]


def test_invalid_and_empty_input():
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_pdf(b"not a pdf")
    with pytest.raises(extraction.ExtractionError):
        extraction.extract_text(" \n")


def test_live_model_output_must_cite_correct_booking_and_value(monkeypatch):
    raw = extraction.extract_text(RECEIPT)["bookings"]
    raw = copy.deepcopy(raw)
    # Real text from the wrong confirmation is still not the flight's fare.
    raw[0]["paid_inr"] = raw[1]["paid_inr"]
    raw[0]["evidence"]["paid_inr"] = raw[1]["evidence"]["paid_inr"]
    # An invented time with a valid source quote must be rejected.
    raw[1]["start"] = "2027-01-01T18:00+05:30"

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
                            {
                                "type": "output_text",
                                "text": json.dumps({"bookings": raw}),
                            }
                        ],
                    }
                ],
            }

    def post(url, **kwargs):
        assert kwargs["json"]["text"]["format"]["strict"]
        assert kwargs["json"]["store"] is False
        assert RECEIPT.splitlines()[0] in kwargs["json"]["input"]
        return Response()

    monkeypatch.setenv("OPENAI_API_KEY", "testing-only")
    monkeypatch.setattr(extraction.requests, "post", post)
    result = extraction.extract_text(RECEIPT, live=True)
    assert result["mode"] == "live"
    assert result["questions"]
    assert result["bookings"][0]["paid_inr"] is None
    coach = next(b for b in result["bookings"] if b["kind"] == "Coach")
    assert coach["start"] is None


def test_live_failure_is_explicit(monkeypatch):
    def unavailable(*args, **kwargs):
        raise extraction.requests.Timeout()

    monkeypatch.setenv("OPENAI_API_KEY", "testing-only")
    monkeypatch.setattr(extraction.requests, "post", unavailable)
    result = extraction.extract_text(RECEIPT, live=True)
    assert result["mode"] == "offline"
    assert not result["questions"]
    assert result["warnings"]


@pytest.mark.parametrize(
    "mutated, field",
    [
        ("Paid INR 6,500.50 • Party size 1", "paid_inr"),
        ("Paid INR 6,,500 • Party size 1", "paid_inr"),
        ("Paid INR 6,500 per person • Party size 1", "paid_inr"),
        ("Paid INR 6,500 • Party size 1.5", "party"),
    ],
)
def test_malformed_party_or_per_person_amount_requires_review(mutated, field):
    receipt = RECEIPT.replace("Paid INR 6,500 • Party size 1", mutated)
    assert extraction.extract_text(receipt)["bookings"][0][field] is None


def test_equal_start_and_end_requires_review():
    result = extraction.extract_text(
        RECEIPT.replace("Arrival 01 Jan 2027 10:00", "Arrival 01 Jan 2027 08:00")
    )
    assert result["bookings"][0]["end"] is None
    assert result["questions"]


def test_alternate_timezone_requires_review():
    result = extraction.extract_text(
        RECEIPT.replace("Arrival 01 Jan 2027 10:00", "Arrival 01 Jan 2027 10:00 UTC")
    )
    assert result["bookings"][0]["end"] is None


def test_live_contradictory_receipts_are_reconciled():
    raw = extraction.extract_text(RECEIPT)["bookings"]
    conflict = RECEIPT.replace("Paid INR 6,500", "Paid INR 6,000\nPaid INR 6,500")
    result = extraction._verify(raw, [conflict], "live")
    assert result["bookings"][0]["paid_inr"] is None
    assert result["questions"]


def test_unfamiliar_layout_still_requires_human_review():
    raw = extraction.extract_text(RECEIPT)["bookings"]
    unusual = RECEIPT.replace("FLIGHT / DEMO-1", "FLIGHT ID DEMO-1")
    raw[0]["evidence"]["id"]["quote"] = "FLIGHT ID DEMO-1"
    raw[0]["evidence"]["kind"]["quote"] = "FLIGHT ID DEMO-1"
    result = extraction._verify(raw, [unusual], "live")
    assert any("unfamiliar receipt layout" in q for q in result["questions"])
    assert any("receipt association" in q for q in result["questions"])


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"status": "completed", "output": [None]},
        {"status": "completed", "output": None},
    ],
)
def test_malformed_model_envelope_falls_back(monkeypatch, body):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return body

    monkeypatch.setenv("OPENAI_API_KEY", "testing-only")
    monkeypatch.setattr(extraction.requests, "post", lambda *args, **kwargs: Response())
    result = extraction.extract_text(RECEIPT, live=True)
    assert result["mode"] == "offline"
    assert result["warnings"]


def test_abbreviated_month_pm_cannot_be_misread_as_morning():
    quote = "Start 01 Jan 2027 09:00 PM"
    assert extraction._value_supported("start", "2027-01-01T21:00+05:30", quote)
    assert not extraction._value_supported("start", "2027-01-01T09:00+05:30", quote)


def test_extreme_year_rejected():
    assert extraction._parse_date("9999-12-31T23:59-05:00") is None
    assert extraction._parse_date("0001-01-01T00:00+14:00") is None
