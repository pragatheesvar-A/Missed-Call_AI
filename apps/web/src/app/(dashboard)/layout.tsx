"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { SWRConfig } from "swr";
import { AppShell } from "@/components/layout/app-shell";
import { ErrorState, LoadingBlock } from "@/components/ui/primitives";
import { useMe } from "@/lib/api/hooks";
import { getSupabaseBrowser } from "@/lib/supabase/client";

/** SWR defaults for every dashboard hook.
 *  revalidateOnFocus: false — prevents mass refetch every time a button click or modal focus
 *  change triggers a focus event, which was the primary cause of the "slow click" feel.
 *  dedupingInterval: 2000 — a burst of identical hook mounts within 2 s shares one request.
 */
const SWR_CONFIG = {
  revalidateOnFocus: false,
  revalidateOnReconnect: true,
  dedupingInterval: 2000,
  shouldRetryOnError: false,
  errorRetryCount: 2,
} as const;

/** Gate for every signed-in page: needs a valid session and a business. */
export default function DashboardLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data: me, error, isLoading, mutate } = useMe();
  const hasBusiness = !!me && me.memberships.length > 0;

  useEffect(() => {
    if (error?.status === 401) {
      void getSupabaseBrowser()
        .auth.signOut()
        .finally(() => router.replace("/login"));
    } else if (me && me.memberships.length === 0) {
      router.replace("/onboarding");
    }
  }, [error, me, router]);

  if (isLoading || (!error && !hasBusiness)) return <LoadingBlock label="Loading your workspace…" />;
  if (error && error.status !== 401) return <ErrorState error={error} onRetry={() => mutate()} />;
  if (!me || !hasBusiness) return <LoadingBlock />;

  return (
    <SWRConfig value={SWR_CONFIG}>
      <AppShell businessName={me.memberships[0].business_name} email={me.user.email}>
        {children}
      </AppShell>
    </SWRConfig>
  );
}
