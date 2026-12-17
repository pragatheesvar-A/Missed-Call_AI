import { LoadingBlock, Skeleton } from "@/components/ui/primitives";

/** Shown inside the app shell the instant a sidebar link is clicked, so navigation never looks ignored. */
export default function DashboardLoading() {
  return (
    <div className="animate-fade-in">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="mt-3 h-4 w-72" />
      <div className="mt-8 rounded-xl border border-line bg-white px-5 shadow-card">
        <LoadingBlock label="Loading page…" rows={5} />
      </div>
    </div>
  );
}
