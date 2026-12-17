// Mirrors the FastAPI response schemas (apps/api/app/schemas).

export type Industry = "ac_service" | "plumbing" | "electrical" | "appliance_repair" | "other";
export type Role = "owner" | "admin" | "agent";
export type LeadStatus =
  | "new"
  | "contacted"
  | "engaged"
  | "qualified"
  | "booked"
  | "completed"
  | "lost"
  | "unresponsive"
  | "spam";
export type QualificationStatus = "pending" | "qualified" | "disqualified";

export type Stage =
  | "NEW"
  | "CONTACTED"
  | "QUALIFIED"
  | "UNQUALIFIED"
  | "URGENT"
  | "NEEDS_HUMAN"
  | "BOOKING_REQUESTED"
  | "BOOKED"
  | "CLOSED";

export interface QualificationReason {
  code: string;
  kind: "stage" | "blocker" | "met" | "partial" | "unmet" | "not_applicable" | "missing";
  text: string;
  points: number;
  max: number;
}

export interface QualificationRules {
  version: string;
  disclaimer: string;
  qualified_min_score: number;
  factors: Array<{ code: string; label: string; points: number }>;
  blockers: string[];
  notes: string[];
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Membership {
  business_id: string;
  business_name: string;
  role: Role;
}
export interface Me {
  user: { id: string; email: string | null };
  memberships: Membership[];
}

export interface Business {
  id: string;
  name: string;
  industry: Industry;
  owner_phone: string | null;
  owner_email: string | null;
  country: string | null;
  status: string;
  created_at: string;
}
export interface BusinessCreate {
  name: string;
  industry: Industry;
  owner_phone?: string | null;
  owner_email?: string | null;
  timezone: string;
}
export type BusinessUpdate = Partial<
  Pick<Business, "name" | "industry" | "owner_phone" | "owner_email" | "country">
>;

export type DayKey = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
export interface TimeRange {
  start: string;
  end: string;
}
export type WorkingHours = Partial<Record<DayKey, TimeRange[]>>;
export interface ServiceItem {
  name: string;
  description?: string | null;
}
export interface Settings {
  timezone: string;
  language: string;
  working_hours: WorkingHours;
  services: ServiceItem[];
  service_area: string | null;
  ai_enabled: boolean;
  ai_persona: string | null;
  appointment_duration_minutes: number;
  auto_confirm_appointments: boolean;
  average_job_value_paise: number | null;
  updated_at: string;
}
export type SettingsUpdate = Partial<Omit<Settings, "updated_at">>;

export interface Customer {
  id: string;
  phone: string;
  name: string | null;
}
/** HOT / WARM / COLD, derived on the server from the validated score, urgency and stage. */
export type Priority = "HOT" | "WARM" | "COLD";
export type RecommendedAction = "call_now" | "reply_now" | "approve_booking" | "book_appointment" | "prepare_visit" | "review_or_close" | "await_reply" | "send_follow_up" | "follow_up";

export interface Lead {
  id: string;
  status: LeadStatus;
  source: string;
  customer: Customer;
  customer_name: string | null;
  service_type: string | null;
  location: string | null;
  preferred_date: string | null;
  preferred_time: string | null;
  qualification_status: QualificationStatus;
  qualification_score: number | null;
  urgency: string | null;
  customer_intent: string | null;
  qualification_state: Stage;
  qualification_reasons: QualificationReason[];
  qualification_rules_version: string | null;
  qualification_evaluated_at: string | null;
  ai_summary: string | null;
  assigned_to: string | null;
  conversation_id: string | null;
  source_call_id: string | null;
  missed_call_at: string | null;
  first_response_at: string | null;
  qualified_at: string | null;
  closed_at: string | null;
  created_at: string;
  priority: Priority | null; // null once the lead is closed
  recommended_action: RecommendedAction | null;
  priority_reason: string;
  updated_at: string;
}
export type LeadUpdate = Partial<
  Pick<
    Lead,
    "status" | "customer_name" | "service_type" | "location" | "preferred_date" | "preferred_time"
  >
>;

export interface Conversation {
  id: string;
  lead_id: string;
  status: "open" | "closed";
  channel: string;
  ai_enabled: boolean;
  needs_human: boolean;
  handoff_reason: string | null;
  handoff_at: string | null;
  unread_count: number;
  last_message_at: string | null;
  last_message_preview: string | null;
  last_inbound_at: string | null;
  customer: Customer;
  lead: {
    id: string;
    status: LeadStatus;
    customer_name: string | null;
    service_type: string | null;
    qualification_status: QualificationStatus;
    urgency: string | null;
  };
}
export interface Message {
  id: string;
  conversation_id: string;
  direction: "inbound" | "outbound";
  sender_type: "customer" | "ai" | "owner" | "system";
  message_type: string;
  body: string;
  status: string; // queued | sent | delivered | read | failed | received
  error_message: string | null;
  delivered_at: string | null;
  read_at: string | null;
  created_at: string;
}

export interface DashboardSummary {
  total_leads: number;
  new_leads_7d: number;
  qualified_leads: number;
  unread_conversations: number;
  leads_by_status: Partial<Record<LeadStatus, number>>;
  leads_by_stage: Partial<Record<Stage, number>>;
  leads_by_priority: Record<Priority, number>; // open leads only
  recent_leads: Lead[];
}

export interface MissedCallResult {
  status: "processed" | "duplicate" | "ignored";
  call_id: string;
  lead_id: string | null;
  lead_created: boolean;
}

export type AppointmentStatus =
  | "requested"
  | "pending"
  | "confirmed"
  | "failed"
  | "cancelled"
  | "completed"
  | "no_show";
export interface Appointment {
  id: string;
  lead_id: string;
  customer_name: string | null;
  customer_phone: string;
  service_type: string | null;
  address: string | null;
  starts_at: string;
  ends_at: string;
  timezone: string;
  status: AppointmentStatus;
  source: string;
  notes: string | null;
  cancelled_reason: string | null;
  calendar_synced: boolean;
  calendar_error: string | null;
  rescheduled_count: number;
  confirmed_at: string | null;
  cancelled_at: string | null;
  created_at: string;
}
export interface Slot {
  start: string;
  end: string;
  label: string;
}
export interface Availability {
  timezone: string;
  duration_minutes: number;
  slots: Slot[];
}
export interface CalendarStatus {
  connected: boolean;
  provider: "google" | "mock" | null;
  account_email: string | null;
  calendar_id: string | null;
  status: string | null;
  last_error: string | null;
  google_configured: boolean;
  mock_available: boolean;
  configured_provider: "google" | "mock";
}
export interface ConnectUrl {
  url: string;
}

export type TemplateParam = "business_name" | "customer_name" | "message_text";
export interface TemplateConfig {
  name: string;
  language: string;
  params?: TemplateParam[];
}
export interface WhatsAppChannel {
  id: string;
  phone_number_id: string;
  display_phone: string | null;
  status: "active" | "error" | "disabled" | "pending";
  last_error: string | null;
  last_error_at: string | null;
  templates: { missed_call_greeting?: TemplateConfig; reengagement?: TemplateConfig };
}
export interface WhatsAppStatus {
  provider: "simulated" | "whatsapp_cloud";
  enabled: boolean;
  credentials_configured: boolean;
  api_version: string;
  webhook_path: string;
  channel: WhatsAppChannel | null;
}

export interface TelephonyProvider {
  name: string;
  configured: boolean;
  webhook_path: string;
  ip_allowlist: boolean;
  api_verification: boolean;
}
export interface TelephonyNumber {
  id: string;
  phone: string;
  provider: string;
  label: string | null;
  status: string;
}
export interface FollowupConsent {
  confirmed: boolean;
  confirmed_at: string | null;
  basis: string | null;
}
export interface TelephonyStatus {
  providers: TelephonyProvider[];
  numbers: TelephonyNumber[];
  consent: FollowupConsent;
  default_region: string;
  messaging_enabled: boolean;
}
export interface CallRecord {
  id: string;
  provider: string;
  direction: string;
  from_phone: string | null;
  to_phone: string | null;
  status: "ringing" | "answered" | "completed" | "missed" | "no_answer" | "busy" | "failed" | "unknown";
  raw_status: string | null;
  is_missed: boolean;
  duration_seconds: number | null;
  lead_id: string | null;
  followup_status: string | null;
  created_at: string;
}

export type PlanCode = "starter" | "growth" | "pro";
export interface BillingPlan {
  code: PlanCode;
  name: string;
  tagline: string;
  price_paise: number;
  currency: string;
  period: string;
  limits: { leads_per_month: number; ai_replies_per_month: number; phone_numbers: number };
  features: string[];
  purchasable: boolean;
}
export interface BillingCatalog {
  plans: BillingPlan[];
  trial_days: number;
  trial_plan: PlanCode;
  /** What a trial may use (every feature of the trial plan, its own small allowances). Optional: a cached or older API response may lack it. */
  trial_limits?: { leads_per_month: number; ai_replies_per_month: number; phone_numbers: number };
}
export interface BillingSubscription {
  plan_code: PlanCode;
  status: string;
  state: "trialing" | "active" | "past_due" | "cancelling" | "locked" | "unenforced";
  allowed: boolean;
  reason: string | null;
  trial_ends_at: string | null;
  trial_days_left: number | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  pending_plan_code: PlanCode | null;
  has_provider_subscription: boolean;
  usage: Array<{ metric: string; used: number; limit: number }>;
  features: string[];
  billing_configured: boolean;
}
export interface BillingCheckout {
  provider_subscription_id: string;
  short_url: string | null;
  key_id: string;
}
export interface PaymentRecord {
  id: string;
  amount: number;
  currency: string;
  status: "captured" | "failed" | "refunded" | "pending";
  method: string | null;
  failure_reason: string | null;
  occurred_at: string;
}
export interface InvoiceRecord {
  id: string;
  invoice_number: string | null;
  status: string;
  amount: number;
  tax_amount: number | null;
  currency: string;
  billing_start: string | null;
  billing_end: string | null;
  hosted_url: string | null;
  issued_at: string | null;
}

export interface AppNotification {
  id: string;
  type: string;
  title: string;
  body: string | null;
  data: { lead_id?: string; conversation_id?: string; appointment_id?: string } & Record<string, unknown>;
  read_at: string | null;
  created_at: string;
}
export interface NotificationList {
  items: AppNotification[];
  unread: number; // across the whole business, not only the items returned
}

/** What missed calls turned into. The rupee figures are estimates and are null until a job value is set. */
export interface RevenueSummary {
  days: number;
  currency: string;
  average_job_value_paise: number | null;
  missed_call_leads: number;
  booked: number;
  completed: number;
  estimated_paise: number | null;
  confirmed_paise: number | null;
}

export interface MissedHours {
  days: number;
  timezone: string;
  total: number;
  outside_hours: number | null;
  grid: number[][]; // 7 weekdays (Monday first) x 24 hours, in the business time zone
  busiest: { weekday: number; day: string; start_hour: number; count: number } | null;
  suggestion: string | null;
}

export type ActionKind = "urgent" | "needs_person" | "approve_booking" | "qualified_waiting" | "gone_quiet";
export interface ActionItem {
  kind: ActionKind;
  priority: number;
  title: string;
  detail: string;
  since: string | null;
  lead_id: string | null;
  conversation_id: string | null;
  appointment_id: string | null;
}
export interface ActionList {
  total: number;
  items: ActionItem[];
}

/** A suggestion for the owner to edit. It has not been sent. */
export interface ReplyDraft {
  draft: string;
  sent: boolean;
}

export interface AuditEvent {
  id: string;
  action: string;
  actor_role: string | null;
  actor_user_id: string | null;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

/** How many rows a customer-erasure request removed, by table. */
export interface ErasureOut {
  leads: number;
  conversations: number;
  messages: number;
  appointments: number;
  calls: number;
  notifications: number;
}

/** Counted from the business's own records. */
export interface MeasuredSummary {
  missed_calls: number;
  followed_up: number;
  replied: number;
  qualified: number;
  appointments: number;
  open_hot_without_appointment: number;
  top_service: string | null;
  top_service_count: number;
  peak_customer_window: { start_hour: number; messages: number } | null;
  avg_first_response_seconds: number | null;
}
export interface BusinessSummary {
  days: number;
  timezone: string;
  measured: MeasuredSummary;
  /** Sentences produced by fixed rules from the measured numbers; each names the fields it is based on. */
  interpretation: { text: string; basis: string[] }[];
  interpretation_source: "rules";
}

// -------------------------------------------------------------------------------- AI Voice (Phase I)

/** A VoiceCallStatus value from the backend (app.integrations.voice.base.VoiceCallStatus). */
export type VoiceCallStatus =
  | "ringing"
  | "in_progress"
  | "completed"
  | "no_answer"
  | "busy"
  | "failed"
  | "transferred"
  | "unknown";

/** The five outcomes app.services.voice.analytics.call_summary can produce - never a raw AI value. */
export type AiOutcome = "qualified" | "not_qualified" | "human_handoff" | "appointment" | "follow_up_required";

export interface VoiceCall {
  id: string;
  lead_id: string | null;
  conversation_id: string | null;
  customer_name: string | null;
  phone: string | null;
  status: VoiceCallStatus;
  direction: string;
  duration_seconds: number;
  intent: string | null;
  lead_status: LeadStatus | null;
  qualification_status: QualificationStatus | null;
  appointment_outcome: string | null;
  ai_outcome: AiOutcome | null;
  human_transfer: boolean;
  started_at: string;
  ended_at: string | null;
}
export interface VoiceCallDetail extends VoiceCall {
  location: string | null;
  preferred_date: string | null;
  preferred_time: string | null;
  urgency: string | null;
  customer_turns: number;
  ai_turns: number;
  messages: Message[];
}
export interface VoiceStatus {
  configured: boolean;
  ai_enabled: boolean;
  owner_phone_set: boolean;
  active: boolean;
  reason: "no_voice_number" | "ai_disabled" | null;
}
export interface VoiceOutcomeCounts {
  qualified: number;
  not_qualified: number;
  human_handoff: number;
  appointment: number;
  follow_up_required: number;
}
export interface VoiceAnalytics {
  days: number;
  total_calls: number;
  completed_calls: number;
  failed_calls: number;
  human_transfers: number;
  qualified_leads: number;
  appointments: number;
  avg_duration_seconds: number | null;
  calls_per_day: { day: string; count: number }[];
  outcomes: VoiceOutcomeCounts;
}

// ---------------------------------------------------------------- Public Directory
export interface PublicBusiness {
  id: string;
  business_id: string;
  slug: string | null;
  display_name: string;
  industry: string;
  industry_label: string;
  industry_slug: string;
  description: string | null;
  address: string | null;
  area: string | null;
  city: string | null;
  latitude: number | null;
  longitude: number | null;
  public_phone: string | null;
  public_whatsapp: string | null;
  distance_km: number | null;
  working_hours: WorkingHours | null;
  services: ServiceItem[] | null;
  avg_rating: number | null;
  review_count: number;
}

export interface BusinessReview {
  id: string;
  reviewer_name: string | null;
  rating: number;
  review_text: string | null;
  is_verified: boolean;
  created_at: string;
}

export interface ReviewsResult {
  items: BusinessReview[];
  avg_rating: number | null;
  count: number;
}
export interface DirectoryResult {
  items: PublicBusiness[];
  total: number;
  has_more: boolean;
}

export interface PublicListing {
  id: string;
  listing_status: "pending" | "approved" | "suspended" | "rejected";
  listing_enabled: boolean;
  display_name: string | null;
  description: string | null;
  address: string | null;
  area: string | null;
  city: string | null;
  pincode: string | null;
  latitude: number | null;
  longitude: number | null;
  public_phone: string | null;
  public_whatsapp: string | null;
  slug: string | null;
}

