export type Evidence = { page: number; quote: string };
export type Booking = {
  id: string;
  kind: string;
  route: string;
  start: string | null;
  end: string | null;
  party: number | null;
  paid_inr: number | null;
  evidence?: Record<string, Evidence | null>;
};
export type Case = {
  case_id: string;
  document: string;
  event: {
    booking_id: string;
    as_of: string;
    type: string;
    new_arrival: string | null;
  };
  budget_inr: number | null;
  hold_until: string;
  refund_cutoff: string;
  policy: string | null;
  quotes: Quote[];
};
export type Quote = {
  id: string;
  mode: string;
  origin: string;
  destination: string;
  departure: string;
  arrival: string;
  cash_inr: number | null;
  seats: number | null;
  expires: string;
};
export type Request = { case: Case; bookings: Booking[] };
export type Option = {
  id: string;
  mode?: string;
  departure?: string;
  expires?: string;
  arr: string;
  cash_inr: number;
  hotel_arrival: string;
  activity_ready: string;
  hotel_contact: boolean;
  activity_at_risk: boolean;
  score?: number;
  rank_badges?: string[];
  total_at_risk_inr: number;
  risks: Risk[];
};
export type Risk = {
  id: string;
  kind: string;
  paid_inr: number;
  status: string;
};
export type Decision = {
  state: string;
  policy_check: string;
  scheduled_arrival: string;
  revised_arrival: string | null;
  readiness: string | null;
  viable: Option[];
  keep_plan: Option | null;
  rank: Record<string, string>;
  rejected: { id: string; reasons: string[] }[];
  potential_refund_inr: number | null;
  total_prepaid_inr: number;
  budget_shortfall_inr: number | null;
  risks: Risk[];
  details: string;
};
export type Trip = {
  id: string;
  revision: number;
  request: Request;
  decision: Decision;
  guidance: Guidance;
};
export type Extraction = {
  bookings: Booking[];
  questions: string[];
  warnings: string[];
  mode: string;
  receipt?: string;
  model_metadata?: {
    provider: string;
    model: string;
    model_version?: string | null;
  };
};

export type Guidance = {
  summary: string;
  next_actions: { id: string; text: string; deadline: string | null }[];
  provider_drafts: {
    id: string;
    recipient: string;
    subject: string;
    body: string;
  }[];
  mode: string;
  warnings: string[];
  model_metadata?: {
    provider: string;
    model: string;
    model_version?: string | null;
  };
};

export type SavedPlan = {
  plan_id: string;
  case_id: string;
  saved_at: string;
  revision: number;
  selected: { id: string; mode?: string; cash_inr: number };
};

export type LiveStatus = {
  api_key_configured: boolean;
  provider: string;
  model: string;
  fallback_provider?: string | null;
  fallback_model?: string | null;
  remaining_calls: number;
};
