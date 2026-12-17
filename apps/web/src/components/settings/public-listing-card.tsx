"use client";

import { useState } from "react";
import { apiFetch, describeError } from "@/lib/api/client";
import { usePublicListing } from "@/lib/api/hooks";
import type { PublicListing } from "@/lib/api/types";
import { cx, Input, Textarea } from "@/components/ui/primitives";

interface Props {
  canEdit: boolean;
}

const STATUS_LABELS: Record<string, { label: string; color: string }> = {
  pending:   { label: "Pending Review",   color: "bg-amber-50 text-amber-700 ring-amber-200" },
  approved:  { label: "Approved",         color: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  suspended: { label: "Suspended",        color: "bg-red-50 text-red-700 ring-red-200" },
  rejected:  { label: "Rejected",         color: "bg-slate-100 text-slate-500 ring-slate-200" },
};

export function PublicListingCard({ canEdit }: Props) {
  const { data, mutate } = usePublicListing();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<Partial<PublicListing> | null>(null);
  const [editing, setEditing] = useState(false);

  const listing = data;

  async function save() {
    if (!form) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await apiFetch<PublicListing>("/listing", { method: "PATCH", body: form });
      await mutate(updated, { revalidate: false });
      setForm(null);
      setEditing(false);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setSaving(false);
    }
  }

  async function toggleEnabled() {
    setSaving(true);
    setError(null);
    try {
      const updated = await apiFetch<PublicListing>("/listing", {
        method: "PATCH",
        body: { listing_enabled: !listing?.listing_enabled },
      });
      await mutate(updated, { revalidate: false });
    } catch (e) {
      setError(describeError(e));
    } finally {
      setSaving(false);
    }
  }

  const st = STATUS_LABELS[listing?.listing_status ?? "pending"] ?? STATUS_LABELS.pending;

  return (
    <div className="rounded-2xl border border-line bg-white shadow-card p-5 space-y-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="font-semibold text-slate-800">Public Directory Listing</h2>
          <p className="mt-0.5 text-sm text-slate-500">Let customers find your business on MissedCall AI&apos;s service directory.</p>
        </div>
        {listing && (
          <span className={cx("text-xs font-semibold px-2 py-0.5 rounded-full ring-1 ring-inset shrink-0", st.color)}>
            {st.label}
          </span>
        )}
      </div>

      {/* Toggle */}
      {canEdit && listing && (
        <div className="flex items-center justify-between rounded-xl bg-slate-50 border border-line px-4 py-3">
          <div>
            <p className="text-sm font-medium text-slate-800">Show in directory</p>
            <p className="text-xs text-slate-500 mt-0.5">Customers can discover and contact you</p>
          </div>
          <button
            type="button"
            disabled={saving}
            onClick={toggleEnabled}
            className={cx(
              "relative h-6 w-11 rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400",
              listing.listing_enabled ? "bg-indigo-600" : "bg-slate-200",
              saving && "opacity-50 cursor-not-allowed",
            )}
            aria-checked={listing.listing_enabled}
            role="switch"
          >
            <span
              className={cx(
                "absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform",
                listing.listing_enabled ? "translate-x-5" : "translate-x-0",
              )}
            />
          </button>
        </div>
      )}

      {/* Current info summary */}
      {listing && !editing && (
        <div className="space-y-2 text-sm text-slate-700">
          {listing.display_name && <p><span className="text-slate-400">Name:</span> {listing.display_name}</p>}
          {listing.city && <p><span className="text-slate-400">City:</span> {listing.city}{listing.area ? ` · ${listing.area}` : ""}</p>}
          {listing.public_phone && <p><span className="text-slate-400">Phone:</span> {listing.public_phone}</p>}
          {listing.slug && (
            <p><span className="text-slate-400">URL:</span>{" "}
              <a href={`/business/${listing.slug}`} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline">
                /business/{listing.slug}
              </a>
            </p>
          )}
          {listing.latitude && listing.longitude && (
            <p className="text-xs text-slate-400">📍 Location pinned ({listing.latitude.toFixed(4)}, {listing.longitude.toFixed(4)})</p>
          )}
        </div>
      )}

      {/* Edit form */}
      {editing && canEdit && (
        <div className="space-y-3">
          <Field label="Public name" hint="Shown to customers (defaults to business name)">
            <Input type="text" placeholder="e.g. Rajan AC Services"
              value={(form?.display_name ?? listing?.display_name) ?? ""}
              onChange={(e) => setForm((f) => ({ ...f, display_name: e.target.value }))} />
          </Field>
          <Field label="Description" hint="Short description visible on your profile">
            <Textarea rows={3} className="resize-none" placeholder="Fast AC repair and servicing in Coimbatore…"
              value={(form?.description ?? listing?.description) ?? ""}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="City">
              <Input type="text" placeholder="Chennai" value={(form?.city ?? listing?.city) ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, city: e.target.value }))} />
            </Field>
            <Field label="Area / Locality">
              <Input type="text" placeholder="Gandhipuram" value={(form?.area ?? listing?.area) ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, area: e.target.value }))} />
            </Field>
          </div>
          <Field label="Address" hint="Street address shown on your profile">
            <Input type="text" placeholder="12, Main Road, Coimbatore" value={(form?.address ?? listing?.address) ?? ""}
              onChange={(e) => setForm((f) => ({ ...f, address: e.target.value }))} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Public phone" hint="Number customers will call">
              <Input type="tel" placeholder="+91 98765 43210" value={(form?.public_phone ?? listing?.public_phone) ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, public_phone: e.target.value }))} />
            </Field>
            <Field label="WhatsApp number">
              <Input type="tel" placeholder="+91 98765 43210" value={(form?.public_whatsapp ?? listing?.public_whatsapp) ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, public_whatsapp: e.target.value }))} />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Latitude" hint="For map pin">
              <Input type="number" placeholder="11.0168" value={(form?.latitude ?? listing?.latitude)?.toString() ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, latitude: e.target.value ? parseFloat(e.target.value) : undefined }))} />
            </Field>
            <Field label="Longitude">
              <Input type="number" placeholder="76.9558" value={(form?.longitude ?? listing?.longitude)?.toString() ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, longitude: e.target.value ? parseFloat(e.target.value) : undefined }))} />
            </Field>
          </div>
          <Field label="URL slug" hint="Your profile URL: missedcallai.in/business/your-slug">
            <Input type="text" placeholder="rajan-ac-services" value={(form?.slug ?? listing?.slug) ?? ""}
              onChange={(e) => setForm((f) => ({ ...f, slug: e.target.value }))} />
          </Field>
        </div>
      )}

      {error && <p className="text-sm text-red-600 bg-red-50 rounded-xl px-3 py-2">{error}</p>}

      {canEdit && (
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <>
              <button type="button" onClick={save} disabled={saving || !form}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50 transition">
                {saving ? "Saving…" : "Save listing"}
              </button>
              <button type="button" onClick={() => { setEditing(false); setForm(null); }}
                className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 transition">
                Cancel
              </button>
            </>
          ) : (
            <>
              <button type="button" onClick={() => setEditing(true)}
                className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-600 hover:bg-slate-50 transition">
                Edit listing info
              </button>
              {listing?.slug && (
                <a href={`/business/${listing.slug}`} target="_blank" rel="noopener noreferrer"
                  className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-100 transition">
                  View Public Listing →
                </a>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label className="block text-xs font-semibold text-slate-700">{label}</label>
      {hint && <p className="text-xs text-slate-400">{hint}</p>}
      {children}
    </div>
  );
}
