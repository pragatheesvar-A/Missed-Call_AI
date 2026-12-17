"use client";

import { BillingPanel } from "@/components/billing/billing-panel";
import { PageHeader } from "@/components/ui/primitives";
import { useBusiness, useMe } from "@/lib/api/hooks";

export default function BillingPage() {
  const { data: me } = useMe();
  const business = useBusiness();
  const role = me?.memberships[0]?.role;
  return (
    <>
      <PageHeader title="Billing" description="Your plan, usage and payment history." />
      <BillingPanel canManage={role === "owner" || role === "admin"} businessName={business.data?.name ?? "MissedCall AI"} />
    </>
  );
}
