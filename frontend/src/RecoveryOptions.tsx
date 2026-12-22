import { date, money } from "./client";
import type { Decision, Guidance, Option, Request } from "./types";
import { GuidancePanel } from "./GuidancePanel";

type Props = {
  req: Request;
  d?: Decision;
  dirty: boolean;
  options: Option[];
  selection: string;
  guidance: Guidance | null;
  selected?: Option;
  rules: { terms: Record<string, string> } | null;
  explainSelection: (id: string, live: boolean) => void;
  offline: boolean;
};

export function RecoveryOptions({
  req,
  d,
  dirty,
  options,
  selection,
  guidance,
  selected,
  rules,
  explainSelection,
  offline,
}: Props) {
  const status: Record<string, string> = {
    replace: "Connection missed",
    keep: "Original connection reachable",
    clarify: "Arrival time needed",
    cancelled: "Inbound travel cancelled",
    escalate: "No feasible replacement",
  };
  return (
    <section className="panel results">
      <div className="section-head">
        <div>
          <span className="step">03</span>
          <h2>Recovery options</h2>
        </div>
      </div>
      {!d || dirty ? (
        <div className="empty">
          <h3>Ready when your bookings are verified.</h3>
          <p>
            Review your trip, set the disruption and calculate recovery options.
          </p>
        </div>
      ) : (
        <>
          <div className={"decision " + d.state}>
            <span className="eyebrow">RECOVERY STATUS</span>
            <h3>{status[d.state]}</h3>
            <p>{d.details}</p>
            <p>
              Scheduled {date(d.scheduled_arrival)} · revised{" "}
              {date(d.revised_arrival)}
            </p>
            {d.readiness && (
              <p>Earliest Delhi departure {date(d.readiness)} (+60 min)</p>
            )}
          </div>
          <div className="metrics">
            <div>
              <small>New spending</small>
              <strong>{money(selected?.cash_inr)}</strong>
            </div>
            <div>
              <small>Prepaid at risk</small>
              <strong>{money(selected?.total_at_risk_inr)}</strong>
            </div>
            <div>
              <small>Possible coach refund</small>
              <strong>{money(d.potential_refund_inr)}</strong>
              <small>Cutoff {date(req.case.refund_cutoff)}</small>
            </div>
          </div>
          {d.risks.length > 0 && (
            <div className="base-risks">
              <b>Original reservations</b>
              {d.risks.map((r) => (
                <p key={r.id}>
                  {r.kind} · {money(r.paid_inr)} ·{" "}
                  {r.status.replaceAll("_", " ")}
                </p>
              ))}
            </div>
          )}
          {d.budget_shortfall_inr != null && (
            <p className="note">
              Minimum additional budget needed: {money(d.budget_shortfall_inr)}
            </p>
          )}
          {options.map((o) => (
            <article
              key={o.id}
              className={"option " + (selection === o.id ? "selected" : "")}
            >
              <div className="option-title">
                <div>
                  {Object.entries(d.rank)
                    .filter(([, v]) => v === o.id)
                    .map(([k]) => (
                      <span className="badge" key={k}>
                        {k}
                      </span>
                    ))}
                  <h3>{o.mode ?? "Original coach"}</h3>
                  <small>
                    {o.id} ·{" "}
                    {date(
                      o.departure ??
                        req.bookings.find((b) => b.kind === "Coach")?.start,
                    )}{" "}
                    → {date(o.arr)}
                  </small>
                </div>
                <strong>{money(o.cash_inr)}</strong>
              </div>
              {o.expires && (
                <p className="muted">Quote expires {date(o.expires)}</p>
              )}
              <div className="conditions">
                <span className={o.hotel_contact ? "warn" : "ok"}>
                  Hotel {date(o.hotel_arrival)} (hold{" "}
                  {date(req.case.hold_until)}) ·{" "}
                  {o.hotel_contact ? "Contact required" : "Within hold"}
                </span>
                <span className={o.activity_at_risk ? "warn" : "ok"}>
                  Activity {date(o.activity_ready)} (starts{" "}
                  {date(req.bookings.find((b) => b.kind === "Activity")?.start)}
                  ) · {o.activity_at_risk ? "At risk" : "Reachable"}
                </span>
              </div>
              <p>
                Exposed prepaid amount <b>{money(o.total_at_risk_inr)}</b>
                {o.score != null && <> · balanced score {o.score}</>}
              </p>
              <button
                className={selection === o.id ? "primary" : ""}
                onClick={() => void explainSelection(o.id, false)}
              >
                {selection === o.id ? "Selected ✓" : "Choose this plan"}
              </button>
            </article>
          ))}
          {d.rejected.length > 0 && (
            <details className="excluded">
              <summary>Excluded offers ({d.rejected.length})</summary>
              {d.rejected.map((o) => (
                <p key={o.id}>
                  <b>{o.id}</b> · {o.reasons.join(", ")}
                </p>
              ))}
            </details>
          )}
          <div className="policy">
            <span className="eyebrow">
              INSURANCE REVIEW ·{" "}
              {d.policy_check.replaceAll("_", " ").toUpperCase()}
            </span>
            <p>
              {req.case.policy === "D1"
                ? rules?.terms.D1
                : "Policy details needed for human review."}
            </p>
          </div>
          {guidance && !selected && (
            <GuidancePanel
              guidance={guidance}
              requestLive={() => void explainSelection("", true)}
              showDrafts
              offline={offline}
            />
          )}
        </>
      )}
    </section>
  );
}
