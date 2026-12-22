"""HTTP boundary for the local simulation."""

import base64
import binascii
import json
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, ValidationError

from .domain import Evidence, RecoveryRequest, recover
from .explanation import explain
from .extraction import ExtractionError, extract_pdf, extract_text
from .live_budget import live_budget
from .pdf_report import generate_report
from .store import Conflict, Store

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "train"
SAMPLES = {
    row["case_id"]: row
    for row in map(
        json.loads, (FIXTURES / "inputs.jsonl").read_text(encoding="utf-8").splitlines()
    )
}
RULES = json.loads((ROOT / "fixtures" / "rules.json").read_text(encoding="utf-8"))
app = FastAPI(title="TravelRescue AI", version="0.1.0")
store = Store(ROOT / "runtime" / "travelrescue.sqlite3")
_auth_failures = deque()
_auth_lock = threading.Lock()


def demo_protected() -> bool:
    return bool(os.environ.get("TRAVELRESCUE_DEMO_PASSWORD", ""))


def public_live_disabled() -> bool:
    return os.environ.get("TRAVELRESCUE_PUBLIC_DEMO") == "1" and not demo_protected()


def demo_auth(request: Request) -> Response | None:
    password = os.environ.get("TRAVELRESCUE_DEMO_PASSWORD", "")
    if not password:
        return None
    if len(password) < 32 or not password.isascii():
        return JSONResponse(
            status_code=503, content={"detail": "Demo access is not configured."}
        )
    now = time.monotonic()
    with _auth_lock:
        while _auth_failures and _auth_failures[0] <= now - 60:
            _auth_failures.popleft()
        if len(_auth_failures) >= 10:
            return JSONResponse(
                status_code=429,
                content={"detail": "Try again shortly."},
                headers={"Retry-After": "60"},
            )
        try:
            scheme, encoded = request.headers.get("authorization", "").split(" ", 1)
            raw = base64.b64decode(encoded, validate=True).decode("utf-8")
            user, supplied = raw.split(":", 1)
            valid = (
                scheme.lower() == "basic"
                and secrets.compare_digest(user.encode(), b"demo")
                and secrets.compare_digest(supplied.encode(), password.encode())
            )
        except (ValueError, UnicodeError, binascii.Error):
            valid = False
        if valid:
            return None
        if request.headers.get("authorization"):
            _auth_failures.append(now)
    return JSONResponse(
        status_code=401,
        content={"detail": "Demo access required."},
        headers={
            "WWW-Authenticate": 'Basic realm="TravelRescue demo", charset="UTF-8"',
            "Cache-Control": "no-store",
        },
    )


