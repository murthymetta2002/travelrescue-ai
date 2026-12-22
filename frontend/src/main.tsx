import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

import type {
  Booking,
  Case,
  Quote,
  Request,
  Trip,
  Extraction,
  Guidance,
  SavedPlan,
  LiveStatus,
} from "./types";
import { api } from "./client";
import { BookingsPanel } from "./BookingsPanel";
import { RecoveryOptions } from "./RecoveryOptions";
import { HandoffPanel } from "./HandoffPanel";
import { ScenarioControls } from "./ScenarioControls";
import { SavedHistory } from "./SavedHistory";
import sample from "./offline-sample.json";
import { recoverOffline } from "./offline";
import { DeadlineStrip } from "./DeadlineStrip";

function App() {
  const [samples, setSamples] = useState<{ id: string }[]>([]);
  const [sampleId, setSampleId] = useState("T01");
  const [req, setReq] = useState<Request | null>(null);
  const [trip, setTrip] = useState<Trip | null>(null);
  const [selection, setSelection] = useState("");
  const [saved, setSaved] = useState<Record<string, unknown> | null>(null);
  const [savedPlans, setSavedPlans] = useState<SavedPlan[]>([]);
  const [liveStatus, setLiveStatus] = useState<LiveStatus | null>(null);
  const [guidance, setGuidance] = useState<Guidance | null>(null);
  const [extraction, setExtraction] = useState<Extraction | null>(null);
  const [sourceUrl, setSourceUrl] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [rules, setRules] = useState<{ terms: Record<string, string> } | null>(
    null,
  );
  const [verified, setVerified] = useState(false);
  const [offline, setOffline] = useState(false);
  const [changed, setChanged] = useState(false);
  async function perform(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
    } finally {
      setBusy(false);
      void api<LiveStatus>("/status")
        .then(setLiveStatus)
        .catch(() => {});
    }
  }
  async function load(id: string, useLive = false) {
    await perform(async () => {
      let r: { case: Case; extraction: Extraction };
      try {
        r = await api<{ case: Case; extraction: Extraction }>(
          "/samples/" + id + (useLive ? "/extract" : ""),
          useLive ? "POST" : "GET",
          useLive ? { live: true } : undefined,
        );
        setOffline(false);
      } catch (error) {
        if (!(error instanceof TypeError)) throw error;
        r = sample as { case: Case; extraction: Extraction };
        setOffline(true);
        setSamples([{ id: "T01" }]);
        setSampleId("T01");
      }
      setReq({ case: r.case, bookings: r.extraction.bookings });
      setExtraction(r.extraction);
      setSourceUrl(
        useLive || id !== "T01" || r !== sample
          ? "/api/samples/" + id + "/document"
          : null,
      );
      setTrip(null);
      setGuidance(null);
      setSelection("");
      setSaved(null);
      setVerified(false);
      setDirty(true);
    });
  }
  useEffect(() => {
    api<{ id: string }[]>("/samples")
      .then(setSamples)
      .catch(() => {});
    api<{ terms: Record<string, string> }>("/rules")
      .then(setRules)
      .catch(() => {});
    api<SavedPlan[]>("/plans")
      .then(setSavedPlans)
      .catch(() => {});
    void load("T01");
  }, []);
  useEffect(() => {
    return () => {
      if (sourceUrl?.startsWith("blob:")) URL.revokeObjectURL(sourceUrl);
    };
  }, [sourceUrl]);
  function patchCase(patch: Partial<Case>) {
    setReq((r) => r && { ...r, case: { ...r.case, ...patch } });
    setDirty(true);
    setSaved(null);
  }
  function patchEvent(patch: Partial<Case["event"]>) {
    if (req) patchCase({ event: { ...req.case.event, ...patch } });
  }
  function editBooking(index: number, patch: Partial<Booking>) {
    setReq(
      (r) =>
        r && {
          ...r,
          case:
            patch.id !== undefined && r.bookings[index].kind === "Flight"
              ? { ...r.case, event: { ...r.case.event, booking_id: patch.id } }
              : r.case,
          bookings: r.bookings.map((b, i) =>
            i === index ? { ...b, ...patch } : b,
          ),
        },
    );
    setDirty(true);
    setVerified(false);
    setSaved(null);
  }
  async function apply() {
    if (!req || !verified) return;
    await perform(async () => {
      const flightChanged =
        !trip ||
        JSON.stringify(trip.request.case.event) !==
          JSON.stringify(req.case.event);
      if (offline) {
        const decision = recoverOffline(req);
        const guidance: Guidance = {
          summary: decision.details,
          next_actions: [],
          provider_drafts: [],
          mode: "offline",
          warnings: [],
        };
        const t: Trip = {
          id: "offline",
          revision: (trip?.revision ?? 0) + 1,
          request: req,
          decision,
          guidance,
        };
        setTrip(t);
        setGuidance(guidance);
        setDirty(false);
        setSelection("");
        setSaved(null);
        if (flightChanged) {
          setChanged(true);
          window.setTimeout(() => setChanged(false), 1600);
        }
        return;
      }
      const t = trip
        ? await api<Trip>("/trips/" + trip.id, "PUT", {
            revision: trip.revision,
            request: req,
          })
        : await api<Trip>("/trips", "POST", {
            ...req,
            source_extraction: extraction,
          });
      setTrip(t);
      setGuidance(t.guidance);
      setReq(t.request);
      setDirty(false);
      setSelection("");
      setSaved(null);
      if (flightChanged) {
        setChanged(true);
        window.setTimeout(() => setChanged(false), 1600);
      }
    });
  }
  async function importReceipt(file?: File) {
    if (!req) return;
    await perform(async () => {
      let result: Extraction;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        form.append("live", String(live));
        result = await api("/extract", "POST", form);
      } else result = await api("/extract/text", "POST", { text, live });
      setExtraction(result);
      setSourceUrl(file ? URL.createObjectURL(file) : null);
      const flight = result.bookings.find((b) => b.kind === "Flight");
      const originals = extraction?.bookings ?? req.bookings;
      const keys = [
        "id",
        "kind",
        "route",
        "start",
        "end",
        "party",
        "paid_inr",
      ] as const;
      const matches =
        result.bookings.length === 4 &&
        originals.length === 4 &&
        result.bookings.every((b) => {
          const original = originals.find((item) => item.kind === b.kind);
          return original && keys.every((key) => original[key] === b[key]);
        });
      const scenario = matches
        ? req.case
        : {
            case_id: "CUSTOM",
            document: "",
            event: {
              booking_id: flight?.id ?? "",
              as_of: "",
              type: "arrival_update",
              new_arrival: null,
            },
            budget_inr: 0,
            hold_until: "",
            refund_cutoff: "",
            policy: null,
            quotes: [],
          };
      setReq({ case: scenario, bookings: result.bookings });
      setTrip(null);
      setVerified(false);
      setDirty(true);
      setSelection("");
      setSaved(null);
    });
  }
  async function confirm() {
    if (!trip || dirty || !selection || !verified) return;
    await perform(async () => {
      if (offline) {
        setSaved({
          simulation: true,
          request: trip.request,
          decision: trip.decision,
          selected,
          note: "Temporary offline replay. Export this summary to keep it.",
        });
        return;
      }
      setSaved(
        await api<Record<string, unknown>>(
          "/trips/" + trip.id + "/confirm",
          "POST",
          {
            revision: trip.revision,
            preferred_id: selection,
            confirmed: true,
          },
        ),
      );
      setSavedPlans(await api<SavedPlan[]>("/plans"));
    });
  }
  async function explainSelection(preferredId: string, useLive: boolean) {
    if (!trip || dirty) return;
    if (offline) {
      setSelection(preferredId);
      setSaved(null);
      return;
    }
    await perform(async () => {
      const result = await api<Guidance>(
        "/trips/" + trip.id + "/explain",
        "POST",
        {
          revision: trip.revision,
          preferred_id: preferredId || null,
          live: useLive,
        },
      );
      setGuidance(result);
      if (preferredId) setSelection(preferredId);
      if (!useLive) setSaved(null);
    });
  }
  function downloadPlan(plan: Record<string, unknown>) {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(plan, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "travelrescue-plan.json";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  async function downloadSaved(identity: string) {
    await perform(async () =>
      downloadPlan(await api("/plans/" + identity + "/export")),
    );
  }
  const d = trip?.decision;
  const options =
    d?.state === "keep" && d.keep_plan ? [d.keep_plan] : (d?.viable ?? []);
  const selected = options.find((o) => o.id === selection);
  function startManual() {
    setReq({
      case: {
        case_id: "CUSTOM",
        document: "",
        event: {
          booking_id: "",
          as_of: "",
          type: "arrival_update",
          new_arrival: null,
        },
        budget_inr: 0,
        hold_until: "",
        refund_cutoff: "",
        policy: null,
        quotes: [],
      },
      bookings: ["Flight", "Coach", "Hotel", "Activity"].map((kind) => ({
        id: "",
        kind,
        route: "",
        start: "",
        end: "",
        party: 1,
        paid_inr: null,
      })),
    });
    setExtraction(null);
    setSourceUrl(null);
    setTrip(null);
    setVerified(false);
    setDirty(true);
    setSelection("");
    setSaved(null);
  }
  function completeBookings() {
    if (!req) return;
    setReq({
      ...req,
      bookings: ["Flight", "Coach", "Hotel", "Activity"].map(
        (kind) =>
          req.bookings.find((b) => b.kind === kind) ?? {
            id: "",
            kind,
            route: "",
            start: "",
            end: "",
            party: 1,
            paid_inr: null,
          },
      ),
    });
    setVerified(false);
    setDirty(true);
  }
  function changeQuote(index: number, patch: Partial<Quote>) {
    if (req)
      patchCase({
        quotes: req.case.quotes.map((q, i) =>
          i === index ? { ...q, ...patch } : q,
        ),
      });
  }
  function newQuote() {
    if (req)
      patchCase({
        quotes: [
          ...req.case.quotes,
          {
            id: "Custom-" + crypto.randomUUID().slice(0, 8),
            mode: "Coach",
            origin: "Delhi",
            destination: "Manali",
            departure: "",
            arrival: "",
            cash_inr: null,
            seats: 1,
            expires: "",
          },
        ],
      });
  }
  return (
    <>
      <header>
        <div className="brand">
          <span className="mark" aria-hidden="true">
            TR
          </span>
          <div>
            TravelRescue <b>AI</b>
            <small>TRIP RECOVERY WORKSPACE</small>
          </div>
        </div>
        <div className="simulation">
          <span /> {offline ? "Offline replay" : "Synthetic replay"} · IST
        </div>
      </header>
      <main>
        <div className="intro">
          <div>
            <div className="eyebrow">
              TRIP MONITOR / {req?.case.case_id ?? "LOADING"}
            </div>
            <h1>Recovery workspace</h1>
            <p>
              Hyderabad → Delhi → Manali · Review your bookings and find a
              feasible next step.
            </p>
          </div>
          <div className="sample">
            <label htmlFor="sample">Sample trip</label>
            <select
              id="sample"
              value={sampleId}
              onChange={(e) => {
                setSampleId(e.target.value);
                void load(e.target.value);
              }}
              disabled={busy}
            >
              {samples.map((s) => (
                <option key={s.id}>{s.id}</option>
              ))}
            </select>
            <button onClick={() => void load(sampleId)} disabled={busy}>
              Reset replay
            </button>
            <button
              onClick={() => void load(sampleId, true)}
              disabled={busy || offline}
            >
              Extract sample with AI
            </button>
            {liveStatus && (
              <small className="live-info">
                {liveStatus.api_key_configured
                  ? `${liveStatus.model}${liveStatus.fallback_model ? " → " + liveStatus.fallback_model + " fallback" : ""} · ${liveStatus.remaining_calls} live operations left`
                  : "Offline mode · Configure a model API key to enable AI"}
              </small>
            )}
          </div>
        </div>
        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}
        {req && <DeadlineStrip request={req} />}
        <SavedHistory
          savedPlans={savedPlans}
          busy={busy}
          downloadSaved={downloadSaved}
        />
        {req && (
          <>
            <fieldset className="operation" disabled={busy}>
              <div className={"workspace " + (changed ? "updated" : "")}>
                <BookingsPanel
                  offline={offline}
                  req={req}
                  busy={busy}
                  extraction={extraction}
                  sourceUrl={sourceUrl}
                  live={live}
                  setLive={setLive}
                  text={text}
                  setText={setText}
                  verified={verified}
                  setVerified={setVerified}
                  editBooking={editBooking}
                  importReceipt={importReceipt}
                  startManual={startManual}
                  completeBookings={completeBookings}
                />
                <div className="right">
                  <ScenarioControls
                    req={req}
                    trip={trip}
                    busy={busy}
                    verified={verified}
                    dirty={dirty}
                    patchCase={patchCase}
                    patchEvent={patchEvent}
                    changeQuote={changeQuote}
                    newQuote={newQuote}
                    apply={apply}
                  />
                  <RecoveryOptions
                    offline={offline}
                    req={req}
                    d={d}
                    dirty={dirty}
                    options={options}
                    selection={selection}
                    guidance={guidance}
                    selected={selected}
                    rules={rules}
                    explainSelection={explainSelection}
                  />
                </div>
              </div>
              {d && !dirty && selected && (
                <HandoffPanel
                  offline={offline}
                  key={selected.id}
                  d={d}
                  selected={selected}
                  guidance={guidance}
                  busy={busy}
                  saved={saved}
                  verified={verified}
                  explainSelection={explainSelection}
                  confirm={confirm}
                  downloadPlan={downloadPlan}
                />
              )}
            </fieldset>
          </>
        )}
      </main>
      <footer>
        TravelRescue AI · Flarre Innovation Challenge 2026{" "}
        <span>All offers, receipts and policy terms are synthetic.</span>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
