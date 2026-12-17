"use client";

import { mutate } from "swr";

/**
 * Drops every cached response. Without this, switching accounts on the same tab (sign out, sign in as
 * someone else) can flash the previous account's data for a moment: the SWR cache is a module-level
 * store shared by the whole app, so it survives a client-side navigation between /login and /dashboard.
 * Measured: ~2% of frames in the instant after sign-in still showed the previous business's name.
 * Call this right after `auth.signOut()` and again right before redirecting a freshly signed-in user in,
 * so neither the old account's stale data nor a race with the new account's first fetch can render.
 */
export function clearSessionCache(): void {
  void mutate(() => true, undefined, { revalidate: false });
}
