"use client";

import useSWR, { type SWRConfiguration } from "swr";
import { apiFetch, ApiError } from "@/lib/api/client";
import type {
  Appointment,
  AppointmentStatus,
  Availability,
  Business,
  CalendarStatus,
  Conversation,
  DashboardSummary,
  Lead,
  LeadStatus,
  Stage,
  Me,
  Message,
  Page,
  Settings,
  TelephonyStatus,
  CallRecord,
  BillingCatalog,
  BillingSubscription,
  InvoiceRecord,
  PaymentRecord,
  WhatsAppStatus,
  NotificationList,
  RevenueSummary,
  MissedHours,
  ActionList,
  AuditEvent,
  BusinessSummary,
  VoiceCall,
  VoiceCallDetail,
  VoiceStatus,
  VoiceAnalytics,
  PublicListing,
} from "@/lib/api/types";

type Query = Record<string, string | number | boolean | null | undefined>;

/** Lists also refresh in the background as a safety net: rarely while the live stream works, often when it does not. */
import { LIVE_REFRESH_MS } from "@/lib/realtime";

export { LIVE_REFRESH_MS };

function useApi<T>(path: string | null, query?: Query, config?: SWRConfiguration<T, ApiError>) {
  return useSWR<T, ApiError>(
    path ? [path, query ?? null] : null,
    ([p, q]: [string, Query | null]) => apiFetch<T>(p, { query: q ?? undefined }),
    { shouldRetryOnError: false, ...config },
  );
}

export const useMe = () => useApi<Me>("/me");
export const useBusiness = () => useApi<Business>("/businesses/current");
export const useSettings = () => useApi<Settings>("/settings");

export const useDashboard = () =>
  useApi<DashboardSummary>("/dashboard/summary", undefined, { refreshInterval: LIVE_REFRESH_MS });

export interface LeadFilters {
  status?: LeadStatus | "";
  stage?: Stage | "";
  q?: string;
  limit: number;
  offset: number;
}
export const useLeads = (filters: LeadFilters) =>
  useApi<Page<Lead>>("/leads", { ...filters }, { refreshInterval: LIVE_REFRESH_MS, keepPreviousData: true });

export const useLead = (id: string | undefined) =>
  useApi<Lead>(id ? `/leads/${id}` : null, undefined, { refreshInterval: LIVE_REFRESH_MS });

export const useConversations = () =>
  useApi<Page<Conversation>>("/conversations", { limit: 100 }, { refreshInterval: LIVE_REFRESH_MS });

export const useConversation = (id: string | undefined) =>
  useApi<Conversation>(id ? `/conversations/${id}` : null, undefined, { refreshInterval: LIVE_REFRESH_MS });

export const useMessages = (id: string | undefined) =>
  useApi<Message[]>(id ? `/conversations/${id}/messages` : null, undefined, {
    refreshInterval: LIVE_REFRESH_MS,
  });

export const useCalendarStatus = () => useApi<CalendarStatus>("/integrations/calendar");

export interface AppointmentFilters {
  status?: AppointmentStatus | "";
  lead_id?: string;
  upcoming?: boolean;
  limit: number;
  offset: number;
}
export const useAppointments = (filters: AppointmentFilters, enabled = true) =>
  useApi<Page<Appointment>>(enabled ? "/appointments" : null, { ...filters }, {
    refreshInterval: LIVE_REFRESH_MS,
    keepPreviousData: true,
  });

/** Open times from the backend (working hours + calendar + existing appointments). Never cached long. */
export const useAvailability = (enabled: boolean, leadId?: string) =>
  useApi<Availability>(enabled ? "/availability" : null, { lead_id: leadId, max_slots: 8 }, {
    revalidateOnFocus: false,
  });

/** SWR keys that must refresh after any appointment change. */
export const APPOINTMENT_KEYS = ["/appointments", "/availability", "/leads", "/dashboard/summary", "/conversations"];

export const useWhatsAppStatus = () => useApi<WhatsAppStatus>("/integrations/whatsapp");

export const useTelephony = () => useApi<TelephonyStatus>("/integrations/telephony");
export const useCalls = (limit = 8) =>
  useApi<Page<CallRecord>>("/calls", { limit }, { refreshInterval: LIVE_REFRESH_MS });

export const useBillingPlans = () => useApi<BillingCatalog>("/billing/plans");
export const useBillingSubscription = (refreshMs?: number) =>
  useApi<BillingSubscription>("/billing/subscription", undefined, {
    refreshInterval: refreshMs ?? 30_000,
  });
export const usePayments = () => useApi<Page<PaymentRecord>>("/billing/payments", { limit: 25 });
export const useInvoices = () => useApi<Page<InvoiceRecord>>("/billing/invoices", { limit: 25 });

/** Recent missed calls only (the API caps a page at 100). Dates are filtered in the browser. */
export const useMissedCalls = (limit = 100) =>
  useApi<Page<CallRecord>>("/calls", { missed_only: true, limit, offset: 0 }, { refreshInterval: LIVE_REFRESH_MS });

/** The 100 most recent leads: enough for the dashboard, missed-calls and analytics views. */
export const useRecentLeads = () =>
  useApi<Page<Lead>>("/leads", { limit: 100, offset: 0 }, { refreshInterval: LIVE_REFRESH_MS });

/** The team's in-app notifications (newest first) and how many are unread. */
export const useNotifications = () =>
  useApi<NotificationList>("/notifications", { limit: 15 }, { refreshInterval: LIVE_REFRESH_MS });

/** Estimated revenue recovered from missed calls (server-side, so it is not limited to the latest page of leads). */
export const useRevenue = (days: number) => useApi<RevenueSummary>("/insights/revenue", { days });

/** Missed calls by weekday and hour in the business's time zone. */
export const useMissedHours = (days: number) => useApi<MissedHours>("/insights/missed-hours", { days });

/** The short ranked list of things that need a person right now. */
export const useActions = () =>
  useApi<ActionList>("/insights/actions", undefined, { refreshInterval: LIVE_REFRESH_MS });

/** The business's audit trail (owners and admins only: the API answers 403 to anyone else). */
export const useAudit = (enabled: boolean) => useApi<Page<AuditEvent>>(enabled ? "/audit" : null, { limit: 20 });

/** What happened in the last `days` days (measured) and a rule-based reading of it. */
export const useBusinessSummary = (days: number) =>
  useApi<BusinessSummary>("/insights/summary", { days }, { refreshInterval: LIVE_REFRESH_MS });

// -------------------------------------------------------------------------------- AI Voice (Phase I)

export const useVoiceCalls = (limit = 25, offset = 0) =>
  useApi<Page<VoiceCall>>("/voice/calls", { limit, offset }, { refreshInterval: LIVE_REFRESH_MS, keepPreviousData: true });

export const useVoiceCall = (id: string | undefined) =>
  useApi<VoiceCallDetail>(id ? `/voice/calls/${id}` : null, undefined, { refreshInterval: LIVE_REFRESH_MS });

export const useVoiceStatus = () => useApi<VoiceStatus>("/voice/status", undefined, { refreshInterval: LIVE_REFRESH_MS });

export const useVoiceAnalytics = (days: number) => useApi<VoiceAnalytics>("/voice/analytics", { days });

// -------------------------------------------------------------------------------- Public Listing (settings)
export const usePublicListing = () => useApi<PublicListing>("/listing");
