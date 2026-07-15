const styles: Record<string, string> = {
  completed: "bg-emerald-50 text-emerald-800 ring-emerald-600/15",
  cleared: "bg-emerald-50 text-emerald-800 ring-emerald-600/15",
  ngn_payout_complete: "bg-emerald-50 text-emerald-800 ring-emerald-600/15",
  pending: "bg-amber-50 text-amber-900 ring-amber-600/15",
  pending_review: "bg-amber-50 text-amber-900 ring-amber-600/15",
  ngn_payout_pending: "bg-amber-50 text-amber-900 ring-amber-600/15",
  settled_usdc: "bg-sky-50 text-sky-900 ring-sky-600/15",
  flagged: "bg-orange-50 text-orange-900 ring-orange-600/15",
  manual_review: "bg-orange-50 text-orange-900 ring-orange-600/15",
  failed: "bg-red-50 text-red-800 ring-red-600/15",
  blocked: "bg-red-50 text-red-800 ring-red-600/15",
  ngn_payout_failed_retry: "bg-red-50 text-red-800 ring-red-600/15",
  done: "bg-emerald-50 text-emerald-800 ring-emerald-600/15",
};

export function StatusBadge({ status }: { status: string }) {
  const key = status.toLowerCase();
  const cls =
    styles[key] || "bg-ink-100 text-ink-700 ring-ink-500/10";
  return (
    <span className={`badge ring-1 ring-inset ${cls}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
}
