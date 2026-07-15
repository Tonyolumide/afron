import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  opsApi,
  publicApi,
  type PlatformStats,
  type ProviderSummary,
  type TransactionSummary,
} from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function OverviewPage() {
  const [stats, setStats] = useState<PlatformStats | null>(null);
  const [providers, setProviders] = useState<ProviderSummary[]>([]);
  const [txs, setTxs] = useState<TransactionSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [s, p, t] = await Promise.all([
          publicApi.stats(),
          opsApi.providers(),
          opsApi.transactions(),
        ]);
        if (cancelled) return;
        setStats(s);
        setProviders(p);
        setTxs(t.slice(0, 8));
      } catch (e) {
        if (!cancelled)
          setError(e instanceof Error ? e.message : "Failed to load dashboard");
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-semibold text-ink-950">Overview</h1>
        <p className="mt-1 text-sm text-ink-600">
          Live data from the Afron API — for partners and investor demos.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-3">
        <Metric
          label="Providers"
          value={stats ? String(stats.registered_providers) : "—"}
        />
        <Metric
          label="Settled volume"
          value={stats ? `${stats.total_settled_usdc} USDC` : "—"}
        />
        <Metric
          label="Avg settle"
          value={
            stats?.average_settlement_seconds != null
              ? `${stats.average_settlement_seconds}s`
              : "—"
          }
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card">
          <div className="flex items-center justify-between border-b border-ink-100 px-5 py-3">
            <h2 className="text-sm font-semibold text-ink-950">Providers</h2>
            <Link
              to="/dashboard/providers"
              className="text-xs font-medium text-accent hover:underline"
            >
              View all
            </Link>
          </div>
          <ul className="divide-y divide-ink-100">
            {providers.slice(0, 6).map((p) => (
              <li key={p.id}>
                <Link
                  to={`/dashboard/providers/${p.id}`}
                  className="flex items-center justify-between px-5 py-3 hover:bg-ink-50"
                >
                  <div>
                    <p className="text-sm font-medium text-ink-950">{p.name}</p>
                    <p className="text-xs text-ink-500">
                      {p.category.replace(/_/g, " ")} · rep {p.reputation_score}
                    </p>
                  </div>
                  <StatusBadge status={p.compliance_state} />
                </Link>
              </li>
            ))}
            {providers.length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-ink-500">
                No providers yet. Onboard via compliance API or seed data.
              </li>
            )}
          </ul>
        </section>

        <section className="card">
          <div className="flex items-center justify-between border-b border-ink-100 px-5 py-3">
            <h2 className="text-sm font-semibold text-ink-950">
              Recent transactions
            </h2>
            <Link
              to="/dashboard/transactions"
              className="text-xs font-medium text-accent hover:underline"
            >
              View all
            </Link>
          </div>
          <ul className="divide-y divide-ink-100">
            {txs.map((t) => (
              <li key={t.id}>
                <Link
                  to={`/dashboard/transactions/${t.id}`}
                  className="flex items-center justify-between px-5 py-3 hover:bg-ink-50"
                >
                  <div>
                    <p className="font-mono text-xs text-ink-800">
                      {t.id.slice(0, 8)}…
                    </p>
                    <p className="text-xs text-ink-500">
                      {t.amount} {t.currency}
                      {t.bridge_state ? ` · ${t.bridge_state}` : ""}
                    </p>
                  </div>
                  <StatusBadge status={t.status} />
                </Link>
              </li>
            ))}
            {txs.length === 0 && (
              <li className="px-5 py-8 text-center text-sm text-ink-500">
                No transactions yet.
              </li>
            )}
          </ul>
        </section>
      </div>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="card p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-ink-500">
        {label}
      </p>
      <p className="mt-1 text-xl font-semibold text-ink-950">{value}</p>
    </div>
  );
}