class RequestSizeLimit:
    """Reject oversized bodies before FastAPI reads uploaded or chunked content."""

    limit = 6 * 1024 * 1024

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.limit:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": "Request exceeds the 6 MB limit."},
                )
                await response(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


app.add_middleware(RequestSizeLimit)


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Edit(APIModel):
    revision: StrictInt
    request: dict[str, Any]


class Confirm(APIModel):
    revision: StrictInt
    preferred_id: str
    confirmed: StrictBool


class Explain(APIModel):
    revision: StrictInt
    preferred_id: str | None = None
    live: StrictBool = False


class Paste(APIModel):
    text: str
    live: StrictBool = False


class SampleExtraction(APIModel):
    live: StrictBool


@app.middleware("http")
async def local_requests(request: Request, call_next):
    # A Vite dev proxy preserves the browser's Host header by default.
    permitted_hosts = {"127.0.0.1", "localhost", "::1"}
    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").lower()
    if render_host and render_host.endswith(".onrender.com"):
        permitted_hosts.add(render_host)
    if request.url.hostname not in permitted_hosts:
        return JSONResponse(
            status_code=403, content={"detail": "Use the local TravelRescue address."}
        )
    auth_response = demo_auth(request)
    if auth_response is not None:
        return auth_response
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        if (
            origin is not None
            and origin
            not in {
                f"{request.url.scheme}://{request.url.netloc}",
                f"https://{render_host}" if render_host else "",
            }
        ) or (request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-origin updates are disabled."},
            )
    length = request.headers.get("content-length")
    if length is not None and length.isdecimal() and int(length) > 6 * 1024 * 1024:
        return JSONResponse(
            status_code=413, content={"detail": "Request exceeds the 6 MB limit."}
        )
    return await call_next(request)


def trip_request(body):
    try:
        return RecoveryRequest.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            422,
            [
                {"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                for item in exc.errors()
            ],
        ) from None


def draft(identity):
    try:
        return store.read(identity)
    except KeyError:
        raise HTTPException(404, "Trip not found.") from None


def signed_extraction(extractor, data, request_live: bool):
    allowed, warning = live_budget.reserve(request_live)
    result = extractor(data, live=allowed)
    if warning:
        result["warnings"].append(warning)
    return store.sign_extraction(result)


def view(identity, revision, request):
    raw = request.model_dump(mode="json")
    decision = recover(request)
    return {
        "id": identity,
        "revision": revision,
        "request": request.model_dump(mode="json"),
        "decision": decision,
        "guidance": explain(decision, None, raw),
        "revision_history": store.history(identity, revision),
    }


@app.get("/api/samples")
def samples():
    return [
        {"id": k, "event": v["event"]["type"], "budget_inr": v["budget_inr"]}
        for k, v in SAMPLES.items()
    ]


@app.get("/api/samples/{case_id}")
def sample(case_id: str):
    case = SAMPLES.get(case_id)
    if not case:
        raise HTTPException(404, "Unknown sample.")
    extracted = extract_pdf((FIXTURES / case["document"]).read_bytes())
    return {"case": case, "extraction": store.sign_extraction(extracted)}


@app.get("/api/samples/{case_id}/document")
def sample_document(case_id: str):
    case = SAMPLES.get(case_id)
    if not case:
        raise HTTPException(404, "Unknown sample.")
    return FileResponse(FIXTURES / case["document"], media_type="application/pdf")


@app.post("/api/samples/{case_id}/extract")
def extract_sample(case_id: str, body: SampleExtraction):
    case = SAMPLES.get(case_id)
    if not case:
        raise HTTPException(404, "Unknown sample.")
    if body.live and public_live_disabled():
        raise HTTPException(403, "Live extraction is disabled for this public demo.")
    try:
        extracted = signed_extraction(
            extract_pdf, (FIXTURES / case["document"]).read_bytes(), body.live
        )
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"case": case, "extraction": extracted}


@app.get("/api/rules")
def rules():
    return RULES


@app.get("/api/status")
def status():
    return live_budget.status()


@app.post("/api/extract")
def extract_upload(file: UploadFile = File(...), live: str = Form("false")):
    if live not in ("true", "false"):
        raise HTTPException(422, "Live extraction must be explicitly true or false.")
    if live == "true" and public_live_disabled():
        raise HTTPException(403, "Live extraction is disabled for this public demo.")
    try:
        return signed_extraction(
            extract_pdf, file.file.read(5 * 1024 * 1024 + 1), live == "true"
        )
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from None
    finally:
        file.file.close()


@app.post("/api/extract/text")
def extract_paste(body: Paste):
    if body.live and public_live_disabled():
        raise HTTPException(403, "Live extraction is disabled for this public demo.")
    try:
        return signed_extraction(extract_text, body.text, body.live)
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post("/api/trips")
def create_trip(body: dict):
    source = body.pop("source_extraction", None)
    req = trip_request(body)
    if source is not None:
        if not isinstance(source, dict) or source.get("mode") not in (
            "live",
            "offline",
        ):
            raise HTTPException(422, "Invalid source extraction metadata.")
        if "receipt" in source and not store.authentic_extraction(source):
            raise HTTPException(
                422,
                "Source extraction receipt is invalid. Load the confirmation again.",
            )
        original_bookings = source.get("bookings")
        if (
            not isinstance(original_bookings, list)
            or len(original_bookings) > 4
            or any(not isinstance(booking, dict) for booking in original_bookings)
        ):
            raise HTTPException(422, "Invalid source extraction bookings.")
        for booking in req.bookings:
            originals = [
                row for row in original_bookings if row.get("kind") == booking.kind
            ]
            if len(originals) != 1:
                booking.evidence = {}
                continue
            original = originals[0]
            current = booking.model_dump(mode="json")
            citations = original.get("evidence")
            if not isinstance(citations, dict):
                citations = {}
            verified_citations = {}
            for field in ("id", "kind", "route", "start", "end", "paid_inr", "party"):
                old_value = original.get(field)
                new_value = current.get(field)
                if field in ("start", "end") and isinstance(old_value, str):
                    try:
                        old_value = datetime.fromisoformat(old_value)
                        new_value = getattr(booking, field)
                    except ValueError:
                        pass
                if citations.get(field) is not None and old_value == new_value:
                    try:
                        verified_citations[field] = Evidence.model_validate(
                            citations[field]
                        )
                    except ValidationError:
                        verified_citations[field] = None
                else:
                    verified_citations[field] = None
            booking.evidence = verified_citations
    data = req.model_dump(mode="json")
    identity, rev = store.create(data, source)
    return view(identity, rev, req)


