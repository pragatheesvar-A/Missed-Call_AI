import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  const base = process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000";
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/pricing", "/privacy", "/terms", "/business/", "/services/"],
        disallow: [
          "/api/",
          "/dashboard/",
          "/leads/",
          "/conversations/",
          "/appointments/",
          "/analytics/",
          "/calls/",
          "/automations/",
          "/ai-voice/",
          "/billing/",
          "/settings/",
          "/help/",
          "/login",
          "/signup",
          "/forgot-password",
          "/reset-password",
          "/verify",
          "/onboarding",
          "/services/login",
          "/services/signup",
          "/services/welcome",
          "/auth/",
        ],
      },
    ],
    sitemap: `${base}/sitemap.xml`,
  };
}
