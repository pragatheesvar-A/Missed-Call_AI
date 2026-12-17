import { apiFetch } from "@/lib/api/client";
import { safeHttpsUrl } from "@/lib/safe-url";
import type { BillingCheckout, PlanCode } from "@/lib/api/types";

const SCRIPT_URL = "https://checkout.razorpay.com/v1/checkout.js";

interface RazorpayCheckout {
  open: () => void;
}
type RazorpayConstructor = new (options: Record<string, unknown>) => RazorpayCheckout;

function loadCheckoutScript(): Promise<RazorpayConstructor | null> {
  const existing = (window as unknown as { Razorpay?: RazorpayConstructor }).Razorpay;
  if (existing) return Promise.resolve(existing);
  return new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = SCRIPT_URL;
    script.async = true;
    script.onload = () => resolve((window as unknown as { Razorpay?: RazorpayConstructor }).Razorpay ?? null);
    script.onerror = () => resolve(null);
    document.body.appendChild(script);
  });
}

/**
 * Asks the backend to create the Razorpay subscription, then opens Razorpay's payment window.
 *
 * The success callback deliberately does NOT tell the backend anything: the browser's word that a
 * payment happened is never used. `onFinished` only means "the window closed": the caller should then
 * re-read the subscription, which changes only when Razorpay's verified webhook reaches the server.
 */
export async function startCheckout(plan: PlanCode, businessName: string, onFinished: () => void): Promise<void> {
  const checkout = await apiFetch<BillingCheckout>("/billing/subscribe", { method: "POST", body: { plan } });
  const Razorpay = await loadCheckoutScript();
  if (!Razorpay) {
    // The script could not load (blocked, offline): Razorpay's hosted page does the same job.
    const hosted = safeHttpsUrl(checkout.short_url);
    if (hosted) window.location.assign(hosted);
    return;
  }
  new Razorpay({
    key: checkout.key_id,
    subscription_id: checkout.provider_subscription_id,
    name: businessName,
    description: "MissedCall AI subscription",
    handler: () => onFinished(), // ignore the payload: it is not proof of anything
    modal: { ondismiss: () => onFinished() },
  }).open();
}
