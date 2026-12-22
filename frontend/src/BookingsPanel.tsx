import { date, money, inputDate, toDate } from "./client";
import type { Booking, Extraction, Request } from "./types";
type Props = {
  offline: boolean;
  req: Request;
  busy: boolean;
  extraction: Extraction | null;
  sourceUrl: string | null;
  live: boolean;
  setLive: (value: boolean) => void;
  text: string;
  setText: (value: string) => void;
  verified: boolean;
  setVerified: (value: boolean) => void;
  editBooking: (index: number, patch: Partial<Booking>) => void;
  importReceipt: (file?: File) => void;
  startManual: () => void;
  completeBookings: () => void;
};
export function BookingsPanel({
  offline,
  req,
  busy,
  extraction,
  sourceUrl,
  live,
  setLive,
  text,
  setText,
  verified,
  setVerified,
  editBooking,
  importReceipt,
  startManual,
  completeBookings,
}: Props) {
  const baseline = extraction?.bookings ?? [];
  function evidenceFor(booking: Booking, key: keyof Booking) {
    const original = baseline.find((item) => item.kind === booking.kind);
    const same = original
      ? key === "start" || key === "end"
        ? inputDate(original[key]) === inputDate(booking[key])
        : original[key] === booking[key]
      : false;
    const citation = original?.evidence?.[key] ?? booking.evidence?.[key];
    return citation ? (
      <small>
        {same ? "Receipt evidence" : "Manually edited - original receipt"} ·
        {sourceUrl ? (
          <a
            href={sourceUrl + "#page=" + citation.page}
            target="_blank"
            rel="noreferrer"
          >
            Page {citation.page}
          </a>
        ) : (
          <>Page {citation.page}</>
        )}{" "}
        · {citation.quote}
      </small>
    ) : (
      <small>User-entered or unresolved source</small>
    );
  }
  return (
    <section className="panel bookings">
      <div className="section-head">
        <div>
          <span className="step">01</span>
          <h2>Verify bookings</h2>
        </div>
        <span className="muted">{req.bookings.length} reservations</span>
      </div>
      <details className="import">
        <summary>Import your confirmations</summary>
        {offline && (
          <p>
            Receipt import requires the server. The bundled T01 sample is
            available for replay.
          </p>
        )}
        <fieldset disabled={offline} className="import-fields">
          <p>
            Use text PDF or pasted booking details. A matching sample keeps its
            scenario. Other receipts open a separate scenario with empty
            inventory and deadlines.
          </p>
          <label>
            <input
              type="checkbox"
              checked={live}
              onChange={(e) => setLive(e.target.checked)}
            />{" "}
            Use live pretrained AI extraction
          </label>
          <input
            aria-label="Receipt PDF"
            type="file"
            accept="application/pdf"
            disabled={busy}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void importReceipt(f);
            }}
          />
          <textarea
            placeholder="Paste confirmations here"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <button
            disabled={!text.trim() || busy}
            onClick={() => void importReceipt()}
          >
            Extract text
          </button>{" "}
          <button onClick={startManual}>Start manual trip</button>
        </fieldset>
      </details>
      {extraction && (
        <div className="source-mode">
          {extraction.mode === "live"
            ? `AI extraction${extraction.model_metadata?.model ? " · " + extraction.model_metadata.model : ""}`
            : "Offline receipt parser"}{" "}
          · verify details before calculating
        </div>
      )}
      {extraction?.questions.map((q, i) => (
        <div className="note" key={i}>
          {q}
        </div>
      ))}
      {extraction?.warnings?.map((q, i) => (
        <div className="note" key={i}>
          {q}
        </div>
      ))}
      {req.bookings
        .map((b, i) => ({ b, i }))
        .sort(
          (a, b) =>
            (a.b.start ? Date.parse(a.b.start) : Infinity) -
            (b.b.start ? Date.parse(b.b.start) : Infinity),
        )
        .map(({ b, i }) => (
          <article className="booking" key={i}>
            <div className="booking-top">
              <span className="kind">
                <b>{b.kind}</b>
              </span>
              <span>{money(b.paid_inr)}</span>
            </div>
            <h3>{b.route || "Enter route"}</h3>
            <div className="time-row">
              <span>{date(b.start)}</span>
              <span>→</span>
              <span>{date(b.end)}</span>
            </div>
            <div className="muted">
              {b.id} · {b.party} traveller(s)
            </div>
            <details>
              <summary>Review evidence & edit</summary>
              <div className="fields">
                {(
                  [
                    "id",
                    "kind",
                    "route",
                    "start",
                    "end",
                    "party",
                    "paid_inr",
                  ] as const
                ).map((k) => (
                  <label key={k}>
                    {k.replace("_", " ")}
                    <input
                      value={
                        k === "start" || k === "end"
                          ? inputDate(b[k])
                          : (b[k] ?? "")
                      }
                      type={
                        k === "start" || k === "end"
                          ? "datetime-local"
                          : k === "party" || k === "paid_inr"
                            ? "number"
                            : "text"
                      }
                      onChange={(e) =>
                        editBooking(i, {
                          [k]:
                            k === "party" || k === "paid_inr"
                              ? e.target.value === ""
                                ? null
                                : Number(e.target.value)
                              : k === "start" || k === "end"
                                ? toDate(e.target.value)
                                : e.target.value,
                        })
                      }
                    />
                    {evidenceFor(b, k)}
                  </label>
                ))}
              </div>
            </details>
          </article>
        ))}
      {req.bookings.length !== 4 && (
        <button onClick={completeBookings}>
          Complete four bookings manually
        </button>
      )}
      <label className="verify">
        <input
          type="checkbox"
          checked={verified}
          onChange={(e) => setVerified(e.target.checked)}
        />{" "}
        I have reviewed the booking details.
      </label>
    </section>
  );
}
