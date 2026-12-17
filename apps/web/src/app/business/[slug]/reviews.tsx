"use client";

import { useEffect, useState } from "react";
import { publicFetch } from "@/lib/api/client";
import type { ReviewsResult } from "@/lib/api/types";

function StarRow({ rating }: { rating: number }) {
  return (
    <span className="text-amber-400 text-sm">
      {"★".repeat(rating)}{"☆".repeat(5 - rating)}
    </span>
  );
}

export function ReviewsSection({ slug }: { slug: string }) {
  const [data, setData] = useState<ReviewsResult | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    publicFetch<ReviewsResult>(`/business/${encodeURIComponent(slug)}/reviews`)
      .then(setData)
      .catch(() => setData({ items: [], avg_rating: null, count: 0 }))
      .finally(() => setLoading(false));
  }, [slug]);

  if (loading) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm animate-pulse">
        <div className="h-4 w-32 bg-slate-200 rounded mb-4" />
        <div className="h-3 w-full bg-slate-100 rounded mb-2" />
        <div className="h-3 w-3/4 bg-slate-100 rounded" />
      </div>
    );
  }

  const { items, avg_rating, count } = data ?? { items: [], avg_rating: null, count: 0 };

  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center justify-between mb-4">
        <h2 className="font-semibold text-slate-800">Customer Reviews</h2>
        {avg_rating !== null && (
          <div className="flex items-center gap-2">
            <span className="text-2xl font-bold text-slate-900">{avg_rating.toFixed(1)}</span>
            <div>
              <StarRow rating={Math.round(avg_rating)} />
              <p className="text-xs text-slate-400">{count} review{count !== 1 ? "s" : ""}</p>
            </div>
          </div>
        )}
      </div>

      {items.length === 0 ? (
        <div className="py-6 text-center">
          <p className="text-3xl mb-2">💬</p>
          <p className="text-slate-500 text-sm">No reviews yet.</p>
          <p className="text-slate-400 text-xs mt-1">Be the first to call and share your experience.</p>
        </div>
      ) : (
        <ul className="flex flex-col gap-4">
          {items.map((r) => (
            <li key={r.id} className="border-b border-slate-100 pb-4 last:border-0 last:pb-0">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="h-7 w-7 rounded-full bg-indigo-100 flex items-center justify-center text-xs font-semibold text-indigo-600">
                    {r.reviewer_name ? r.reviewer_name[0].toUpperCase() : "?"}
                  </span>
                  <span className="text-sm font-medium text-slate-700">{r.reviewer_name ?? "Anonymous"}</span>
                  {r.is_verified && (
                    <span className="text-xs bg-emerald-50 text-emerald-700 px-1.5 py-0.5 rounded-full ring-1 ring-emerald-200">✓ Verified</span>
                  )}
                </div>
                <StarRow rating={r.rating} />
              </div>
              {r.review_text && (
                <p className="mt-2 text-sm text-slate-600 leading-relaxed">{r.review_text}</p>
              )}
              <p className="mt-1 text-xs text-slate-400">
                {new Date(r.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
