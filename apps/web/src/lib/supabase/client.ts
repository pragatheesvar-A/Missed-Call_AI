import { createBrowserClient } from "@supabase/ssr";
import type { SupabaseClient } from "@supabase/supabase-js";
import { getEnv } from "@/lib/env";

let client: SupabaseClient | undefined;

/** Browser Supabase client (anon key only). Created lazily so importing never throws at build time. */
export function getSupabaseBrowser(): SupabaseClient {
  if (!client) {
    const { supabaseUrl, supabaseAnonKey } = getEnv();
    client = createBrowserClient(supabaseUrl, supabaseAnonKey);
  }
  return client;
}
