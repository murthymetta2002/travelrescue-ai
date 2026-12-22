"""End-to-end requests against isolated persistent storage."""

import copy
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend import api
from backend.live_budget import LiveBudget
from backend.store import Store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "store", Store(tmp_path / "tests.sqlite3"))
    with TestClient(api.app, base_url="http://127.0.0.1:8000") as browser:
        yield browser


def create(client, *, correction=False):
    response = client.get("/api/samples/T01")
    assert response.status_code == 200
    sample = response.json()
    extracted = sample["extraction"]
    bookings = copy.deepcopy(extracted["bookings"])
    if correction:
        bookings[0]["paid_inr"] = 7000
    response = client.post(
        "/api/trips",
        json={
            "case": sample["case"],
            "bookings": bookings,
            "source_extraction": extracted,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def confirm(client, trip, selection="T01-Q2", consent=True):
    return client.post(
        f"/api/trips/{trip['id']}/confirm",
        json={
            "revision": trip["revision"],
            "preferred_id": selection,
            "confirmed": consent,
        },
    )


def test_save_and_export_idempotent(client):
    trip = create(client)
    assert trip["decision"]["state"] == "replace"
    assert confirm(client, trip, consent=False).status_code == 422
    assert confirm(client, trip, consent="true").status_code == 422
    assert confirm(client, trip, selection="impossible").status_code == 422
    saved = confirm(client, trip)
    assert saved.status_code == 200, saved.text
    plan = saved.json()
    assert confirm(client, trip).json() == plan
    assert client.get(f"/api/plans/{plan['plan_id']}/export").json() == plan
    assert plan["selected"]["id"] == "T01-Q2"
    assert any("hotel" in task for task in plan["pending"])
    assert any("refund" in task for task in plan["pending"])
    assert len(plan["revision_history"]) == 1
    assert plan["history_complete"]
    assert plan["source_provenance"] == "server-issued extraction receipt"
    assert "receipt" not in plan["source_extraction"]
    assert plan["guidance"]["provider_drafts"]
    pdf = client.get(f"/api/plans/{plan['plan_id']}/pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    pages = PdfReader(BytesIO(pdf.content)).pages
    text = " ".join(page.extract_text() for page in pages)
    assert "Recovery summary" in text
    assert "INR 1,800" in text
    assert "T01-Q2" in text
    assert "INR 5,800" in text


def test_explain_uses_current_server_decision(client):
    trip = create(client)
    assert trip["guidance"]["mode"] == "offline"
    path = f"/api/trips/{trip['id']}/explain"
    payload = {"revision": trip["revision"], "preferred_id": "T01-Q2", "live": False}
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    guidance = response.json()
    assert guidance["mode"] == "offline"
    assert "1,800" in guidance["summary"]
    assert any(draft["id"] == "hotel" for draft in guidance["provider_drafts"])
    assert (
        client.post(path, json={**payload, "preferred_id": "invalid"}).status_code
        == 422
    )
    assert client.post(path, json={**payload, "revision": 0}).status_code == 409


def test_all_runtime_samples_complete_the_api_workflow(client):
    samples = client.get("/api/samples").json()
    assert len(samples) == 18
    states = set()
    for item in samples:
        sample = client.get(f"/api/samples/{item['id']}").json()
        extraction = sample["extraction"]
        assert not extraction["questions"]
        response = client.post(
            "/api/trips",
            json={
                "case": sample["case"],
                "bookings": extraction["bookings"],
                "source_extraction": extraction,
            },
        )
        assert response.status_code == 200, response.text
        trip = response.json()
        decision = trip["decision"]
        states.add(decision["state"])
        assert trip["guidance"]["summary"]
        if decision["state"] == "replace":
            selected = decision["rank"]["balanced"]
        elif decision["state"] == "keep":
            selected = decision["keep_plan"]["id"]
        else:
            assert confirm(client, trip).status_code == 422
            continue
        assert confirm(client, trip, selection=selected).status_code == 200
    assert states == {"replace", "keep", "escalate", "cancelled"}
    incomplete = client.get("/api/samples/T01").json()
    incomplete["case"]["event"]["new_arrival"] = None
    clarification = client.post(
        "/api/trips",
        json={
            "case": incomplete["case"],
            "bookings": incomplete["extraction"]["bookings"],
            "source_extraction": incomplete["extraction"],
        },
    ).json()
    assert clarification["decision"]["state"] == "clarify"
    assert not clarification["decision"]["viable"]
    assert confirm(client, clarification).status_code == 422


def test_sample_pdf_and_explicit_live_extraction(client, monkeypatch):
    document = client.get("/api/samples/T01/document")
    assert document.status_code == 200
    assert document.content.startswith(b"%PDF")
    assert client.get("/api/samples/test/document").status_code == 404
    original_extract = api.extract_pdf
    requests = []

    def mock_extract(data, *, live=False):
        requests.append(live)
        return original_extract(data)

    monkeypatch.setattr(api, "extract_pdf", mock_extract)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    monkeypatch.setattr(api, "live_budget", LiveBudget(1))
    response = client.post("/api/samples/T01/extract", json={"live": True})
    assert response.status_code == 200
    assert requests == [True]
    assert api.store.authentic_extraction(response.json()["extraction"])
    assert (
        client.post("/api/samples/T01/extract", json={"live": "true"}).status_code
        == 422
    )
    fallback = client.post("/api/samples/T01/extract", json={"live": True}).json()
    assert requests == [True, False]
    assert fallback["extraction"]["warnings"]
    assert client.get("/api/status").json()["remaining_calls"] == 0


def test_edit_revisions_and_source_evidence(client):
    trip = create(client, correction=True)
    request = trip["request"]
    assert request["bookings"][0]["paid_inr"] == 7000
    assert request["bookings"][0]["evidence"]["paid_inr"] is None
    assert request["bookings"][0]["evidence"]["start"] is not None
    path = f"/api/trips/{trip['id']}"
    request["bookings"][2]["paid_inr"] += 100
    update = client.put(path, json={"revision": 1, "request": request})
    assert update.status_code == 200, update.text
    newest = update.json()
    assert newest["revision"] == 2
    assert newest["request"]["bookings"][2]["evidence"]["paid_inr"] is None
    assert client.put(path, json={"revision": 1, "request": request}).status_code == 409
    assert confirm(client, trip).status_code == 409
    repeated = client.put(path, json={"revision": 2, "request": newest["request"]})
    assert repeated.status_code == 200
    assert repeated.json()["revision"] == 2
    snapshot = confirm(client, newest).json()
    assert snapshot["source_extraction"]["bookings"][0]["paid_inr"] == 6500
    assert snapshot["original_request"]["bookings"][0]["paid_inr"] == 7000
    assert snapshot["revision_history"][0]["request"]["bookings"][2]["paid_inr"] == 4000
    assert snapshot["revision_history"][1]["request"]["bookings"][2]["paid_inr"] == 4100


def test_saved_plan_list_across_revisions_and_restart(client, monkeypatch):
    trip = create(client)
    first = confirm(client, trip).json()
    assert confirm(client, trip).json() == first
    request = trip["request"]
    request["case"]["budget_inr"] = 1500
    edited = client.put(
        f"/api/trips/{trip['id']}", json={"revision": 1, "request": request}
    ).json()
    second = confirm(client, edited, selection="T01-Q1").json()
    assert confirm(client, edited, selection="T01-Q1").json() == second
    # Reopening the store simulates an HTTP server restart with the same database.
    monkeypatch.setattr(api, "store", Store(api.store.path))
    assert client.get("/api/plans").json() == [
        {
            "plan_id": second["plan_id"],
            "case_id": "T01",
            "saved_at": second["saved_at"],
            "revision": 2,
            "selected": {"id": "T01-Q1", "mode": "Night coach", "cash_inr": 1200},
        },
        {
            "plan_id": first["plan_id"],
            "case_id": "T01",
            "saved_at": first["saved_at"],
            "revision": 1,
            "selected": {"id": "T01-Q2", "mode": "Express coach", "cash_inr": 1800},
        },
    ]
    assert client.get(f"/api/plans/{first['plan_id']}/export").json() == first


def test_extraction_receipt_persists_and_rejects_tampering(client, monkeypatch):
    sample = client.get("/api/samples/T01").json()
    source = sample["extraction"]
    body = {
        "case": sample["case"],
        "bookings": source["bookings"],
        "source_extraction": source,
    }
    tampered = copy.deepcopy(body)
    tampered["source_extraction"]["bookings"][0]["paid_inr"] += 1
    assert client.post("/api/trips", json=tampered).status_code == 422
    tampered = copy.deepcopy(body)
    tampered["source_extraction"]["receipt"] = "0" * 64
    assert client.post("/api/trips", json=tampered).status_code == 422
    monkeypatch.setattr(api, "store", Store(api.store.path))
    valid = client.post("/api/trips", json=body)
    assert valid.status_code == 200
    legacy = copy.deepcopy(body)
    legacy["source_extraction"].pop("receipt")
    unsigned = client.post("/api/trips", json=legacy)
    assert unsigned.status_code == 200
    assert (
        confirm(client, unsigned.json()).json()["source_provenance"]
        == "client-provided extraction snapshot"
    )


def test_event_conflict_and_expired_quotes(client):
    trip = create(client)
    request = trip["request"]
    path = f"/api/trips/{trip['id']}"
    request["case"]["event"]["new_arrival"] = "2027-01-01T12:00+05:30"
    assert client.put(path, json={"revision": 1, "request": request}).status_code == 409
    request["case"]["event"]["as_of"] = "2027-01-01T07:31+05:30"
    keep = client.put(path, json={"revision": 1, "request": request}).json()
    assert keep["decision"]["state"] == "keep"
    assert confirm(client, keep, selection="T01-2").status_code == 200
    request["case"]["event"]["as_of"] = "2027-01-01T07:50+05:30"
    request["case"]["event"]["new_arrival"] = "2027-01-01T17:00+05:30"
    escalated = client.put(path, json={"revision": 2, "request": request}).json()
    assert escalated["decision"]["state"] == "escalate"
    assert confirm(client, escalated).status_code == 422


def test_origin_and_host_protection(client):
    sample = client.get("/api/samples/T01").json()
    body = {"case": sample["case"], "bookings": sample["extraction"]["bookings"]}
    assert (
        client.post(
            "/api/trips", headers={"Origin": "http://evil.example"}, json=body
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/trips", headers={"Host": "evil.example"}, json=body
        ).status_code
        == 403
    )
    assert (
        client.post("/api/trips", headers={"Origin": "null"}, json=body).status_code
        == 403
    )
    same_origin = {"Origin": "http://127.0.0.1:5173", "Host": "127.0.0.1:5173"}
    assert client.post("/api/trips", headers=same_origin, json=body).status_code == 200


def test_public_demo_host_and_live_calls(client, monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "travelrescue.onrender.com")
    monkeypatch.setenv("TRAVELRESCUE_PUBLIC_DEMO", "1")
    host = {
        "Host": "travelrescue.onrender.com",
        "Origin": "https://travelrescue.onrender.com",
    }
    sample = client.get("/api/samples/T01", headers=host).json()
    body = {"case": sample["case"], "bookings": sample["extraction"]["bookings"]}
    trip = client.post("/api/trips", headers=host, json=body)
    assert trip.status_code == 200
    assert (
        client.post(
            "/api/samples/T01/extract", headers=host, json={"live": True}
        ).status_code
        == 403
    )

    assert (
        client.post(
            "/api/extract/text", headers=host, json={"live": True, "text": "example"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/trips/" + trip.json()["id"] + "/explain",
            headers=host,
            json={"revision": 1, "live": True},
        ).status_code
        == 403
    )
    assert client.get("/api/plans", headers=host).json() == []
    assert (
        client.post(
            "/api/trips",
            headers={
                "Host": "travelrescue.onrender.com",
                "Origin": "https://attacker.example",
            },
            json=body,
        ).status_code
        == 403
    )


def test_protected_demo_requires_auth_and_allows_explicit_live(client, monkeypatch):
    from backend import api

    monkeypatch.setenv("TRAVELRESCUE_PUBLIC_DEMO", "1")
    monkeypatch.setenv("TRAVELRESCUE_DEMO_PASSWORD", "a" * 40)
    api._auth_failures.clear()
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", auth=("demo", "wrong")).status_code == 401
    assert client.get("/api/status", auth=("demo", "a" * 40)).status_code == 200
    seen = []

    def fake_extract(extractor, data, live):
        seen.append(live)
        return {"bookings": [], "warnings": []}

    monkeypatch.setattr(api, "signed_extraction", fake_extract)
    result = client.post(
        "/api/extract/text",
        auth=("demo", "a" * 40),
        json={"text": "synthetic", "live": True},
    )
    assert result.status_code == 200
    assert seen == [True]
    for _ in range(9):
        assert client.get("/api/status", auth=("demo", "wrong")).status_code == 401
    assert client.get("/api/status", auth=("demo", "a" * 40)).status_code == 429
    api._auth_failures.clear()
    monkeypatch.setenv("TRAVELRESCUE_DEMO_PASSWORD", "short")
    assert client.get("/api/status").status_code == 503


def test_upload_and_paste_reject_invalid_inputs(client):
    assert (
        client.post("/api/extract", files={"file": ("x.pdf", b"no PDF")}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/extract/text", json={"text": "hi", "live": "false"}
        ).status_code
        == 422
    )
    assert client.get("/api/trips/unknown").status_code == 404
    assert client.get("/api/plans/unknown/export").status_code == 404


def test_body_size_limit_chunked_and_length(client):
    assert (
        client.post(
            "/api/extract/text", content=b"a" * (6 * 1024 * 1024 + 1)
        ).status_code
        == 413
    )
    chunks = (b"a" * (1024 * 1024) for _ in range(7))
    assert client.post("/api/extract/text", content=chunks).status_code == 413
