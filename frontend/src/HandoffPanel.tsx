import { money } from "./client";
import type { Decision, Guidance, Option } from "./types";
import { GuidancePanel } from "./GuidancePanel";

type Props = {
  d: Decision;
  selected: Option;
  guidance: Guidance | null;
  busy: boolean;
  saved: Record<string, unknown> | null;
  verified: boolean;
  explainSelection: (id: string, live: boolean) => void;
  confirm: () => void;
  downloadPlan: (plan: Record<string, unknown>) => void;
};

export function HandoffPanel({
  d,
  selected,
  guidance,
  busy,
  saved,
  verified,
  explainSelection,
  confirm,
  downloadPlan,
}: Props) {
  return (
    <section className="panel handoff">
      <div className="section-head">
        <div>
          <span className="step">04</span>
          <h2>Confirm preferred plan</h2>
        </div>
        <span className="muted">Local simulation</span>
      </div>
      <p>
        New spending <strong>{money(selected.cash_inr)}</strong> · prepaid
        exposure <strong>{money(selected.total_at_risk_inr)}</strong>
      </p>
      {[...d.risks, ...(selected.risks ?? [])].map((r) => (
        <p key={r.id}>
          {r.kind} · {money(r.paid_inr)} · {r.status.replaceAll("_", " ")}
        </p>
      ))}
      {guidance && (
        <GuidancePanel
          guidance={guidance}
          requestLive={() => void explainSelection(selected.id, true)}
          showDrafts
        />
      )}
      <button
        className="primary"
        onClick={() => void confirm()}
        disabled={busy || !!saved || !verified}
      >
        Save preferred plan
      </button>
      {saved && (
        <>
          <p className="ok">
            Preferred plan saved locally. No booking has been made.
          </p>
          <button onClick={() => downloadPlan(saved)}>
            Download evidence summary ↓
          </button>
          {typeof saved.plan_id === "string" && (
            <a
              className="button-link"
              href={"/api/plans/" + saved.plan_id + "/pdf"}
              download
            >
              Download PDF
            </a>
          )}
        </>
      )}
    </section>
  );
}
