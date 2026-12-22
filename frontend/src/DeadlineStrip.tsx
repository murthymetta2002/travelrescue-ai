import type { Request } from "./types";
import { date } from "./client";

function remaining(target: string | null | undefined, now: string): string {
  if (
    !target ||
    !now ||
    !Number.isFinite(Date.parse(target)) ||
    !Number.isFinite(Date.parse(now))
  )
    return "Unknown";
  const minutes = Math.floor((Date.parse(target) - Date.parse(now)) / 60000);
  if (minutes < 0) return `Passed · ${Math.abs(minutes)}m ago`;
  if (minutes === 0) return "Due now";
  const days = Math.floor(minutes / 1440),
    hours = Math.floor((minutes % 1440) / 60);
  return `In ${days ? days + "d " : ""}${hours ? hours + "h " : ""}${minutes % 60}m`;
}

export function DeadlineStrip({ request }: { request: Request }) {
  const now = request.case.event.as_of;
  const activity = request.bookings.find(
    (booking) => booking.kind === "Activity",
  );
  return (
    <section
      className="deadline-strip"
      aria-label="Simulated clock and deadlines"
    >
      <div className="clock">
        <span>SIMULATED CLOCK · IST</span>
        <strong>{date(now)}</strong>
      </div>
      {[
        ["Hotel hold", request.case.hold_until],
        ["Coach refund cutoff", request.case.refund_cutoff],
        ["Activity starts", activity?.start],
      ].map(([label, time]) => (
        <div className="deadline" key={label}>
          <span>{label}</span>
          <strong>{remaining(time, now)}</strong>
          <small>{date(time)}</small>
        </div>
      ))}
    </section>
  );
}
