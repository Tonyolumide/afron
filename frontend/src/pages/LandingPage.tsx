import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { publicApi, type PlatformStats, type DirectoryItem } from "@/api/client";
import { FintechLeadForm, ProviderLeadForm } from "@/components/LeadForms";

function formatUsdc(v: string) {
  const n = Number(v);
  if (Number.isNaN(n)) return `${v} USDC`;
  return `${n.toLocaleString(undefined, { maximumFractionDigits: 4 })} USDC`;
}

export function LandingPage() {
  const [stats, setStats] = useState<PlatformStats | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [providers, setProviders] = useState<DirectoryItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const s = await publicApi.stats();
        if (!cancelled) setStats(s);
      } catch {
        if (!cancelled)
          setStatsError("Live stats unavailable — is the API running?");
      }
      try {
        const d = await publicApi.directory();
        if (!cancelled) setProviders(d.items.slice(0, 4));
      } catch {
        /* optional */
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <>
      {/* Hero */}
      <section className="border-b border-ink-200 bg-white">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-24">
          <p className="text-xs font-semibold uppercase tracking-wider text-accent">
            Afron · African fintech infrastructure
          </p>
          <h1 className="mt-4 max-w-3xl text-4xl font-semibold tracking-tight text-ink-950 sm:text-5xl">
            The agent-native compliance and settlement bridge for African markets.
          </h1>
          <p className="mt-5 max-w-2xl text-lg leading-relaxed text-ink-600">
            Afron lets AI agents pay African data and service providers with x402
            stablecoin settlement, identity and sanctions checks built for
            machine traffic, and optional NGN payout — without building your own
            money transmitter.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <a href="#get-started" className="btn-primary">
              Get started
            </a>
            <a href="#how-it-works" className="btn-secondary">
              How it works
            </a>
            <Link to="/login" className="btn-secondary">
              Open Afron console
            </Link>
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="border-b border-ink-200 bg-ink-50">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight text-ink-950">
            How it works
          </h2>
          <p className="mt-2 max-w-2xl text-ink-600">
            Three steps from agent request to provider paid — compliance always
            sits before settlement is authorized.
          </p>
          <div className="mt-10 grid gap-6 md:grid-cols-3">
            {[
              {
                n: "01",
                title: "Agent requests a resource",
                body: "An x402-enabled agent hits a payable API or data endpoint. Payment requirements are returned as a standard HTTP 402 challenge.",
              },
              {
                n: "02",
                title: "Compliance + settlement",
                body: "Provider clearance, sanctions posture, and risk gates run before settlement is authorized. USDC settles on Base via the x402 flow.",
              },
              {
                n: "03",
                title: "Provider paid — NGN or USDC",
                body: "Partners hold USDC or auto-convert to NGN through a licensed off-ramp. Every payout is reconcilable to the on-chain settlement.",
              },
            ].map((step) => (
              <div key={step.n} className="card p-6">
                <div className="text-xs font-semibold tracking-wide text-ink-400">
                  {step.n}
                </div>
                <h3 className="mt-3 text-base font-semibold text-ink-950">
                  {step.title}
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-ink-600">
                  {step.body}
                </p>
              </div>
            ))}
          </div>
          {/* Simple flow diagram */}
          <div className="card mt-8 overflow-hidden">
            <div className="flex flex-col items-stretch gap-0 divide-y divide-ink-100 sm:flex-row sm:divide-x sm:divide-y-0">
              {["Agent request", "Compliance gate", "x402 USDC settle", "Hold or NGN payout"].map(
                (label, i) => (
                  <div
                    key={label}
                    className="flex flex-1 items-center gap-3 px-5 py-4"
                  >
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-ink-950 text-xs font-medium text-white">
                      {i + 1}
                    </span>
                    <span className="text-sm font-medium text-ink-800">{label}</span>
                  </div>
                ),
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Live stats */}
      <section id="stats" className="border-b border-ink-200 bg-white">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight text-ink-950">
                Live platform metrics
              </h2>
              <p className="mt-2 max-w-xl text-sm text-ink-600">
                Pulled from the production API — directory providers and
                settlement transactions. Small numbers early are intentional;
                fabricated demos are not.
              </p>
            </div>
            {stats && (
              <p className="text-xs text-ink-400">
                As of {new Date(stats.as_of).toLocaleString()}
              </p>
            )}
          </div>

          {statsError && (
            <div className="mt-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              {statsError}
            </div>
          )}

          <div className="mt-8 grid gap-4 sm:grid-cols-3">
            <StatCard
              label="Registered providers"
              value={stats ? String(stats.registered_providers) : "—"}
              hint={
                stats
                  ? `${stats.listed_providers} listed · ${stats.cleared_providers} compliance-cleared`
                  : "Loading…"
              }
            />
            <StatCard
              label="Total settled volume"
              value={stats ? formatUsdc(stats.total_settled_usdc) : "—"}
              hint={
                stats
                  ? `${stats.completed_transactions} completed of ${stats.total_transactions} transactions`
                  : "Loading…"
              }
            />
            <StatCard
              label="Avg settlement time"
              value={
                stats?.average_settlement_seconds != null
                  ? `${stats.average_settlement_seconds}s`
                  : stats
                    ? "n/a"
                    : "—"
              }
              hint={
                stats?.average_settlement_ms != null
                  ? `${stats.average_settlement_ms} ms request → confirm`
                  : "Computed from real settlement timestamps"
              }
            />
          </div>

          {providers.length > 0 && (
            <div className="mt-10">
              <h3 className="text-sm font-semibold text-ink-800">
                From the directory
              </h3>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                {providers.map((p) => (
                  <div key={p.id} className="card px-4 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-sm font-medium text-ink-950">
                          {p.name}
                        </p>
                        <p className="text-xs text-ink-500">
                          {p.category?.replace(/_/g, " ")}
                          {p.pricing?.per_call
                            ? ` · ${p.pricing.per_call} USDC/call`
                            : ""}
                        </p>
                      </div>
                      <span className="badge bg-ink-100 text-ink-700 ring-1 ring-ink-500/10">
                        rep {p.reputation?.score ?? 0}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* CTAs */}
      <section id="get-started" className="bg-ink-50">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight text-ink-950">
            Two ways in
          </h2>
          <p className="mt-2 max-w-2xl text-ink-600">
            Providers list services agents can pay. Fintechs integrate the bridge
            into their stack. Different funnels — choose the one that fits.
          </p>
          <div className="mt-10 grid gap-6 lg:grid-cols-2">
            <ProviderLeadForm />
            <FintechLeadForm />
          </div>
        </div>
      </section>
    </>
  );
}

function StatCard({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <div className="card p-5">
      <p className="text-xs font-medium uppercase tracking-wide text-ink-500">
        {label}
      </p>
      <p className="mt-2 text-2xl font-semibold tracking-tight text-ink-950">
        {value}
      </p>
      <p className="mt-1 text-xs text-ink-500">{hint}</p>
    </div>
  );
}
