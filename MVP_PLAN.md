# TravelRescue AI | Flarre Innovation Challenge 2026

**Implementation update (21 December 2026)** — The primary live provider is OpenCode Go, restricted to the explicitly approved `deepseek-v4.1-flash` model. Google Gemini remains the live fallback using `gemini-3.5-flash-lite`. Both credentials are stored locally. The deterministic recovery architecture below remains applicable. [OpenCode Go API](https://opencode.ai/docs/console/go/) and [Gemini model documentation](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite).

**Measured MVP status** — The final DeepSeek validation run returned 168/168 exact fields and 6/6 exact decisions. The frozen held-out run returned 336/336 exact fields and 12/12 exact decisions using the primary model only. All proposed quality thresholds passed. The app retains Gemini and offline fallbacks for normal use.

**Product decision** — Build a traveller-facing recovery planner with a support-agent handoff. The central question is “Can I still make tomorrow’s walk, and what must I do now to keep my room?” One party, four independent bookings, Hyderabad → Delhi → Manali. All inventory, events and policy terms are fictional.

## 1. Proposal first

The Flarre hackathon PDF (pages 2–3) welcomes everyday problems and sets the proposal deadline at **22 December 2026, 5 PM**. The time zone is unspecified. Plan for 3 PM IST as an internal target. Shortlist results are due 25 December, with L1 interviews and pitches on 4 January 2027. The campus keynote highlights insurance workflows, deterministic rules and auditability. Use those themes to explain the design. The route, technical stack and pass thresholds come from the TravelRescue project brief.

### Suggested form response for question 8

When a flight is delayed, travellers who booked each part of their journey separately must work out which reservations they can still use. A passenger flying from Hyderabad to Delhi may miss the coach to Manali, reach the hotel after its room hold expires and still have time for a prepaid morning walk. Choosing the cheapest replacement without checking these deadlines could put the hotel payment at risk. Meanwhile, a deadline to request a coach refund may pass before the flight even lands.

TravelRescue AI will read the booking confirmations, ask the traveller to resolve unclear details and calculate what remains reachable within the party’s budget. It will show the next deadline, compare replacement options and separate new spending from prepaid amounts at risk. The traveller can review a hotel message and export a summary with the evidence needed for support or insurance review. We will test the workflow on synthetic trips and compare it with manual planning.

### Submission checklist

- Prepare one compact proposal PDF with the problem, one worked example, architecture diagram, planned evaluation, expected benefits and roadmap. Suggested length is three pages. Label simulations and unmeasured benefits clearly.
- The [official form](https://forms.cloud.microsoft/r/eZWV5Mu2U0) asks for supporting documents by email to hiring@Flarre.ai before the deadline. Keep all attachments together at or below 20 MB. Suggested subject is “[Full name as on Aadhaar] — [Full college name] — TravelRescue AI”. Include no ID document, credentials or answer keys.
- Complete questions 1–7 with the participant’s details, paste at least 100 words in question 8 and accurately indicate email status in question 9. Retain email and form receipts. A working demo is a pitch goal. The form does not request a deployed URL.

## 2. What the traveller sees

1. **Review trip.** Open a labelled sample or supply a text PDF or pasted confirmations. Show four chronological cards with editable fields and clickable page, label and excerpt. Require resolution of missing or contradictory critical facts. Preserve originals alongside corrections.
2. **Replay disruption.** Show the simulated clock, original and updated arrival, party budget and first broken connection. Keep dates visible across midnight. Show upcoming deadlines in order, including expiring offers and the refund cutoff.
3. **Compare.** Lead with the next action. Show eligible plans side by side on desktop and stacked on mobile. Give each winner its badges, total party fare, departure, destination arrival, hotel arrival, activity readiness and conditions. Expand “Why excluded?” for all failed checks. Never communicate status through colour alone.
4. **Protect and hand off.** Preview a choice, inspect exposure and draft a provider message. Recheck eligibility before “Save preferred plan”. Show “Saved locally · No ticket issued”. Export dated JSON with source references, edits, rules, assumptions, costs, pending actions and evidence. Add a print stylesheet for PDF if time permits. No external messages, payments, claims or reservations.

### The three-minute pitch

Use T01 on 1 January 2027 at 07:30 IST. A 17:00 landing plus 60 minutes misses the 13:00 coach. All three quotes expire at 07:50. A possible ₹900 coach refund requires a request before 10:00. The party has ₹5,000 available.

| Choice | Leaves 1 Jan | Arrives 2 Jan | New spend | Hotel arrival vs 03:30 hold | Ready for 09:00 walk |
|---|---|---|---:|---|---|
| Q1 cheapest | 19:00 | 07:00 | ₹1,200 | 07:30, ask hotel | 08:30 |
| Q2 balanced | 18:30 | 05:00 | ₹1,800 | 05:30, ask hotel | 06:30 |
| Q3 fastest | 18:00 | 03:00 | ₹4,500 | 03:30, on time | 04:30 |

Show why Q2 scores 2,600 points against Q1’s 2,800 and Q3’s 4,500. **Q3 costs ₹2,700 more than Q2 and reaches the hotel exactly at the hold deadline.** Q2 leaves ₹1,800 coach fare and ₹4,000 room payment exposed until the relevant issues are resolved. Ask the hotel for written confirmation before paying. Preserve the receipt and request actual delay evidence under fictional D1.

Then change one fact at a time, resetting between examples. Correct the landing to 12:00 and keep the original coach at zero new cost. Lower the original scenario’s budget to ₹1,000 and show a ₹200 shortfall with no selectable plan. Record a simulated written hotel extension to 05:30 and show only Q2’s hotel risk clearing within that plan. End with the saved summary and pending tasks.

## 3. Technical decisions

| Component | Proposed design | Why |
|---|---|---|
| Interface | React, TypeScript, Vite | One responsive timeline and comparison view. Keep business logic server-side. |
| API | FastAPI, Pydantic, pypdf, Python datetime and tzdata | Validate structured data and preserve page-level evidence. |
| Model | Google Gemini 3.5 Flash-Lite, structured output | Extract inconsistent layouts and draft concise explanations. No training or vector database. |
| Decision engine | Pure Python functions, versioned rules.json and explicit case inputs | Repeatable tests, offline recalculation and transparent reasons. |
| Storage | Read-only local samples, in-memory drafts, local SQLite for explicitly saved plans | Single-user, resettable demo with version history. Discard raw uploads after parsing. |
| Delivery | Serve built frontend and API from one local process on loopback | Rehearse without Wi-Fi. Bundle assets locally. Defer public hosting and user accounts. |

### Keys and costs

Only live model calls need **GEMINI_API_KEY** for the selected provider. Create a dedicated [API project key](https://aistudio.google.com/apikey) with access to the chosen model. Keep it in a backend environment variable or ignored local .env file. Use a placeholder in .env.example. Keep credentials out of browser code, exports, logs and slides.

Use LLM_PROVIDER=gemini and GEMINI_MODEL=gemini-3.5-flash-lite. Verify model access with one training receipt before freezing. At the [published paid-tier model rates](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite), an illustrative 100 calls averaging 3,000 input and 1,000 output tokens each cost about $0.34 before retries. Free tier availability depends on the project. Log actual usage and cap calls in the app. See [API setup](https://aistudio.google.com/docs/api-key) and [structured output guidance](https://aistudio.google.com/docs/structured-output).

No keys for flights, coaches, hotels, maps, insurance, OCR, email, payments or hosting. Offline replay uses reviewed extractions from training PDFs plus fresh rule calculations and text templates. Label this mode visibly. New offline documents need manual verification and entry when extraction is unavailable.

### Data flow and interfaces

    Receipt → local text per page → model extraction → evidence checks → editable trip
    Verified trip + event + simulated clock + quotes + rules → Python recovery engine
    Decision + reasons + evidence → timeline, comparison and optional language assistance
    Traveller confirmation → revalidation → local snapshot → JSON handoff

- **POST /extract** accepts a bounded text PDF or paste. Return ID, kind, route, start, end, party and paid INR per booking, each with source span or null. Treat text as untrusted input. Give the model no tools. Verify quoted evidence against the page, validate dates, amounts, party consistency and route order. Ask for missing values. Reject scanned or corrupt files with a paste/manual option.
- **POST /recover** takes verified trip, event, current scenario and edits. Sample inputs supply budget, policy, hold, refund deadline and quotes. For custom receipts require matching scenario inputs or manual details, never infer offers from a PDF. Return state, readiness, exclusions, winners, deadlines, risks, policy and calculation trace.
- **POST /explain** optionally turns approved facts into short explanations or provider drafts. Bind amounts, IDs and dates through server-filled placeholders. Reject unsupported claims or references and use templates on failure. Render results immediately without waiting for prose. Limit calls to one retry on transient failure, with a short timeout. Edits always recompute locally on the backend.
- **POST /plans** requires explicit confirmation and current revision. Recompute before saving. Any edit or newer event invalidates the previous preview. **GET /plans/{id}/export** reads the confirmed snapshot. Provide a reset control. Record rule version, model snapshot, simulated and actual export times, source and confirmation status.

## 4. Deterministic recovery contract

1. Parse timezone-aware IST timestamps and whole-party INR. Use event.as_of as the simulation clock. Match the flight ID, ignore older events, deduplicate identical events and ask about conflicting updates at the same time. Keep original scheduled arrival for delay calculations.
2. Cancellation gives **cancelled** and suppresses Delhi inventory until inbound travel is resolved. Missing ETA gives **clarify**. On a valid update, Delhi readiness equals ETA plus 60 minutes. If ready at or before coach departure, **keep** and reassess downstream bookings using original coach arrival.
3. Otherwise require Delhi → Manali, reachable origin and departure, enough seats, expiry strictly after the simulated clock and fare within budget. **Replace** if any qualify, otherwise **escalate**. Show a shortfall only for otherwise valid offers. Request refreshed quotes when expired. Never invent a route or raise the budget.
4. Minimise fare, arrival and balanced score separately. Balanced score equals fare plus ₹400 per hour behind the fastest feasible arrival. Compare using integer seconds scaled by 3,600 to avoid rounding. Break ties by earlier arrival then lexical ID. Merge duplicate winners.
5. For each arrival, H1 flags hotel arrival after the hold (+30 minutes). A1 flags activity readiness after its start (+90 minutes from destination). Equality passes. Keep uncertain risks pending without an arrival. Preserve original evidence when recording a new confirmed hold.
6. Separate new cash, each exposed prepaid booking and potential recoveries. B1 applies only to replace or escalate strictly before cutoff. Return floor(coach paid / 2), otherwise null. Never subtract it from cash required.
7. D1 with a known delay of at least 360 minutes yields review, shorter delays below_threshold, cancellation separate_review. Missing or ambiguous policy or unknown delay yields unknown. Show clause, receipt and missing carrier confirmation. Leave benefit amounts blank.

## 5. Solo implementation schedule

| Dates | Work | Exit check |
|---|---|---|
| 21–22 Dec | Prepare proposal, diagram and form response. Review and submit both channels. | Submission evidence retained. |
| 23–24 Dec | Isolate fixtures, run integrity check, implement typed engine and boundary tests. | T01 and edited variants reproduce the arithmetic offline. |
| 25–26 Dec | Build timeline, controls, quote comparisons and exclusion reasons. | Every state can be demonstrated without an API key. |
| 27–28 Dec | Add PDF/paste, model extraction, evidence links, corrections and fallback. | A new training receipt works end to end, including a failed model call. |
| 29–30 Dec | Add policy evidence, draft messages, revision checks, local save and JSON export. | Stale choices cannot be saved. No action leaves the app. |
| 31 Dec–1 Jan | Tune on validation, run manual comparison and browser tests. | Record errors, freeze model, prompt, rules, code and dependencies. |
| 2 Jan | Run held-out cases once, score saved predictions, document limitations. | Preserve case-level misses and denominators. |
| 3–4 Jan | Rehearse pitch, offline run and surprise edits. Prepare backup recording. | Demo works after a fresh start without network. |

If time slips, cut PDF styling, public deployment and conversational follow-ups first. Preserve provenance, feasibility checks, human confirmation, JSON and offline replay.

## 6. Evidence for judges

The ZIP contains 36 case inputs, 36 matching PDFs and 108 quotes across 18 training, 6 validation and 12 test cases. Keep answers.jsonl outside app directories, prompts, caches and deployment. Use the supplied verifier only for fixture consistency. Build offline examples from independently read receipts. Tune with training and validation only. Score raw model output before human edits. Save all test predictions before joining references by case and quote ID. Count failures and missing fields.

| Flarre criterion | Evidence to prepare |
|---|---|
| Problem and business relevance | Show how the refund clock can run out before landing. Identify who bears each prepaid risk. |
| Innovation and creativity | Change a single fact and trace the consequences through four independently booked services. |
| Practicality, scalability and impact | Compare manual and assisted reviews on six development scenarios. Alternate order across reviewers, use identical inputs, record time to valid plan or escalation, missed deadlines, and spend for comparable feasible choices. Report sample size, medians and limitations. |
| AI utilisation | Show original text, extracted value, correction and deterministic result. Target at least 320/336 exact normalised fields and 11/12 correct states. |
| User experience | Ask a reviewer to identify the next deadline, cost and unresolved action. Test keyboard and mobile layouts, corrections, no-result recovery and offline reset. |

Additional project targets are exact eligible sets, winning IDs, party prices, refunds, hotel and activity flags, 12/12 policy states, zero infeasible recommendations, invented confirmations or guaranteed payouts. Test exact minute boundaries, overnight dates, duplicate events, wrong routes, insufficient seats, expiry equality, ties and missing policy. These are targets, not measured results.

After the pitch, pilot with an assistance desk. Validate a second route and unseen layouts, add licensed supplier feeds with timestamps and versioned policy terms, then evaluate access controls, retention and human review before handling real traveller data. One synthetic route cannot establish real-world savings or coverage.
