import { useState, type FormEvent } from "react";
import { ApiError, publicApi } from "@/api/client";

export function ProviderLeadForm() {
  const [status, setStatus] = useState<"idle" | "loading" | "ok" | "err">("idle");
  const [message, setMessage] = useState("");

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setStatus("loading");
    try {
      const res = await publicApi.lead({
        funnel: "provider",
        name: String(fd.get("name") || ""),
        email: String(fd.get("email") || ""),
        company: String(fd.get("company") || "") || undefined,
        service_category: String(fd.get("service_category") || "") || undefined,
        message: String(fd.get("message") || "") || undefined,
      });
      setMessage(res.message);
      setStatus("ok");
      e.currentTarget.reset();
    } catch (err) {
      setStatus("err");
      setMessage(err instanceof ApiError ? err.message : "Submission failed");
    }
  }

  return (
    <form onSubmit={onSubmit} className="card space-y-4 p-6">
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-accent">
          Providers
        </p>
        <h3 className="mt-1 text-lg font-semibold text-ink-950">
          List your service as agent-payable
        </h3>
        <p className="mt-1 text-sm text-ink-600">
          Data and API providers who want AI agents to pay them — with compliance
          and optional NGN settlement handled by the bridge.
        </p>
      </div>
      <div>
        <label className="label" htmlFor="p-name">
          Contact name
        </label>
        <input id="p-name" name="name" required className="input" />
      </div>
      <div>
        <label className="label" htmlFor="p-email">
          Work email
        </label>
        <input id="p-email" name="email" type="email" required className="input" />
      </div>
      <div>
        <label className="label" htmlFor="p-company">
          Company / product
        </label>
        <input id="p-company" name="company" className="input" />
      </div>
      <div>
        <label className="label" htmlFor="p-cat">
          Service category
        </label>
        <select id="p-cat" name="service_category" className="input" defaultValue="fx_data">
          <option value="fx_data">FX data</option>
          <option value="credit_scoring">Credit scoring</option>
          <option value="logistics_quotes">Logistics quotes</option>
          <option value="market_data">Market data</option>
          <option value="identity_kyc">Identity / KYC</option>
          <option value="payments_rails">Payments rails</option>
          <option value="other">Other</option>
        </select>
      </div>
      <div>
        <label className="label" htmlFor="p-msg">
          What would agents buy from you?
        </label>
        <textarea id="p-msg" name="message" rows={3} className="input" />
      </div>
      <button type="submit" className="btn-accent w-full" disabled={status === "loading"}>
        {status === "loading" ? "Submitting…" : "Request listing review"}
      </button>
      {status === "ok" && (
        <p className="text-sm text-emerald-700">{message}</p>
      )}
      {status === "err" && <p className="text-sm text-red-700">{message}</p>}
    </form>
  );
}

export function FintechLeadForm() {
  const [status, setStatus] = useState<"idle" | "loading" | "ok" | "err">("idle");
  const [message, setMessage] = useState("");

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setStatus("loading");
    try {
      const res = await publicApi.lead({
        funnel: "fintech",
        name: String(fd.get("name") || ""),
        email: String(fd.get("email") || ""),
        company: String(fd.get("company") || "") || undefined,
        integration_interest:
          String(fd.get("integration_interest") || "") || undefined,
        message: String(fd.get("message") || "") || undefined,
      });
      setMessage(res.message);
      setStatus("ok");
      e.currentTarget.reset();
    } catch (err) {
      setStatus("err");
      setMessage(err instanceof ApiError ? err.message : "Submission failed");
    }
  }

  return (
    <form onSubmit={onSubmit} className="card space-y-4 p-6">
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">
          Fintechs & platforms
        </p>
        <h3 className="mt-1 text-lg font-semibold text-ink-950">
          Integrate our settlement bridge
        </h3>
        <p className="mt-1 text-sm text-ink-600">
          Banks, wallets, and fintech operators who need agent-native x402
          settlement with NGN-ready compliance and reconciliation.
        </p>
      </div>
      <div>
        <label className="label" htmlFor="f-name">
          Contact name
        </label>
        <input id="f-name" name="name" required className="input" />
      </div>
      <div>
        <label className="label" htmlFor="f-email">
          Work email
        </label>
        <input id="f-email" name="email" type="email" required className="input" />
      </div>
      <div>
        <label className="label" htmlFor="f-company">
          Institution
        </label>
        <input id="f-company" name="company" required className="input" />
      </div>
      <div>
        <label className="label" htmlFor="f-int">
          Integration focus
        </label>
        <select
          id="f-int"
          name="integration_interest"
          className="input"
          defaultValue="full_bridge"
        >
          <option value="full_bridge">Full compliance + settlement bridge</option>
          <option value="x402_only">x402 settlement only</option>
          <option value="ngn_offramp">NGN off-ramp orchestration</option>
          <option value="directory">Provider directory / discovery</option>
        </select>
      </div>
      <div>
        <label className="label" htmlFor="f-msg">
          Technical context (optional)
        </label>
        <textarea
          id="f-msg"
          name="message"
          rows={3}
          className="input"
          placeholder="Stack, volumes, regulatory perimeter…"
        />
      </div>
      <button type="submit" className="btn-primary w-full" disabled={status === "loading"}>
        {status === "loading" ? "Submitting…" : "Talk to integrations"}
      </button>
      {status === "ok" && (
        <p className="text-sm text-emerald-700">{message}</p>
      )}
      {status === "err" && <p className="text-sm text-red-700">{message}</p>}
    </form>
  );
}
