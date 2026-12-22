import { date } from "./client";
import type { Guidance } from "./types";

export function GuidancePanel({
  guidance,
  requestLive,
  showDrafts,
  offline = false,
}: {
  guidance: Guidance;
  requestLive: () => void;
  showDrafts: boolean;
  offline?: boolean;
}) {
  return (
    <div className="guidance">
      <div className="guidance-head">
        <h3>Next actions</h3>
        <span className="muted">
          {guidance.mode === "live"
            ? `AI-assisted summary${guidance.model_metadata?.model ? " · " + guidance.model_metadata.model : ""}`
            : "Rule-based guidance"}
        </span>
      </div>
      {guidance.next_actions.length ? (
        <ol className="action-list">
          {guidance.next_actions.map((action) => (
            <li key={action.id}>
              {action.text}
              {action.deadline && (
                <small>Deadline {date(action.deadline)} IST</small>
              )}
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">
          Review the current plan and remaining conditions.
        </p>
      )}
      <details>
        <summary>Recovery summary</summary>
        <p>{guidance.summary}</p>
        <button onClick={requestLive} disabled={offline}>
          Generate AI-assisted explanation
        </button>
      </details>
      {guidance.warnings.map((warning, index) => (
        <p className="note" key={index}>
          {warning}
        </p>
      ))}
      {showDrafts && guidance.provider_drafts.length > 0 && (
        <div className="drafts">
          <h3>Provider message drafts</h3>
          {guidance.provider_drafts.map((draft) => (
            <details key={draft.id}>
              <summary>
                {draft.recipient} · {draft.subject}
              </summary>
              <textarea
                aria-label={draft.subject}
                readOnly
                value={draft.body}
              />
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
