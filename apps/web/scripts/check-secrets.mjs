// Fails if anything secret ended up in the browser bundle or is read from a non-public env var.
//
//   npm run build && npm run check:secrets
//
// Checks:
//   1. Every file under .next/static (what browsers download) for
//      - the literal values of backend secrets found in ../api/.env or the process environment
//      - Supabase secret keys (sb_secret_...) and JWTs whose role claim is service_role
//   2. Source files for process.env reads that are not NEXT_PUBLIC_* (would be undefined in the
//      browser anyway, but signals a secret being wired into client code).

import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const staticDir = join(root, ".next", "static");
const problems = [];

if (!existsSync(staticDir)) {
  console.error("No build output found. Run `npm run build` first.");
  process.exit(2);
}

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });
}

// Secret values worth searching for (never printed).
const SECRET_KEYS = [
  "SUPABASE_JWT_SECRET", "SUPABASE_SERVICE_ROLE_KEY", "WEBHOOK_SIGNING_SECRET", "ANTHROPIC_API_KEY",
  "ENCRYPTION_KEY", "DATABASE_URL", "N8N_SHARED_SECRET", "GOOGLE_CLIENT_SECRET", "META_APP_SECRET",
  "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN",
  "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET", "EXOTEL_WEBHOOK_TOKEN", "EXOTEL_WEBHOOK_TOKEN_PREVIOUS", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "TELEPHONY_MOCK_SECRET",
];
const secretValues = new Map();
const apiEnvPath = resolve(root, "..", "api", ".env");
const fileEnv = existsSync(apiEnvPath)
  ? Object.fromEntries(
      readFileSync(apiEnvPath, "utf8")
        .split(/\r?\n/)
        .filter((l) => l && !l.startsWith("#") && l.includes("="))
        .map((l) => [l.slice(0, l.indexOf("=")).trim(), l.slice(l.indexOf("=") + 1).trim()]),
    )
  : {};
for (const key of SECRET_KEYS) {
  const value = process.env[key] || fileEnv[key];
  if (value && value.length >= 8) secretValues.set(key, value);
}

const jwtRe = /eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}/g;
const files = walk(staticDir).filter((f) => /\.(js|css|html|json|map)$/.test(f));

for (const file of files) {
  const body = readFileSync(file, "utf8");
  const rel = file.slice(root.length + 1);
  for (const [key, value] of secretValues) {
    if (body.includes(value)) problems.push(`${key} value found in ${rel}`);
  }
  if (/sb_secret_[A-Za-z0-9_-]{20,}/.test(body)) problems.push(`Supabase secret key found in ${rel}`);
  for (const token of body.match(jwtRe) ?? []) {
    try {
      const { role } = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString());
      if (role === "service_role") problems.push(`service_role JWT found in ${rel}`);
    } catch {
      // not a JWT after all
    }
  }
}

const sourceFiles = walk(join(root, "src")).filter((f) => /\.(ts|tsx)$/.test(f));
for (const file of sourceFiles) {
  const body = readFileSync(file, "utf8");
  for (const match of body.matchAll(/process\.env\.([A-Z0-9_]+)/g)) {
    const name = match[1];
    if (!name.startsWith("NEXT_PUBLIC_") && name !== "NODE_ENV") {
      problems.push(`non-public env var ${name} read in ${file.slice(root.length + 1)}`);
    }
  }
}

if (problems.length > 0) {
  console.error("SECRET LEAK CHECK FAILED:\n - " + [...new Set(problems)].join("\n - "));
  process.exit(1);
}
console.log(
  `OK: scanned ${files.length} build files and ${sourceFiles.length} source files ` +
    `against ${secretValues.size} known secret values; no leaks found.`,
);
