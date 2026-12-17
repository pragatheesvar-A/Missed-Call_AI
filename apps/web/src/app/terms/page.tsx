import type { Metadata } from "next";
import { LegalPage, Section } from "@/components/legal/legal-page";

export const metadata: Metadata = {
  title: "Terms",
  description: "The terms for using MissedCall AI.",
};

export default function TermsPage() {
  return (
    <LegalPage title="Terms of service" updated="21 September 2026">
      <Section title="The service">
        <p>
          MissedCall AI replies to your unanswered callers, collects their details and helps book appointments. Plans, prices, limits and
          features are shown on the <a className="underline" href="/pricing">pricing page</a>.
        </p>
      </Section>
      <Section title="Your account">
        <p>
          You must give accurate information, keep your sign-in secure, and are responsible for what happens under your account and for the
          people you invite. You must be able to enter a binding contract for your business.
        </p>
      </Section>
      <Section title="Free trial, payment and cancellation">
        <ul className="list-disc space-y-1 pl-5">
          <li>New accounts get a free trial with no card. When it ends, you must subscribe to keep using the service.</li>
          <li>Plans are billed monthly in Indian rupees through Razorpay. Your plan changes only after Razorpay confirms the payment.</li>
          <li>Whether a displayed price includes GST is stated at checkout and on your invoice.</li>
          <li>You can cancel at any time. You keep access until the end of the period you have paid for. Payments already made are not refunded unless the law requires it.</li>
          <li>If a payment fails, access continues for a short grace period and then pauses until payment succeeds.</li>
          <li>Each plan has monthly limits (new leads and assistant replies). At the limit the assistant stops replying until the next month or an upgrade.</li>
        </ul>
      </Section>
      <Section title="Acceptable use">
        <p>
          You will contact only people you are allowed to contact, will follow WhatsApp, telecom and marketing rules that apply to you, will
          honour requests to stop, and will not use the service for spam, fraud, harassment or anything unlawful.
        </p>
      </Section>
      <Section title="The AI assistant">
        <p>
          Replies are written by an AI model and can be wrong or incomplete. The assistant is set to avoid promising prices or times you
          have not approved and to hand over to you on request or in emergencies, but you remain responsible for your customer relationships and for reviewing
          bookings. Do not rely on it for emergencies.
        </p>
      </Section>
      <Section title="Your data">
        <p>
          You keep ownership of your data. We process it as described in the <a className="underline" href="/privacy">privacy notice</a>, and
          you can delete it from your account.
        </p>
      </Section>
      <Section title="Availability and liability">
        <p>
          We work to keep the service running but rely on providers we do not control (telephony, WhatsApp, AI, calendar, payments), and
          cannot promise it will be uninterrupted. To the extent the law allows, our liability is limited to the fees you paid in the three
          months before the claim, and we are not liable for lost business or indirect loss.
        </p>
      </Section>
      <Section title="Ending the service">
        <p>
          We may suspend an account that breaks these terms or puts others at risk. You can close your account at any time.
        </p>
      </Section>
      <Section title="Changes and law">
        <p>
          We will tell you about material changes before they apply. These terms are governed by the laws of India; disputes go to the
          courts at the location of the operating company, once it is named here.
        </p>
      </Section>
    </LegalPage>
  );
}
