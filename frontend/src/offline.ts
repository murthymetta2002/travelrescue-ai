import type { Request, Decision, Option, Risk } from "./types";

const stamp = (time: number) =>
  new Date(time + 330 * 60000).toISOString().slice(0, 16) + "+05:30";
const ms = (value: string) => new Date(value).getTime();

export function recoverOffline(request: Request): Decision {
  const { case: c, bookings } = request;
  const find = (kind: string) => {
    const booking = bookings.find((b) => b.kind === kind);
    if (
      !booking ||
      !booking.id ||
      !booking.start ||
      !booking.end ||
      booking.party == null ||
      booking.paid_inr == null
    )
      throw new Error("Complete and verify all booking fields.");
    return booking as typeof booking & {
      start: string;
      end: string;
      party: number;
      paid_inr: number;
    };
  };
  const flight = find("Flight"),
    coach = find("Coach"),
    hotel = find("Hotel"),
    activity = find("Activity");
  if (
    flight.id !== c.event.booking_id ||
    bookings.length !== 4 ||
    bookings.some((b) => b.party !== flight.party)
  )
    throw new Error("Check the flight ID and party sizes.");
  if (
    new Set(bookings.map((b) => b.id)).size !== 4 ||
    ![
      "hyderabad (hyd) to delhi (del)",
      "hyderabad to delhi",
      "hyd to del",
    ].includes(flight.route.toLowerCase().trim()) ||
    coach.route.toLowerCase().trim() !== "delhi to manali" ||
    !/^manali\s*[•|:–-]\s*\S/i.test(hotel.route) ||
    !/^manali\s*[•|:–-]\s*\S/i.test(activity.route)
  ) {
    throw new Error(
      "Verify the booking IDs and the Hyderabad–Delhi–Manali route.",
    );
  }
  if (
    c.budget_inr == null ||
    c.budget_inr < 0 ||
    !c.event.as_of ||
    !c.hold_until ||
    !c.refund_cutoff
  )
    throw new Error("Complete the budget, simulated clock and deadlines.");
  const validTime = (value: string) =>
    /(?:Z|[+-]\d\d:\d\d)$/.test(value) && Number.isFinite(ms(value));
  if (
    ![
      c.event.as_of,
      c.hold_until,
      c.refund_cutoff,
      ...bookings.flatMap((b) => [b.start!, b.end!]),
    ].every(validTime) ||
    (c.event.new_arrival !== null && !validTime(c.event.new_arrival)) ||
    bookings.some(
      (b) =>
        ms(b.end!) <= ms(b.start!) ||
        !Number.isSafeInteger(b.paid_inr) ||
        b.paid_inr! < 0 ||
        !Number.isSafeInteger(b.party) ||
        b.party! < 1,
    ) ||
    !Number.isSafeInteger(c.budget_inr) ||
    ms(c.hold_until) > ms(hotel.end) ||
    (c.event.new_arrival !== null &&
      ms(c.event.new_arrival) <= ms(flight.start)) ||
    (c.event.type === "cancelled" && c.event.new_arrival !== null)
  ) {
    throw new Error("Verify dates, party size, prices and hotel hold.");
  }
  const now = ms(c.event.as_of),
    eta = c.event.new_arrival ? ms(c.event.new_arrival) : null;
  if (new Set(c.quotes.map((q) => q.id)).size !== c.quotes.length)
    throw new Error("Quote IDs must be unique.");
  const ready = eta === null ? null : eta + 60 * 60000;
  const risk = (b: typeof coach, status: string): Risk => ({
    id: b.id,
    kind: b.kind,
    paid_inr: b.paid_inr,
    status,
  });
  const result: Decision = {
    state: "",
    policy_check:
      c.policy !== "D1" || eta === null
        ? "unknown"
        : eta - ms(flight.end) >= 360 * 60000
          ? "review"
          : "below_threshold",
    scheduled_arrival: flight.end,
    revised_arrival: c.event.new_arrival,
    readiness: ready === null ? null : stamp(ready),
    viable: [],
    keep_plan: null,
    rank: {},
    rejected: [],
    potential_refund_inr: null,
    total_prepaid_inr: bookings.reduce((sum, b) => sum + (b.paid_inr ?? 0), 0),
    budget_shortfall_inr: null,
    risks: [],
    details: "",
  };
  const follow = (
    id: string,
    arrival: string,
    cash: number,
    extra: Partial<Option> = {},
  ): Option => {
    const a = ms(arrival),
      hotel_contact = a + 30 * 60000 > ms(c.hold_until),
      activity_at_risk = a + 90 * 60000 > ms(activity.start);
    const risks: Risk[] = [];
    if (hotel_contact) risks.push(risk(hotel, "at_risk"));
    if (activity_at_risk) risks.push(risk(activity, "at_risk"));
    return {
      id,
      arr: arrival,
      cash_inr: cash,
      hotel_arrival: stamp(a + 30 * 60000),
      activity_ready: stamp(a + 90 * 60000),
      hotel_contact,
      activity_at_risk,
      risks,
      total_at_risk_inr:
        risks.reduce((s, r) => s + r.paid_inr, 0) +
        result.risks
          .filter((r) => r.status === "at_risk")
          .reduce((s, r) => s + r.paid_inr, 0),
      ...extra,
    };
  };
  if (c.event.type === "cancelled") {
    result.state = "cancelled";
    result.policy_check = c.policy === "D1" ? "separate_review" : "unknown";
    result.details =
      "Confirm a new inbound journey before selecting Delhi departures.";
  } else if (ready === null) {
    result.state = "clarify";
    result.details = "Confirm the revised flight arrival.";
  } else if (ms(coach.start) >= Math.max(ready, now)) {
    result.state = "keep";
    result.details =
      "The original coach remains reachable with the transfer buffer.";
    result.keep_plan = follow(coach.id, coach.end, 0, {
      departure: coach.start,
      mode: "Original coach",
    });
  } else {
    const shortfalls: number[] = [];
    for (const q of c.quotes) {
      if (
        q.cash_inr === null ||
        q.seats === null ||
        !q.departure ||
        !q.arrival ||
        !q.expires ||
        !q.id ||
        !q.mode ||
        !q.origin ||
        !q.destination ||
        !Number.isSafeInteger(q.cash_inr) ||
        q.cash_inr < 0 ||
        !Number.isSafeInteger(q.seats) ||
        q.seats < 0 ||
        ![q.departure, q.arrival, q.expires].every(validTime) ||
        ms(q.arrival) <= ms(q.departure)
      )
        throw new Error("Complete every replacement quote.");
      const reasons: string[] = [];
      if (
        q.origin.toLowerCase() !== "delhi" ||
        q.destination.toLowerCase() !== "manali"
      )
        reasons.push("Wrong route");
      if (ms(q.departure) < Math.max(ready, now))
        reasons.push("Departure is unreachable");
      if (q.seats < flight.party) reasons.push("Insufficient seats");
      if (ms(q.expires) <= now) reasons.push("Quote expired");
      if (q.cash_inr > c.budget_inr) {
        if (!reasons.length) shortfalls.push(q.cash_inr - c.budget_inr);
        reasons.push("Over budget");
      }
      if (reasons.length) result.rejected.push({ id: q.id, reasons });
      else
        result.viable.push(
          follow(q.id, q.arrival, q.cash_inr, {
            mode: q.mode,
            departure: q.departure,
            expires: q.expires,
          }),
        );
    }
    result.state = result.viable.length ? "replace" : "escalate";
    result.details = result.viable.length
      ? "The original coach is unreachable. Compare feasible replacement quotes."
      : "No available replacement satisfies all travel constraints. Contact support or revise constraints.";
    if (!result.viable.length && shortfalls.length)
      result.budget_shortfall_inr = Math.min(...shortfalls);
    result.risks.push(risk(coach, "at_risk"));
    for (const option of result.viable)
      option.total_at_risk_inr += coach.paid_inr;
    if (
      now < ms(c.refund_cutoff) &&
      ms(flight.end) + 60 * 60000 <= ms(coach.start) &&
      ms(coach.start) < ready
    )
      result.potential_refund_inr = Math.floor(coach.paid_inr / 2);
    if (result.viable.length) {
      const fastest = Math.min(...result.viable.map((q) => ms(q.arr)));
      const tie = (a: Option, b: Option) =>
        ms(a.arr) - ms(b.arr) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
      for (const q of result.viable)
        q.score = q.cash_inr + (400 * (ms(q.arr) - fastest)) / 3600000;
      result.rank = {
        cheapest: [...result.viable].sort(
          (a, b) => a.cash_inr - b.cash_inr || tie(a, b),
        )[0].id,
        fastest: [...result.viable].sort(tie)[0].id,
        balanced: [...result.viable].sort(
          (a, b) => a.score! - b.score! || tie(a, b),
        )[0].id,
      };
    }
  }
  if (result.state === "cancelled" || result.state === "clarify")
    result.risks = [flight, coach, hotel, activity].map((b) =>
      risk(b, "pending"),
    );
  if (result.state === "escalate")
    result.risks.push(risk(hotel, "pending"), risk(activity, "pending"));
  return result;
}
