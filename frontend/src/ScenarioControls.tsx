import { inputDate, toDate } from "./client";
import type { Case, Quote, Request, Trip } from "./types";

type Props = {
  req: Request;
  trip: Trip | null;
  busy: boolean;
  verified: boolean;
  dirty: boolean;
  patchCase: (patch: Partial<Case>) => void;
  patchEvent: (patch: Partial<Case["event"]>) => void;
  changeQuote: (index: number, patch: Partial<Quote>) => void;
  newQuote: () => void;
  apply: () => void;
};
export function ScenarioControls({
  req,
  trip,
  busy,
  verified,
  dirty,
  patchCase,
  patchEvent,
  changeQuote,
  newQuote,
  apply,
}: Props) {
  return (
    <section className="panel disruption">
      <div className="section-head">
        <div>
          <span className="step">02</span>
          <h2>Apply disruption</h2>
        </div>
        <span className="muted">Simulation controls</span>
      </div>
      <div className="fields grid">
        <label>
          Flight booking ID
          <input
            value={req.case.event.booking_id}
            onChange={(e) => patchEvent({ booking_id: e.target.value })}
          />
        </label>
        <label>
          Update type
          <select
            value={req.case.event.type}
            onChange={(e) =>
              patchEvent({
                type: e.target.value,
                new_arrival:
                  e.target.value === "cancelled"
                    ? null
                    : req.case.event.new_arrival,
              })
            }
          >
            <option value="arrival_update">Arrival update</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </label>
        <label>
          Simulated clock (IST)
          <input
            type="datetime-local"
            value={inputDate(req.case.event.as_of)}
            onChange={(e) =>
              patchEvent({ as_of: toDate(e.target.value) ?? "" })
            }
          />
        </label>
        <label>
          Revised arrival (IST)
          <input
            disabled={req.case.event.type === "cancelled"}
            type="datetime-local"
            value={inputDate(req.case.event.new_arrival)}
            onChange={(e) =>
              patchEvent({ new_arrival: toDate(e.target.value) })
            }
          />
        </label>
        <label>
          Party budget (₹)
          <input
            type="number"
            min="0"
            value={req.case.budget_inr ?? ""}
            onChange={(e) =>
              patchCase({
                budget_inr:
                  e.target.value === "" ? null : Number(e.target.value),
              })
            }
          />
        </label>
        <label>
          Hotel hold until (IST)
          <input
            type="datetime-local"
            value={inputDate(req.case.hold_until)}
            onChange={(e) =>
              patchCase({
                hold_until: toDate(e.target.value) ?? "",
              })
            }
          />
        </label>
        <label>
          Refund cutoff (IST)
          <input
            type="datetime-local"
            value={inputDate(req.case.refund_cutoff)}
            onChange={(e) =>
              patchCase({
                refund_cutoff: toDate(e.target.value) ?? "",
              })
            }
          />
        </label>
        <label>
          Policy
          <select
            value={req.case.policy ?? ""}
            onChange={(e) => patchCase({ policy: e.target.value || null })}
          >
            <option value="D1">D1 · Fictional delay review</option>
            <option value="">Unknown</option>
          </select>
        </label>
      </div>
      {trip &&
        trip.request.case.event.as_of === req.case.event.as_of &&
        (trip.request.case.event.new_arrival !== req.case.event.new_arrival ||
          trip.request.case.event.type !== req.case.event.type ||
          trip.request.case.event.booking_id !== req.case.event.booking_id) && (
          <div className="note">
            For a new flight update, advance the simulated clock.{" "}
            <button
              onClick={() => {
                const tick = new Date(req.case.event.as_of);
                tick.setMinutes(tick.getMinutes() + 1);
                const ist = new Date(tick.getTime() + 330 * 60000)
                  .toISOString()
                  .slice(0, 16);
                patchEvent({ as_of: toDate(ist) ?? "" });
              }}
            >
              Advance 1 minute
            </button>
          </div>
        )}
      <details className="import">
        <summary>Replacement inventory ({req.case.quotes.length})</summary>
        <p>
          Frozen sample offers or manually supplied simulation quotes. Prices
          cover the whole party.
        </p>
        {req.case.quotes.map((q, i) => (
          <div className="quote-edit" key={i}>
            <div className="fields grid">
              {(
                [
                  "id",
                  "mode",
                  "origin",
                  "destination",
                  "departure",
                  "arrival",
                  "cash_inr",
                  "seats",
                  "expires",
                ] as const
              ).map((k) => (
                <label key={k}>
                  {k.replace("_", " ")}
                  <input
                    type={
                      ["departure", "arrival", "expires"].includes(k)
                        ? "datetime-local"
                        : ["cash_inr", "seats"].includes(k)
                          ? "number"
                          : "text"
                    }
                    value={
                      ["departure", "arrival", "expires"].includes(k)
                        ? inputDate(String(q[k]))
                        : (q[k] ?? "")
                    }
                    onChange={(e) =>
                      changeQuote(i, {
                        [k]: ["departure", "arrival", "expires"].includes(k)
                          ? toDate(e.target.value)
                          : ["cash_inr", "seats"].includes(k)
                            ? e.target.value === ""
                              ? null
                              : Number(e.target.value)
                            : e.target.value,
                      })
                    }
                  />
                </label>
              ))}
            </div>
            <button
              onClick={() =>
                patchCase({
                  quotes: req.case.quotes.filter((_, j) => j !== i),
                })
              }
            >
              Remove quote
            </button>
          </div>
        ))}
        <button onClick={newQuote}>Add simulated quote</button>
      </details>
      <button
        className="primary"
        disabled={busy || !verified}
        onClick={() => void apply()}
      >
        {busy ? "Working…" : "Calculate recovery →"}
      </button>
      {dirty && trip && (
        <p className="note">
          Changes pending. Recalculate to review an updated plan.
        </p>
      )}
    </section>
  );
}
