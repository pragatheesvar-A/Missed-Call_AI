import type { Metadata } from "next";
import { LegalPage, Section } from "@/components/legal/legal-page";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What MissedCall AI collects, why, who else handles it, and how to have it deleted.",
};

export default function PrivacyPage() {
  return (
    <LegalPage title="Privacy notice" updated="21 September 2026">
      <Section title="Who this covers">
        <p>
          MissedCall AI is used by businesses (&quot;you&quot;) to reply to customers who called and were not answered. Two groups of
          people&apos;s data pass through it: <strong>your account</strong> (you and your team) and <strong>your customers</strong> (the
          people who called or messaged you). For your customers&apos; data, you decide why it is used and we process it on your behalf.
        </p>
      </Section>
      <Section title="What we collect">
        <ul className="list-disc space-y-1 pl-5">
          <li>Your account: e-mail address, name, business name, business hours, services and the settings you choose.</li>
          <li>Your customers: phone number, the messages exchanged with the assistant, the name, service, location and preferred time they gave, and the appointments booked.</li>
          <li>Call records: the caller&apos;s number, time and whether the call was missed. Call audio is not recorded or stored.</li>
          <li>Billing: the plan, payment status and invoices. Card, UPI and bank details are entered on Razorpay&apos;s page and are never seen or stored by us.</li>
        </ul>
      </Section>
      <Section title="Why we use it">
        <p>
          To reply to callers, qualify leads, book appointments, show you your dashboard, alert you, and bill you. Customer messages
          are sent to an AI model to write the reply. We do not sell personal data and do not use your customers&apos; messages for advertising.
        </p>
      </Section>
      <Section title="Who else handles it">
        <p>We use these providers to run the service. Each receives only what its job needs:</p>
        <ul className="list-disc space-y-1 pl-5">
          <li>Supabase: database and sign-in.</li>
          <li>Anthropic: the AI model that writes replies (receives the conversation text).</li>
          <li>Meta (WhatsApp Business): delivers messages, if you connect WhatsApp.</li>
          <li>Exotel: telephony and missed-call events, if you connect a number.</li>
          <li>Google: calendar booking, if you connect your calendar.</li>
          <li>Razorpay: subscription payments.</li>
          <li>Our hosting provider, and an error-monitoring service if enabled (configured to leave out phone numbers and e-mail addresses).</li>
        </ul>
      </Section>
      <Section title="How long we keep it">
        <p>
          Conversations and leads are kept until you delete them. Webhook delivery records are deleted after 90 days and call logs after
          two years. You can erase a customer, with their lead, conversations, messages and appointments, at any time from your account
          (business admins only). Billing records may be kept longer where the law requires it.
        </p>
      </Section>
      <Section title="Your customers and consent">
        <p>
          You are responsible for having a lawful basis to contact people who called you, and for honouring requests to stop. A customer
          who replies STOP on WhatsApp is not messaged again. Automatic follow-up of missed calls is off until you confirm the caller consent
          setting in your account.
        </p>
      </Section>
      <Section title="Your rights">
        <p>
          You can ask to see, correct or delete your personal data, or withdraw consent, by contacting us using the details below. Customers
          of a business should first ask that business; we will help it act on the request.
        </p>
      </Section>
      <Section title="Security">
        <p>
          Data is encrypted in transit, each business can only reach its own data, and third-party credentials you connect are stored
          encrypted. No system is perfectly secure; if a breach affects you we will tell you as the law requires.
        </p>
      </Section>
      <Section title="Changes">
        <p>We will update this page when the service changes and show the date above.</p>
      </Section>
    </LegalPage>
  );
}
