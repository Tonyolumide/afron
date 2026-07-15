import { FormEvent, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useAuth } from "@/auth/AuthContext";

export function LoginPage() {
  const { login, token, loading } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (!loading && token) {
    return <Navigate to="/dashboard" replace />;
  }

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    setSubmitting(true);
    setError(null);
    try {
      await login(
        String(fd.get("email") || ""),
        String(fd.get("access_code") || "") || undefined,
        String(fd.get("role") || "partner"),
      );
      navigate("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-[calc(100vh-4rem)] items-center justify-center px-4 py-12">
      <div className="w-full max-w-md">
        <div className="mb-8 text-center">
          <Link to="/" className="text-sm font-semibold text-ink-950">
            Afron
          </Link>
          <h1 className="mt-4 text-2xl font-semibold text-ink-950">
            Partner console
          </h1>
          <p className="mt-2 text-sm text-ink-600">
            JWT dashboard for providers, ops, and compliance review on Afron.
            Uses the same human auth scheme as the API (Bearer token, no cookies).
          </p>
        </div>
        <form onSubmit={onSubmit} className="card space-y-4 p-6">
          <div>
            <label className="label" htmlFor="email">
              Work email
            </label>
            <input
              id="email"
              name="email"
              type="email"
              required
              className="input"
              placeholder="you@company.com"
            />
          </div>
          <div>
            <label className="label" htmlFor="role">
              Role
            </label>
            <select id="role" name="role" className="input" defaultValue="partner">
              <option value="partner">Partner</option>
              <option value="compliance">Compliance</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <div>
            <label className="label" htmlFor="access_code">
              Access code{" "}
              <span className="font-normal text-ink-400">(if configured)</span>
            </label>
            <input
              id="access_code"
              name="access_code"
              type="password"
              className="input"
              autoComplete="off"
            />
          </div>
          {error && (
            <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">
              {error}
            </p>
          )}
          <button type="submit" className="btn-primary w-full" disabled={submitting}>
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <p className="mt-4 text-center text-xs text-ink-400">
          Dev tip: leave access code empty unless{" "}
          <code className="text-ink-500">DASHBOARD_ACCESS_CODE</code> is set on
          the API.
        </p>
      </div>
    </div>
  );
}
