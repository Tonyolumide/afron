import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { opsApi, type TransactionDetail } from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function TransactionDetailPage() {
  const { transactionId } = useParams<{ transactionId: string }>();
  const [detail, setDetail] = useState<TransactionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!transactionId) return;
    void opsApi
      .transaction(transactionId)
      .then(setDetail)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed"));
  }, [transactionId]);

  if (error) {
    return (
      <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-800">
        {error}
      </div>
    );
  }
  if (!detail) {
    return <p className="text-sm text-ink-500">Loading transaction trail…</p>;
  }

  const t = detail.transaction;

  return (
    <div className="space-y-8">
      <div>
        <Link
          to="/dashboard/transactions"
          className="text-xs font-medium text-ink-500 hover:text-ink-800"
        >
          ← Transactions
        </Link>
        <h1 className="mt-2 text-2xl font-semibold text-ink-950">
          Transaction trail
        </h1>
        <p className="mt-1 font-mono text-xs text-ink-500">{t.id}</p>
      </div>

      {/* Trust timeline */}
      <section className="card p-6">
        <h2 className="text-sm font-semibold text-ink-950">
          Settlement path (show, don&apos;t tell)
        </h2>
        <p className="mt-1 text-xs text-ink-500">
          x402 settlement → compliance → NGN bridge, from live API records.
        </p>
        <ol className="mt-6 space-y-0">
          {detail.trail.map((step, i) => (
            <li key={`${step.step}-${i}`} className="flex gap-4">
              <div className="flex flex-col items-center">
                <span
                  className={`mt-1 h-2.5 w-2.5 rounded-full ${
                    step.status === "done" ||
                    step.status === "completed" ||
                    step.status === "cleared" ||
                    step.status === "ngn_payout_complete"
                      ? "bg-emerald-600"
                      : step.status?.includes("fail") ||
                          step.status === "blocked"
                        ? "bg-red-500"
                        : "bg-ink-300"
                  }`}
                />
                {i < detail.trail.length - 1 && (
                  <span className="w-px flex-1 bg-ink-200" />
                )}
              </div>
              <div className="pb-6">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-medium text-ink-900">{step.label}</p>
                  <StatusBadge status={step.status} />
                </div>
                {step.at && (
                  <p className="mt-0.5 text-xs text-ink-400">
                    {new Date(step.at).toLocaleString()}
                  </p>
                )}
                {step.detail && (
                  <p className="mt-1 break-all font-mono text-xs text-ink-600">
                    {step.detail}
                  </p>
                )}
              </div>
            </li>
          ))}
        </ol>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card p-5">
          <h2 className="text-sm font-semibold text-ink-950">x402 settlement</h2>
          <dl className="mt-4 space-y-3 text-sm">
            <Row label="Amount" value={`${t.amount} ${t.currency}`} />
            <Row label="Network" value={t.network || "—"} />
            <Row label="Status" value={<StatusBadge status={t.status} />} />
            <Row
              label="On-chain"
              value={
                <span className="break-all font-mono text-xs">
                  {t.onchain_tx_hash || "—"}
                </span>
              }
            />
            <Row
              label="Request → confirm"
              value={
                t.request_at && t.confirmed_at
                  ? `${new Date(t.request_at).toLocaleTimeString()} → ${new Date(t.confirmed_at).toLocaleTimeString()}`
                  : "—"
              }
            />
            {t.settlement_error && (
              <Row label="Error" value={t.settlement_error} />
            )}
          </dl>
        </section>

        <section className="card p-5">
          <h2 className="text-sm font-semibold text-ink-950">Provider</h2>
          {detail.provider ? (
            <dl className="mt-4 space-y-3 text-sm">
              <Row
                label="Name"
                value={
                  <Link
                    to={`/dashboard/providers/${detail.provider.id}`}
                    className="text-accent hover:underline"
                  >
                    {detail.provider.name}
                  </Link>
                }
              />
              <Row
                label="Compliance"
                value={<StatusBadge status={detail.provider.compliance_state} />}
              />
              <Row
                label="Reputation"
                value={`${detail.provider.reputation_score}/100`}
              />
              <Row
                label="Preference"
                value={detail.provider.settlement_preference.replace(/_/g, " ")}
              />
            </dl>
          ) : (
            <p className="mt-4 text-sm text-ink-500">No provider linked.</p>
          )}
        </section>
      </div>

      <section className="card p-5">
        <h2 className="text-sm font-semibold text-ink-950">Compliance checks</h2>
        {detail.compliance_checks.length === 0 ? (
          <p className="mt-3 text-sm text-ink-500">
            No compliance check rows for this transaction (provider-level checks
            may still apply).
          </p>
        ) : (
          <ul className="mt-4 divide-y divide-ink-100">
            {detail.compliance_checks.map((c) => (
              <li key={c.id} className="flex flex-wrap items-start justify-between gap-2 py-3">
                <div>
                  <p className="text-sm font-medium text-ink-900">
                    {c.check_type}
                  </p>
                  <p className="text-xs text-ink-500">
                    {c.decision || "—"}
                    {c.risk_score != null ? ` · risk ${c.risk_score}` : ""}
                  </p>
                </div>
                <StatusBadge status={c.compliance_state} />
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card p-5">
        <h2 className="text-sm font-semibold text-ink-950">NGN bridge</h2>
        {detail.ngn_payouts.length === 0 ? (
          <p className="mt-3 text-sm text-ink-500">
            Bridge state: {t.bridge_state || "none"} — no NGN payout records
            (USDC hold or not yet converted).
          </p>
        ) : (
          <ul className="mt-4 space-y-3">
            {detail.ngn_payouts.map((p) => (
              <li
                key={p.id}
                className="rounded-lg border border-ink-100 bg-ink-50/50 px-4 py-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-xs text-ink-600">
                    {p.id.slice(0, 12)}…
                  </span>
                  <StatusBadge status={p.payout_state} />
                </div>
                <p className="mt-2 text-sm text-ink-800">
                  {p.usdc_amount} USDC
                  {p.ngn_amount ? ` → ${p.ngn_amount} NGN` : ""}
                  {p.exchange_rate ? ` @ ${p.exchange_rate}` : ""}
                </p>
                {p.off_ramp_ref && (
                  <p className="mt-1 font-mono text-xs text-ink-500">
                    ref {p.off_ramp_ref}
                  </p>
                )}
                {p.last_error && (
                  <p className="mt-1 text-xs text-red-700">{p.last_error}</p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Row({
  label,
  value,
}: {
  label: string;
  value: ReactNode;
}) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="text-ink-500">{label}</dt>
      <dd className="text-right text-ink-900">{value}</dd>
    </div>
  );
}