@app.get("/api/trips/{identity}")
def get_trip(identity: str):
    rev, body = draft(identity)
    return view(identity, rev, trip_request(body))


@app.put("/api/trips/{identity}")
def edit_trip(identity: str, body: Edit):
    current_revision, old_body = draft(identity)
    if current_revision != body.revision:
        raise HTTPException(409, "This trip has changed. Reload it.")
    old = trip_request(old_body)
    new = trip_request(body.request)
    if old.case.case_id != new.case.case_id:
        raise HTTPException(422, "Create a new trip to change the case.")
    if new.case.event.as_of < old.case.event.as_of:
        raise HTTPException(
            409, "Older disruption update ignored. Use a new replay to reset the clock."
        )
    if (
        new.case.event.as_of == old.case.event.as_of
        and new.case.event != old.case.event
    ):
        raise HTTPException(
            409, "Conflicting update at the same time. Advance the simulated clock."
        )
    for before in old.bookings:
        match = next(
            (booking for booking in new.bookings if booking.kind == before.kind), None
        )
        if match:
            # Keep source evidence only for fields that have retained their original value.
            # Previous revisions preserve citations, even when a field is manually corrected.
            match.evidence = {
                field: citation
                if getattr(before, field, None) == getattr(match, field, None)
                else None
                for field, citation in before.evidence.items()
            }
    data = new.model_dump(mode="json")
    if data == old_body:
        return view(identity, current_revision, new)
    try:
        rev = store.update(identity, body.revision, data)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from None
    return view(identity, rev, new)


@app.post("/api/trips/{identity}/confirm")
def confirm(identity: str, body: Confirm):
    if body.confirmed is not True:
        raise HTTPException(422, "Confirmation is required.")
    rev, raw = draft(identity)
    if rev != body.revision:
        raise HTTPException(409, "Review the latest trip revision before saving.")
    req = trip_request(raw)
    decision = recover(req)
    options = (
        decision["viable"]
        if decision["state"] == "replace"
        else ([decision["keep_plan"]] if decision["state"] == "keep" else [])
    )
    selected = next(
        (option for option in options if option and option["id"] == body.preferred_id),
        None,
    )
    if not selected:
        raise HTTPException(422, "Select a currently feasible option.")
    guidance = explain(decision, selected, raw)
    pending = [
        "Review the simulated plan with the traveller before contacting a supplier."
    ]
    pending.extend(action["text"] for action in guidance["next_actions"])
    snapshot = {
        "trip_id": identity,
        "revision": rev,
        "status": "Preferred plan saved locally",
        "simulation": True,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "request": raw,
        "decision": decision,
        "selected": selected,
        "rules": RULES,
        "pending": pending,
        "guidance": guidance,
    }
    try:
        return store.confirm(identity, rev, snapshot)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/api/trips/{identity}/explain")
def explain_trip(identity: str, body: Explain):
    if body.live and public_live_disabled():
        raise HTTPException(403, "Live explanations are disabled for this public demo.")
    revision, raw = draft(identity)
    if revision != body.revision:
        raise HTTPException(409, "Review the latest trip revision before explaining.")
    request = trip_request(raw)
    decision = recover(request)
    selection = {"id": body.preferred_id} if body.preferred_id else None
    try:
        guidance = explain(decision, selection, raw, live=False)
        allowed, warning = live_budget.reserve(body.live)
        if allowed:
            guidance = explain(decision, selection, raw, live=True)
        if warning:
            guidance["warnings"].append(warning)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if draft(identity)[0] != revision:
        raise HTTPException(409, "The trip changed while generating guidance.")
    return guidance


@app.get("/api/plans")
def list_plans():
    if os.environ.get("TRAVELRESCUE_PUBLIC_DEMO") == "1":
        return []
    return store.list_plans()


@app.get("/api/plans/{identity}/export")
def export(identity: str):
    try:
        return store.export(identity)
    except KeyError:
        raise HTTPException(404, "Saved plan not found.") from None


@app.get("/api/plans/{identity}/pdf")
def export_pdf(identity: str):
    try:
        snapshot = store.export(identity)
    except KeyError:
        raise HTTPException(404, "Saved plan not found.") from None
    return Response(
        generate_report(snapshot),
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=travelrescue-summary.pdf"
        },
    )


DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/")
    def home():
        return FileResponse(DIST / "index.html")
