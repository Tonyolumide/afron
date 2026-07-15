const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

export class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(message: string, status: number, body?: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

function authHeaders(): HeadersInit {
  const token = localStorage.getItem("afron_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
  auth = false,
): Promise<T> {
  const headers: HeadersInit = {
    "Content-Type": "application/json",
    ...(auth ? authHeaders() : {}),
    ...(options.headers || {}),
  };
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail =
      typeof data === "object" && data && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : res.statusText;
    throw new ApiError(detail || "Request failed", res.status, data);
  }
  return data as T;
}

export const publicApi = {
  stats: () => api<PlatformStats>("/api/v1/public/stats"),
  lead: (body: LeadPayload) =>
    api<LeadResponse>("/api/v1/public/leads", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  directory: (params?: { category?: string; min_reputation?: number }) => {
    const q = new URLSearchParams();
    if (params?.category) q.set("category", params.category);
    if (params?.min_reputation != null)
      q.set("min_reputation", String(params.min_reputation));
    const qs = q.toString();
    return api<DirectoryList>(
      `/api/v1/directory/human/providers${qs ? `?${qs}` : ""}`,
    );
  },
  health: () => api<HealthResponse>("/api/v1/health"),
};

export const authApi = {
  login: (body: { email: string; access_code?: string; role?: string }) =>
    api<LoginResponse>("/api/v1/auth/dashboard/login", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  me: () => api<MeResponse>("/api/v1/auth/dashboard/me", {}, true),
};

export const opsApi = {
  providers: () =>
    api<ProviderSummary[]>("/api/v1/admin/ops/providers", {}, true),
  provider: (id: string) =>
    api<ProviderSummary>(`/api/v1/admin/ops/providers/${id}`, {}, true),
  providerTransactions: (id: string) =>
    api<TransactionSummary[]>(
      `/api/v1/admin/ops/providers/${id}/transactions`,
      {},
      true,
    ),
  transactions: (providerId?: string) => {
    const q = providerId ? `?provider_id=${providerId}` : "";
    return api<TransactionSummary[]>(
      `/api/v1/admin/ops/transactions${q}`,
      {},
      true,
    );
  },
  transaction: (id: string) =>
    api<TransactionDetail>(`/api/v1/admin/ops/transactions/${id}`, {}, true),
  payouts: (providerId?: string) => {
    const q = providerId ? `?provider_id=${providerId}` : "";
    return api<NgnPayout[]>(`/api/v1/admin/bridge/payouts${q}`, {}, true);
  },
  complianceQueue: () =>
    api<ComplianceQueue>("/api/v1/admin/compliance/queue", {}, true),
  complianceDecision: (
    checkId: string,
    body: { action: string; notes: string },
  ) =>
    api<ComplianceCheck>(
      `/api/v1/admin/compliance/checks/${checkId}/decision`,
      { method: "POST", body: JSON.stringify(body) },
      true,
    ),
  listProvider: (
    id: string,
    body: {
      is_listed?: boolean;
      category?: string;
      listing_summary?: string;
      price_usdc_per_call?: string;
    },
  ) =>
    api<Record<string, unknown>>(
      `/api/v1/directory/admin/providers/${id}`,
      { method: "PATCH", body: JSON.stringify(body) },
      true,
    ),
  onboardProvider: (body: {
    name: string;
    slug: string;
    legal_name?: string;
    business_registration_ref?: string;
    jurisdiction?: string;
    description?: string;
  }) =>
    api<{
      provider_id: string;
      compliance_state: string;
      message: string;
    }>("/api/v1/admin/compliance/providers", {
      method: "POST",
      body: JSON.stringify(body),
    }, true),
};

/* ——— Types ——— */

export interface PlatformStats {
  registered_providers: number;
  listed_providers: number;
  cleared_providers: number;
  total_transactions: number;
  completed_transactions: number;
  total_settled_usdc: string;
  average_settlement_ms: number | null;
  average_settlement_seconds: number | null;
  as_of: string;
  note: string;
}

export interface LeadPayload {
  funnel: "provider" | "fintech";
  email: string;
  name: string;
  company?: string;
  message?: string;
  service_category?: string;
  integration_interest?: string;
}

export interface LeadResponse {
  ok: boolean;
  reference: string;
  message: string;
}

export interface DirectoryList {
  items: DirectoryItem[];
  count: number;
}

export interface DirectoryItem {
  id: string;
  slug: string;
  name: string;
  category: string;
  listing_summary?: string;
  pricing?: { per_call?: string; currency?: string };
  reputation?: { score?: number };
  compliance?: { state?: string; cleared?: boolean };
  human?: { headline?: string; blurb?: string };
}

export interface HealthResponse {
  status: string;
  database: string;
  redis: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  email: string;
  role: string;
}

export interface MeResponse {
  sub: string;
  email: string;
  role: string;
}

export interface ProviderSummary {
  id: string;
  name: string;
  slug: string;
  category: string;
  description: string | null;
  listing_summary: string | null;
  is_listed: boolean;
  price_usdc_per_call: string | null;
  resource_url: string | null;
  compliance_state: string;
  reputation_score: number;
  success_rate: string | null;
  avg_response_ms: number | null;
  total_transactions: number;
  completed_transactions: number;
  failed_transactions: number;
  settlement_preference: string;
  ngn_destination_ref: string | null;
  jurisdiction: string | null;
}

export interface TransactionSummary {
  id: string;
  agent_id: string;
  provider_id: string;
  amount: string;
  currency: string;
  network: string | null;
  status: string;
  direction: string | null;
  bridge_state: string | null;
  onchain_tx_hash: string | null;
  request_at: string | null;
  payment_at: string | null;
  confirmed_at: string | null;
  settlement_error: string | null;
  created_at: string | null;
}

export interface TransactionDetail {
  transaction: TransactionSummary;
  provider: ProviderSummary | null;
  compliance_checks: {
    id: string;
    check_type: string;
    compliance_state: string;
    decision: string | null;
    risk_score: number | null;
    blocks_settlement: boolean;
    reasons: string | null;
    created_at: string | null;
    reviewed_by: string | null;
    review_notes: string | null;
  }[];
  ngn_payouts: {
    id: string;
    payout_state: string;
    usdc_amount: string;
    ngn_amount: string | null;
    exchange_rate: string | null;
    rate_timestamp: string | null;
    off_ramp_ref: string | null;
    last_error: string | null;
    retry_count: number;
    completed_at: string | null;
  }[];
  trail: {
    step: string;
    label: string;
    at: string | null;
    status: string;
    detail?: string | null;
  }[];
}

export interface NgnPayout {
  id: string;
  provider_id: string;
  payout_state: string;
  usdc_amount: string;
  ngn_amount: string | null;
  exchange_rate: string | null;
  off_ramp_ref: string | null;
  last_error: string | null;
  retry_count: number;
  status: string;
  created_at: string;
}

export interface ComplianceCheck {
  id: string;
  check_type: string;
  compliance_state: string;
  decision: string | null;
  risk_score: number | null;
  reasons: string | null;
  provider_id: string | null;
  transaction_id: string | null;
  agent_id: string | null;
  reviewed_by: string | null;
  review_notes: string | null;
  created_at: string;
}

export interface ComplianceQueue {
  items: ComplianceCheck[];
  count: number;
  policy_version: string;
  why: Record<string, string>;
}
