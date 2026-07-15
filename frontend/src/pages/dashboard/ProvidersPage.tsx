import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { opsApi, type ProviderSummary } from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function ProvidersPage() {
  const [items, setItems] = useState<ProviderSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void opsApi
      .providers()
      .then(setItems)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed"));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-ink-950">Providers</h1>
        <p className="mt-1 text-sm text-ink-600">
          Listings, reputation, and settlement preference from the live API.
        </p>
      </div>
      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      <div className="card overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-ink-100 bg-ink-50/80 text-xs uppercase tracking-wide text-ink-500">
            <tr>
              <th className="px-4 py-3 font-medium">Provider</th>
              <th className="hidden px-4 py-3 font-medium sm:table-cell">
                Category
              </th>
              <th className="px-4 py-3 font-medium">Reputation</th>
              <th className="hidden px-4 py-3 font-medium md:table-cell">
                Compliance
              </th>
              <th className="hidden px-4 py-3 font-medium lg:table-cell">
                Settlement
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ink-100">
            {items.map((p) => (
              <tr key={p.id} className="hover:bg-ink-50/50">
                <td className="px-4 py-3">
                  <Link
                    to={`/dashboard/providers/${p.id}`}
                    className="font-medium text-ink-950 hover:underline"
                  >
                    {p.name}
                  </Link>
                  <p className="text-xs text-ink-500">{p.slug}</p>
                </td>
                <td className="hidden px-4 py-3 text-ink-600 sm:table-cell">
                  {p.category.replace(/_/g, " ")}
                </td>
                <td className="px-4 py-3">
                  <span className="font-medium text-ink-900">
                    {p.reputation_score}
                  </span>
                  <span className="text-ink-400">/100</span>
                </td>
                <td className="hidden px-4 py-3 md:table-cell">
                  <StatusBadge status={p.compliance_state} />
                </td>
                <td className="hidden px-4 py-3 text-ink-600 lg:table-cell">
                  {p.settlement_preference.replace(/_/g, " ")}
                </td>
              </tr>
            ))}
            {items.length === 0 && !error && (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-ink-500">
                  No providers registered yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
