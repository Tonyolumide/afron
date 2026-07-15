import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { opsApi, type ComplianceCheck } from "@/api/client";
import { StatusBadge } from "@/components/StatusBadge";

export function ComplianceQueuePage() {
  const [items, setItems] = useState<ComplianceCheck[]>([]);
  const [why, setWhy] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<ComplianceCheck | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const q = await opsApi.complianceQueue();
      setItems(q.items);
      setWhy(q.why || {});
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load queue");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function decide(action: "clear" | "block" | "manual_review") {
    if (!selected) return;
    if (notes.length < 3) {
      setMsg("Notes are required (min 3 characters).");
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      await opsApi.complianceDecision(selected.id, { action, notes });
      setSelected(null);
      setNotes("");
      await load();
      setMsg(`Check ${action} applied.`);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Decision failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-ink-950">
          Compliance review queue
        </h1>
        <p className="mt-1 text-sm text-ink-600">
          Flagged and pending checks from the admin compliance API. Internal ops
          tool — decisions are audited.
        </p>
      </div>

      {error && (
        <div className="rounded-lg bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </div>
      )}
      {msg && (
        <div className="rounded-lg bg-ink-100 px-4 py-3 text-sm text-ink-800">
          {msg}
        </div>
      )}

      {Object.keys(why).length > 0 && (
        <div className="card p-4">
          <p className="text-xs font-semibold uppercase text-ink-500">
            Why these checks exist
          </p>
          <ul className="mt-2 space-y-2 text-xs leading-relaxed text-ink-600">
            {Object.entries(why).map(([k, v]) => (
              <li key={k}>
                <span className="font-medium text-ink-800">{k}:</span> {v}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-5">
        <div className="card overflow-hidden lg:col-span-3">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-ink-100 bg-ink-50/80 text-xs text-ink-500">
              <tr>
                <th className="px-4 py-2 font-medium">Type</th>
                <th className="px-4 py-2 font-medium">State</th>
                <th className="px-4 py-2 font-medium">Risk</th>
                <th className="px-4 py-2 font-medium">Subject</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100">
              {items.map((c) => (
                <tr
                  key={c.id}
                  className={`cursor-pointer hover:bg-ink-50 ${
                    selected?.id === c.id ? "bg-accent-soft/40" : ""
                  }`}
                  onClick={() => setSelected(c)}
                >
                  <td className="px-4 py-2 text-ink-900">{c.check_type}</td>
                  <td className="px-4 py-2">
                    <StatusBadge status={c.compliance_state} />
                  </td>
                  <td className="px-4 py-2">{c.risk_score ?? "—"}</td>
                  <td className="px-4 py-2 font-mono text-xs text-ink-500">
                    {c.transaction_id
                      ? `tx ${c.transaction_id.slice(0, 8)}…`
                      : c.provider_id
                        ? `prov ${c.provider_id.slice(0, 8)}…`
                        : c.agent_id
                          ? `agent ${c.agent_id.slice(0, 8)}…`
                          : "—"}
                  </td>
                </tr>
              ))}
              {items.length === 0 && !error && (
                <tr>
                  <td colSpan={4} className="px-4 py-10 text-center text-ink-500">
                    Queue is empty — no flagged or pending checks.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="card p-5 lg:col-span-2">
          <h2 className="text-sm font-semibold text-ink-950">Review action</h2>
          {!selected ? (
            <p className="mt-3 text-sm text-ink-500">
              Select a check from the queue.
            </p>
          ) : (
            <div className="mt-3 space-y-4">
              <div>
                <p className="text-xs text-ink-500">Check</p>
                <p className="font-mono text-xs text-ink-800">{selected.id}</p>
                <div className="mt-2">
                  <StatusBadge status={selected.compliance_state} />
                </div>
                {selected.reasons && (
                  <p className="mt-2 text-xs leading-relaxed text-ink-600 line-clamp-4">
                    {selected.reasons}
                  </p>
                )}
                {selected.transaction_id && (
                  <Link
                    to={`/dashboard/transactions/${selected.transaction_id}`}
                    className="mt-2 inline-block text-xs font-medium text-accent hover:underline"
                  >
                    Open transaction trail
                  </Link>
                )}
              </div>
              <div className="space-y-3">
                <div>
                  <label className="label" htmlFor="notes">
                    Decision notes (required)
                  </label>
                  <textarea
                    id="notes"
                    name="notes"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    minLength={3}
                    rows={3}
                    className="input"
                    placeholder="Reason for audit trail…"
                  />
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void decide("manual_review")}
                    className="btn-secondary !text-xs"
                  >
                    Manual review
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void decide("clear")}
                    className="btn-accent !text-xs"
                  >
                    Clear
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void decide("block")}
                    className="btn-primary !bg-red-700 !text-xs hover:!bg-red-800"
                  >
                    Block
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
