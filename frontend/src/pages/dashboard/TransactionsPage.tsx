import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { opsApi, type TransactionSummary } from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function TransactionsPage() {
  const [items, setItems] = useState<TransactionSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void opsApi
      .transactions()
      .then(setItems)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed"));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-ink-950">Transactions</h1>
        <p className="mt-1 text-sm text-ink-600">
          Settlement records from the API. Open a row for the full compliance
          and bridge trail.
        </p>
      </div>
      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      <div className="card overflow-x-auto">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="border-b border-ink-100 bg-ink-50/80 text-xs uppercase text-ink-500">
            <tr>
              <th className="px-4 py-3 font-medium">Transaction</th>
              <th className="px-4 py-3 font-medium">Amount</th>
              <th className="px-4 py-3 font-medium">x402</th>
              <th className="px-4 py-3 font-medium">Bridge</th>
              <th className="px-4 py-3 font-medium">Confirmed</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-100">
            {items.map((t) => (
              <tr key={t.id} className="hover:bg-ink-50/50">
                <td className="px-4 py-3">
                  <Link
                    to={`/dashboard/transactions/${t.id}`}
                    className="font-mono text-xs font-medium text-accent hover:underline"
                  >
                    {t.id}
                  </Link>
                </td>
                <td className="px-4 py-3">
                  {t.amount} {t.currency}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={t.status} />
                </td>
                <td className="px-4 py-3">
                  {t.bridge_state ? (
                    <StatusBadge status={t.bridge_state} />
                  ) : (
                    "—"
                  )}
                </td>
                <td className="px-4 py-3 text-xs text-ink-500">
                  {t.confirmed_at
                    ? new Date(t.confirmed_at).toLocaleString()
                    : "—"}
                </td>
              </tr>
            ))}
            {items.length === 0 && !error && (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-ink-500">
                  No transactions yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
