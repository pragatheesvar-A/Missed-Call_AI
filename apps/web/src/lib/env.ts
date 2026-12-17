// NEXT_PUBLIC_* values are inlined at build time and are visible to every visitor.
// Only public, non-secret values may be read here (Supabase URL + anon key, API URL).

export interface PublicEnv {
  supabaseUrl: string;
  supabaseAnonKey: string;
  apiBaseUrl: string;
}

export function getEnv(): PublicEnv {
  // Each variable must be referenced statically so Next can inline it.
  const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL;

  const missing = [
    !supabaseUrl && "NEXT_PUBLIC_SUPABASE_URL",
    !supabaseAnonKey && "NEXT_PUBLIC_SUPABASE_ANON_KEY",
    !apiBaseUrl && "NEXT_PUBLIC_API_BASE_URL",
  ].filter(Boolean);
  if (missing.length > 0) {
    throw new Error(`Missing environment variables: ${missing.join(", ")} (see apps/web/.env.example)`);
  }
  return {
    supabaseUrl: supabaseUrl!,
    supabaseAnonKey: supabaseAnonKey!,
    apiBaseUrl: apiBaseUrl!.replace(/\/+$/, ""),
  };
}

/** Shows development-only buttons (demo data, simulated missed call). The API refuses them in production regardless. */
export const devToolsEnabled = process.env.NEXT_PUBLIC_ENABLE_DEV_TOOLS === "true";
