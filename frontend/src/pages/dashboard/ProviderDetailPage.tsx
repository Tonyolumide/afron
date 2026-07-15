import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  opsApi,
  type NgnPayout,
  type ProviderSummary,
  type TransactionSummary,
} from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function ProviderDetailPage() {
  const { providerId } = useParams<{ providerId: string }>();
  const [provider, setProvider] = useState<ProviderSummary | null>(null);
  const [txs, setTxs] = useState<TransactionSummary[]>([]);
  const [payouts, setPayouts] = useState<NgnPayout[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [listingBusy, setListingBusy] = useState(false);

  useEffect(() => {
    if (!providerId) return;
    let cancelled = false;
    async function load() {
      try {
        const [p, t, pay] = await Promise.all([
          opsApi.provider(providerId!),
          opsApi.providerTransactions(providerId!),
          opsApi.payouts(providerId),
        ]);
        if (cancelled) return;
        setProvider(p);
        setTxs(t);
        setPayouts(pay);
      } catch (e) {
        if (!cancelled)
          setError(e instanceof Error ? e.message : "Failed to load provider");
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [providerId]);

  async function toggleListed() {
    if (!provider) return;
    setListingBusy(true);
    try {
      await opsApi.listProvider(provider.id, {
        is_listed: !provider.is_listed,
      });
      setProvider({ ...provider, is_listed: !provider.is_listed });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Update failed");
    } finally {
      setListingBusy(false);
    }
  }

  if (error && !provider) {
    return (
      <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-800">
        {error}
      </div>
    );
  }

  if (!provider) {
    return <p className="text-sm text-ink-500">Loading provider…</p>;
  }

  return (
    <div className="space-y-8">
      <div>
        <Link
          to="/dashboard/providers"
          className="text-xs font-medium text-ink-500 hover:text-ink-800"
        >
          ← Providers
        </Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-ink-950">
              {provider.name}
            </h1>
            <p className="mt-1 text-sm text-ink-600">
              {provider.listing_summary || provider.description || "No summary"}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void toggleListed()}
            disabled={listingBusy}
            className="btn-secondary !text-xs"
          >
            {provider.is_listed ? "Unlist from directory" : "List in directory"}
          </button>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Info label="Reputation" value={`${provider.reputation_score}/100`} />
        <Info
          label="Success rate"
          value={
            provider.success_rate
              ? `${(Number(provider.success_rate) * 100).toFixed(1)}%`
              : "n/a"
          }
        />
        <Info
          label="Avg response"
          value={
            provider.avg_response_ms != null
              ? `${provider.avg_response_ms} ms`
              : "n/a"
          }
        />
        <Info
          label="Price / call"
          value={
            provider.price_usdc_per_call
              ? `${provider.price_usdc_per_call} USDC`
              : "—"
          }
        />
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card p-4">
          <p className="text-xs font-medium uppercase text-ink-500">Compliance</p>
          <div className="mt-2">
            <StatusBadge status={provider.compliance_state} />
          </div>
        </div>
        <div className="card p-4">
          <p className="text-xs font-medium uppercase text-ink-500">
            Settlement preference
          </p>
          <p className="mt-2 text-sm font-medium text-ink-900">
            {provider.settlement_preference.replace(/_/g, " ")}
          </p>
        </div>
        <div className="card p-4">
          <p className="text-xs font-medium uppercase text-ink-500">Directory</p>
          <p className="mt-2 text-sm font-medium text-ink-900">
            {provider.is_listed ? "Listed" : "Not listed"} ·{" "}
            {provider.category.replace(/_/g, " ")}
          </p>
        </div>
      </div>

      <section>
        <h2 className="text-sm font-semibold text-ink-950">
          Transaction history
        </h2>
        <div className="card mt-3 overflow-hidden">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-ink-100 bg-ink-50/80 text-xs text-ink-500">
              <tr>
                <th className="px-4 py-2 font-medium">ID</th>
                <th className="px-4 py-2 font-medium">Amount</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Bridge</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100">
              {txs.map((t) => (
                <tr key={t.id} className="hover:bg-ink-50/50">
                  <td className="px-4 py-2">
                    <Link
                      to={`/dashboard/transactions/${t.id}`}
                      className="font-mono text-xs text-accent hover:underline"
                    >
                      {t.id.slice(0, 12)}…
                    </Link>
                  </td>
                  <td className="px-4 py-2">
                    {t.amount} {t.currency}
                  </td>
                  <td className="px-4 py-2">
                    <StatusBadge status={t.status} />
                  </td>
                  <td className="px-4 py-2">
                    {t.bridge_state ? (
                      <StatusBadge status={t.bridge_state} />
                    ) : (
                      <span className="text-ink-400">—</span>
                    )}
                  </td>
                </tr>
              ))}
              {txs.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-ink-500">
                    No transactions for this provider.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h2 className="text-sm font-semibold text-ink-950">
          NGN payout history
        </h2>
        <div className="card mt-3 overflow-hidden">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-ink-100 bg-ink-50/80 text-xs text-ink-500">
              <tr>
                <th className="px-4 py-2 font-medium">Payout</th>
                <th className="px-4 py-2 font-medium">USDC</th>
                <th className="px-4 py-2 font-medium">NGN</th>
                <th className="px-4 py-2 font-medium">State</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100">
              {payouts.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-2 font-mono text-xs">
                    {p.id.slice(0, 12)}…
                  </td>
                  <td className="px-4 py-2">{p.usdc_amount}</td>
                  <td className="px-4 py-2">{p.ngn_amount ?? "—"}</td>
                  <td className="px-4 py-2">
                    <StatusBadge status={p.payout_state} />
                  </td>
                </tr>
              ))}
              {payouts.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-ink-500">
                    No NGN payouts yet (hold USDC or no auto-convert).
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="card p-4">
      <p className="text-xs font-medium uppercase text-ink-500">{label}</p>
      <p className="mt-1 text-lg font-semibold text-ink-950">{value}</p>
    </div>
  );
}
