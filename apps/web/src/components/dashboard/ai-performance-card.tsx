"use client";

import { useMemo } from "react";
import { AiBadge } from "@/components/ui/data";
import { Card, ErrorState, LoadingBlock } from "@/components/ui/primitives";
import { PerformanceGauge } from "@/components/dashboard/performance-gauge";
import { useBusinessSummary } from "@/lib/api/hooks";

/**
 * Answers "How is the AI performing?" with real metrics derived from measured data.
 * Recovery Rate: replied / followed_up.
 * Qualification Rate: qualified / replied.
 * Booking Rate: appointments / qualified.
 * No score is invented — null means not enough data.
 */
export function AiPerformanceCard() {
  const { data, error, isLoading, mutate } = useBusinessSummary(7);
  const m = data?.measured;

  const scores = useMemo(() => {
    if (!m) return { recovery: null, qualification: null, booking: null };
    const recovery = m.followed_up > 0 ? Math.round((m.replied / m.followed_up) * 100) : null;
    const qualification = m.replied > 0 ? Math.round((m.qualified / m.replied) * 100) : null;
    const booking = m.qualified > 0 ? Math.round((m.appointments / m.qualified) * 100) : null;
    return { recovery, qualification, booking };
  }, [m]);

  return (
    <Card
      title={
        <span className="inline-flex items-center gap-2">
          AI Performance <AiBadge label="Last 7 days" />
        </span>
      }
      description="How well your AI assistant converts missed calls into results."
    >
      {isLoading ? (
        <LoadingBlock rows={2} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => mutate()} />
      ) : (
        <div className="grid grid-cols-3 gap-2" data-testid="ai-performance">
          <PerformanceGauge
            value={scores.recovery}
            label="Recovery"
            description="Replies ÷ follow-ups"
          />
          <PerformanceGauge
            value={scores.qualification}
            label="Qualification"
            description="Qualified ÷ replies"
          />
          <PerformanceGauge
            value={scores.booking}
            label="Booking"
            description="Booked ÷ qualified"
          />
        </div>
      )}
    </Card>
  );
}
