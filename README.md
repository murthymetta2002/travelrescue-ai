# TravelRescue AI

A local, offline-capable hackathon prototype for recovering separately booked travel after flight disruption. Built for the Flarre AI Innovation Challenge 2026.

The included fictional scenarios cover Hyderabad–Delhi–Manali for one travelling party. The app reads booking receipts, computes replacement feasibility, compares the lowest cost, earliest arrival and balanced choices, identifies prepaid exposure, and saves a reviewed local recovery plan.

## Run locally

Requirements are Python 3.13 (3.11+ should work), Node 22+ and npm. In PowerShell from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The browser and backend use the same origin. The app is intended for local demonstration and stores confirmed plans in `runtime/travelrescue.sqlite3`.

For live AI extraction, copy `.env.example` to a local `.env`. The primary configuration uses `LLM_PROVIDER=opencode`, `OPENCODE_API_KEY`, `OPENCODE_PLAN=go` and the exclusively approved `OPENCODE_MODEL=deepseek-v4.1-flash`. The Gemini fallback uses `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-3.5-flash-lite`. Select **Extract sample with AI** or enable live extraction when importing. The interface labels the provider that actually returned the result. Optional AI-assisted summaries use the same provider chain. The server defaults to 40 user-triggered live operations per process. Gemini can make up to three bounded attempts for transient server errors. If both providers fail, deterministic offline parsing and explanations are available. See [OpenCode Go API](https://opencode.ai/docs/console/go/) and [Gemini model documentation](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite).

For frontend development, leave the backend running on port 8000 and run `npm.cmd --prefix frontend run dev`. Open the URL Vite reports.

## Demonstration

1. Load T01 and verify its four receipts. Calculate with the original ₹5,000 budget and 17:00 revised arrival. The original coach is unreachable.
2. Compare the three offers. The express coach is the balanced choice with ₹1,800 new spending and ₹5,800 prepaid exposure. The possible ₹900 coach refund is shown separately.
3. Select the express coach and save it. Download the dated PDF recovery summary or JSON evidence export.
4. Change the budget to ₹1,000 and calculate again. There is no feasible replacement and the budget shortfall is ₹200.
5. Change the arrival to 12:00, advance the simulation clock by one minute and calculate again. The original coach is exactly reachable with the transfer buffer.
6. Replay a cancellation or missing ETA. The app requests clarification or inbound assistance and presents the appropriate pending risks.

Imported receipts with different details open a custom scenario. Enter a matching disruption, deadlines and optional manually supplied replacement quotes. Scanned or unreadable documents can be entered manually.

## Architecture

```mermaid
flowchart TD
  R[PDF or paste] --> E[Receipt extraction]
  E --> V[Editable verified bookings]
  Q[Synthetic event and quotes] --> D[Deterministic recovery engine]
  V --> D
  C[Versioned rules] --> D
  D --> I[Feasible choices and evidence]
  I --> H[Traveller confirmation]
  H --> S[(SQLite plan snapshot)]
  S --> X[JSON evidence export]
```

| Path | Responsibility |
| --- | --- |
| `backend/domain.py` | Typed booking, case and quote contracts plus deterministic recovery |
| `backend/extraction.py` | Local text PDF parser, optional pretrained LLM extraction, source evidence checks |
| `backend/llm.py` | Provider configuration and Gemini structured-output transport |
| `backend/explanation.py` | Deadline-aware actions, provider drafts and optional constrained AI explanations |
| `backend/api.py` | Local HTTP API, trip revisions, confirmation and export |
| `backend/store.py` | Atomic SQLite revisions and confirmed snapshots |
| `backend/pdf_report.py` | Printable support handoff from the immutable plan |
| `frontend/src/` | React interface with editable scenario, verification, comparison and handoff |
| `fixtures/train/` | Eighteen fictional receipt scenarios available to the runtime |
| `evaluation/` | Separate extraction and end-to-end development evaluation against the source ZIP |
| `tests/` | Edge-case regressions and API integration tests |

The application explicitly separates possible refunds, prepaid exposure and new cash. Travel feasibility uses exact inclusive/exclusive deadline rules and whole-party prices. Policy terms are fictional and require human review. No external booking, claim, payment or provider communication occurs.

## Verification

```powershell
python -m pytest -q
python -m ruff check backend evaluation tests
python -m ruff format --check backend evaluation tests
npm.cmd --prefix frontend run build
python -m evaluation.e2e_eval --archive "$env:USERPROFILE\Downloads\TravelRescue_AI_Data.zip" --output runtime/development_evaluation.json
python -m evaluation.stress --iterations 50000
```

The evaluator collects predictions before opening answer files. The runtime contains no answer keys, test cases or policy documents beyond the fictional rules. Development evaluation supports training and validation splits. The held-out test split remains reserved for the final frozen model/prompt evaluation. Offline scores must not be described as live model accuracy.

When live development validation is complete, the separate final evaluation command is:

```powershell
python -m evaluation.holdout --archive "$env:USERPROFILE\Downloads\TravelRescue_AI_Data.zip" --freeze-and-run-once
```

It verifies live extraction on a development receipt, records the model and file hashes, writes held-out predictions before scoring, and reports the required quality thresholds. It creates a one-run marker in the ignored `evaluation/private/heldout/` directory.

### Development results

The offline receipt parser matched 504/504 extraction fields on the 18 training cases and 168/168 on the six validation cases. All 24 end-to-end decisions matched their synthetic reference state, feasible offers, ranking, policy check, refund and follow-up flags. A seeded mutation run checked 50,000 cases across all five recovery states and confirmed feasibility, ranking, time boundaries, exposure and deterministic results. The automated unit and integration suite also covers concurrent edits, idempotent confirmation, provenance tampering, invalid input, controlled model fallback and export history.

Browser verification covered T01 recovery and saved-plan retrieval, the no-option budget case, corrected arrival at the exact connection boundary, cancellation, missing arrival and a 390px responsive viewport.

The isolated 95-minute API and SQLite soak test passed 94 cycles, 1,692 trip replays and 1,410 confirmed-plan checks, including repeated confirmation, cancellation updates, stale confirmation rejection and unchanged historical exports. It exercised the local in-process API with synthetic inputs and no network/model calls.

These results describe fictional development scenarios and offline parsing. Actual travel or insurance outcomes remain unmeasured.

### Gemini live integration status

The Gemini authorization key worked with the official API and an initial T01 call returned all four bookings with evidence and no questions. A live Gemini-assisted explanation of the T01 balanced plan also succeeded. A 24-case development run returned live results for four cases (110/112 exact fields on those live cases), with 20 offline fallbacks. The provider returned recurring HTTP 503 responses during follow-up troubleshooting. After adding bounded retries and reinforcing the evidence prompt, a six-case validation retry returned two live cases (53/56 exact fields) and four offline fallbacks caused by HTTP 503. The offline parser continued to handle the supplied receipts. The app deliberately leaves unsupported fields open for review.

The Gemini results are stored at `runtime/gemini_development_evaluation.json` and `runtime/gemini_validation_retry.json`. These incomplete runs must not be reported as full Gemini model accuracy. The provider remains configured as the live fallback.

### OpenCode Go final evaluation

The approved model `deepseek-v4.1-flash` passed the T01 live extraction and explanation smoke test. The final six-case validation run achieved **168/168 exact extraction fields** and **6/6 exact recovery decisions**, with all six results coming from the OpenCode Go primary model.

The one-time frozen held-out evaluation passed **336/336 exact extraction fields** and **12/12 exact decisions**. All 12 state, policy-review, potential-refund, ranking and viable-option comparisons matched the synthetic reference answers. All 12 predictions were live from the approved primary provider and plan, with Gemini and offline fallback excluded from the score. All predefined quality targets passed. The complete report is at `evaluation/private/heldout/report.json` and the frozen file manifest is stored alongside it.

The local automated suite contains 83 passing tests. These measurements concern the supplied synthetic dataset, so wider real-world accuracy requires separate evaluation.

### Public demo on Render

The included `render.yaml` and `Dockerfile` deploy the frontend and Python API together as a Render Docker web service. Connect this repository to Render, create a Blueprint from it, and deploy; Render supplies the public service URL. The free service can spin down and its filesystem is temporary, so saved plans can disappear after a restart. Use synthetic data only: this prototype does not provide private accounts or production-grade data isolation.

Public demo mode disables paid live AI calls unless a long `TRAVELRESCUE_DEMO_PASSWORD` is configured. When configured, the entire service requires HTTP Basic authentication over HTTPS (username `demo`); use a randomly generated ASCII password of at least 32 characters and share it only with demo participants. Set `LLM_PROVIDER=opencode`, `OPENCODE_API_KEY`, and `GEMINI_API_KEY` as Render environment variables to enable the approved DeepSeek model and Gemini fallback. Live requests are opt-in and limited per server process by `TRAVELRESCUE_LIVE_REQUEST_LIMIT`; the counter resets on restart, so set provider-side spending limits too. Authentication throttling is also process-local. This shared password is a demo access gate, not individual accounts or production-grade isolation. The shared saved-plan listing remains disabled. If the API cannot be reached, the browser loads the bundled T01 offline replay; its confirmed plan exists only in the current browser session unless exported.

See [MVP_PLAN.md](MVP_PLAN.md) for project decisions, the Flarre proposal requirements, scope and evaluation targets.
