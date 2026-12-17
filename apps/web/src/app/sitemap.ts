import type { MetadataRoute } from "next";

const BASE = process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000";

// Static public pages
const staticRoutes: MetadataRoute.Sitemap = [
  { url: `${BASE}/`, lastModified: new Date(), changeFrequency: "weekly", priority: 1.0 },
  { url: `${BASE}/pricing`, lastModified: new Date(), changeFrequency: "monthly", priority: 0.9 },
  { url: `${BASE}/privacy`, lastModified: new Date(), changeFrequency: "yearly", priority: 0.3 },
  { url: `${BASE}/terms`, lastModified: new Date(), changeFrequency: "yearly", priority: 0.3 },
];

// High-value city × service combinations for local SEO
const cities = [
  "coimbatore", "chennai", "bangalore", "hyderabad", "pune",
  "mumbai", "delhi", "ahmedabad", "jaipur", "surat",
];
const services = [
  "ac-repair", "ac-service", "plumbing", "electrical", "pest-control",
  "appliance-repair", "cleaning", "carpentry",
];

const localRoutes: MetadataRoute.Sitemap = cities.flatMap((city) =>
  services.map((service) => ({
    url: `${BASE}/services/${city}/${service}`,
    lastModified: new Date(),
    changeFrequency: "weekly" as const,
    priority: 0.8,
  }))
);

export default function sitemap(): MetadataRoute.Sitemap {
  return [...staticRoutes, ...localRoutes];
}
