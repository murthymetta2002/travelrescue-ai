import { date, money } from "./client";
import type { SavedPlan } from "./types";

export function SavedHistory({
  savedPlans,
  busy,
  downloadSaved,
}: {
  savedPlans: SavedPlan[];
  busy: boolean;
  downloadSaved: (identity: string) => void;
}) {
  return (
    <details className="saved-history">
      <summary>Saved recovery plans ({savedPlans.length})</summary>
      {savedPlans.length === 0 && (
        <p className="muted">Saved plans appear here after confirmation.</p>
      )}
      {savedPlans.map((plan) => (
        <div className="history-row" key={plan.plan_id}>
          <div>
            <strong>
              {plan.case_id} · {plan.selected.mode || plan.selected.id}
            </strong>
            <small>
              Revision {plan.revision} · {date(plan.saved_at)} IST
            </small>
          </div>
          <b>{money(plan.selected.cash_inr)}</b>
          <div className="history-actions">
            <button
              disabled={busy}
              onClick={() => void downloadSaved(plan.plan_id)}
            >
              Export JSON
            </button>
            <a
              className="button-link"
              href={"/api/plans/" + plan.plan_id + "/pdf"}
              download
            >
              Export PDF
            </a>
          </div>
        </div>
      ))}
    </details>
  );
}
