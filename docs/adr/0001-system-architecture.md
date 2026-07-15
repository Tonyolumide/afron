# ADR-0001: System Architecture for Afron (Agent-Native Compliance & Settlement)

| Field | Value |
| --- | --- |
| **Status** | Accepted (implemented through directory + frontend) |
| **Date** | 2026-07-13 |
| **Product** | **Afron** — Africa + on-ramp; agent-native compliance & settlement for African markets |
| **Deciders** | Product / Engineering |
| **Context** | Regional on-ramp for x402-enabled AI agents to transact in NGN-compliant ways |
| **Supersedes** | — |
| **Related** | Implementation batches 1–6 (API, settlement, compliance, NGN bridge, directory, web) |

---

## 1. Context and problem statement

AI agents are beginning to pay for services using the **x402** payment protocol (HTTP 402 Payment Required flows, typically settled in stablecoins). African fintech rails, especially **Nigeria**, require identity verification (**BVN**, **NIN**), AML/sanctions screening, and auditable settlement paths that human checkout products already assume—but agent traffic does not.

Agent transaction patterns differ from human checkout:

| Dimension | Human checkout | Agent patterns (design target) |
| --- | --- | --- |
| Ticket size | $5–$500+ | Sub-cent to low-dollar |
| Velocity | Low–medium | High (many small, fast) |
| Session | Browser / app UI | Machine-to-machine API |
| Failure UX | User retries manually | Automated retries, duplicates risk |
| Identity | One KYC per human | Principal (human/org) + agent identity binding |
| Compliance window | Seconds–minutes acceptable | Must stay in hot path without blocking at human latency |

**Afron** is the regional **compliance and settlement bridge**: it sits between x402-capable agents and NGN-compliant off-ramp / settlement so that agent payments are identity-bound, sanctions-screened, idempotent, and audit-ready *before* money is authorized to leave the settlement path.

This ADR freezes system boundaries, data model shape, trust placement, failure-mode design, and repository structure **before any application code**.

---

## 2. Decision drivers

1. **Compliance before settlement** — No settlement authorization without a durable compliance decision (pass / fail / pending with explicit timeout policy).
2. **Agent-native idempotency** — Retries must not double-spend or double-off-ramp.
3. **Clear ownership** — Own orchestration and audit; delegate identity, sanctions lists, and rails to regulated or specialized providers.
4. **Latency fit for micro-payments** — Hot-path checks must be cacheable, batchable, and timeout-bounded; cold-path enrichment must not block authorization when policy allows.
5. **Regulatory auditability** — Every decision reconstructable from logs and stored check results (who, what, when, which provider, which policy version).
6. **Ship Batch 1 without over-building** — Directory service and full dashboard can be deferred; core API + compliance path cannot.

---

## 3. System boundaries

### 3.1 What this service owns

| Domain | Ownership | Notes |
| --- | --- | --- |
| **Agent registration & binding** | Owns | Agent identity records, API credentials/keys, binding of agent → legal principal (org/user) who completed KYC |
| **Provider directory (agent-payable merchants)** | Owns (minimal in Batch 1) | Services/endpoints that accept agent payments; pricing metadata; settlement destination config |
| **Payment / transaction orchestration** | Owns | Intent → compliance gate → settlement authorization → status machine |
| **Compliance decision engine** | Owns | Policy evaluation, risk scoring orchestration, allow/deny/review outcomes, thresholds for agent micro-tx patterns |
| **Idempotency & deduplication** | Owns | Idempotency keys, exactly-once *authorization* semantics at our boundary |
| **Audit log (immutable intent)** | Owns | Append-only compliance and settlement events for regulators and operators |
| **API surface for agents** | Owns | Authenticated agent API; x402 challenge/response handling at our edge (or delegated facilitator handoff—see below) |
| **Operational controls** | Owns | Kill switches, velocity limits, provider circuit breakers, manual review queues |

### 3.2 What we deliberately delegate

| External system | Role | Why not own |
| --- | --- | --- |
| **x402 facilitators** | Payment protocol facilitation: challenge issuance, payment proof verification, often stablecoin payment settlement on-chain | Protocol and crypto rail specialization; we integrate as a **resource server / merchant-side** (or hybrid) that *requires* facilitator-verified payment before off-ramp |
| **BVN / NIN verification providers** | Identity resolution against Nigerian identity systems (e.g. licensed BVN/NIN APIs via Flutterwave, Monnify, Fincra-class providers) | Regulated data access, consent flows, licensing; we store **verification result references**, not raw identity payload beyond need-to-know |
| **Sanctions / PEP / adverse media APIs** | Screening principals (and optionally agents) against watchlists | List currency and licensing; we own **when** to screen and **how** results affect policy |
| **Stablecoin settlement networks** | On-chain or L2 rails for USDC/USDT (etc.) movement | Custody and chain ops are not our Batch 1 moat; we authorize and record, they move value |
| **NGN off-ramp / PSP rails** | Convert or pay out to Naira bank accounts / wallets | Licensed payment institutions; we initiate via API and track status |
| **Banks / CBN-regulated entities** | Ultimate deposit destinations, regulatory perimeter | We never become the bank of record in this ADR’s scope |

### 3.3 Boundary rules (non-negotiable)

1. **We do not hold customer NGN balances as a bank.** We may hold transient operational state (pending settlement intents, escrow-like *logical* holds) but custody of fiat and regulated e-money stays with licensed partners.
2. **We do not invent identity.** BVN/NIN truth comes from licensed providers; we cache *decisions* and *hashes/references*, with retention policies aligned to NDPA / CBN expectations.
3. **We do not skip compliance on the happy path.** Settlement authorization is a *function of* compliance outcome + payment proof + risk policy—not a parallel track.
4. **Facilitators prove payment; we prove compliance fitness.** An x402 payment proof without a local compliance PASS (or equivalent) must not trigger off-ramp.

### 3.4 Logical component map

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     THIS SERVICE (owned boundary)                        │
│  ┌──────────────┐  ┌─────────────────┐  ┌────────────────────────────┐  │
│  │ Agent API    │  │ Compliance      │  │ Settlement Orchestrator    │  │
│  │ Gateway      │──│ Decision Engine │──│ (authorize / track / fail) │  │
│  └──────────────┘  └─────────────────┘  └────────────────────────────┘  │
│  ┌──────────────┐  ┌─────────────────┐  ┌────────────────────────────┐  │
│  │ Provider     │  │ Audit Log       │  │ Idempotency Store          │  │
│  │ Registry     │  │ (append-only)   │  │ + Tx State Machine         │  │
│  └──────────────┘  └─────────────────┘  └────────────────────────────┘  │
└───────────┬─────────────────┬───────────────────────┬───────────────────┘
            │                 │                       │
            ▼                 ▼                       ▼
   ┌────────────────┐ ┌─────────────────┐  ┌──────────────────────────┐
   │ x402           │ │ BVN/NIN +       │  │ Stablecoin network +     │
   │ Facilitator(s) │ │ Sanctions APIs  │  │ NGN off-ramp / PSP       │
   └────────────────┘ └─────────────────┘  └──────────────────────────┘
```

**Future (out of Batch 1 ownership, but boundary-aware):**

- **Agent Directory Service** — public/discoverable catalog of agents and capabilities; may become a separate deployable; shares identity model with core.
- **Frontend Dashboard** — operator and fintech-merchant UX; reads from core APIs; no direct settlement authority.

---

## 4. Core data model (conceptual ER)

No SQL in this ADR. Entities below are the **domain model**; physical tables/collections come in Batch 1 schema design.

### 4.1 Entity overview

```
┌─────────────┐       ┌──────────────────┐       ┌─────────────────┐
│  Principal  │──1:N──│      Agent       │──1:N──│  AgentCredential│
│ (org/user)  │       │                  │       └─────────────────┘
└──────┬──────┘       └────────┬─────────┘
       │                       │
       │1:N                    │1:N
       ▼                       ▼
┌─────────────┐       ┌──────────────────┐
│ Identity    │       │  Transaction     │
│ Verification│       │  (PaymentIntent) │
└─────────────┘       └────────┬─────────┘
                               │1:N
               ┌───────────────┼───────────────┐
               ▼               ▼               ▼
      ┌────────────────┐ ┌────────────┐ ┌──────────────┐
      │ ComplianceCheck│ │ Settlement │ │  AuditEvent  │
      │                │ │ Attempt    │ │              │
      └───────┬────────┘ └─────┬──────┘ └──────────────┘
              │N:1             │N:1
              ▼                ▼
      ┌────────────────┐ ┌────────────┐
      │ Screening /    │ │ Provider   │
      │ ID ProviderRef │ │ (merchant) │
      └────────────────┘ └────────────┘
```

### 4.2 Entity definitions

#### Principal
The **legal/natural person or organization** subject to KYC and sanctions. Agents never replace principals for regulatory identity.

| Attribute (conceptual) | Description |
| --- | --- |
| `principal_id` | Stable internal ID |
| `type` | `individual` \| `organization` |
| `legal_name` / display name | Non-sensitive display fields |
| `jurisdiction` | e.g. `NG` |
| `kyc_status` | `unverified` \| `pending` \| `verified` \| `rejected` \| `expired` |
| `risk_tier` | Policy input for velocity and limits |
| `created_at` / `updated_at` | Lifecycle |

#### Agent
A machine identity authorized to initiate payments **on behalf of** a principal.

| Attribute | Description |
| --- | --- |
| `agent_id` | Stable internal ID |
| `principal_id` | FK → Principal (required) |
| `status` | `active` \| `suspended` \| `revoked` |
| `display_name` / metadata | Non-secret description |
| `velocity_limits` | Optional overrides (count/amount windows) |
| `x402_wallet_refs` | References to wallets/addresses used in payment proofs (not private keys) |

#### AgentCredential
API auth material (hashed secrets, public keys, mTLS subject, etc.). Never store raw secrets in audit logs.

#### IdentityVerification
Result of BVN/NIN (or future ID) checks for a principal.

| Attribute | Description |
| --- | --- |
| `verification_id` | Stable ID |
| `principal_id` | FK |
| `scheme` | `BVN` \| `NIN` \| … |
| `provider` | External provider code |
| `provider_ref` | External request/transaction ID |
| `result` | `match` \| `no_match` \| `error` \| `consent_required` |
| `verified_at` / `expires_at` | Freshness for re-verification policy |
| `payload_digest` | Hash of normalized fields (minimize PII storage) |

#### Provider (agent-payable service)
A merchant/resource that agents pay.

| Attribute | Description |
| --- | --- |
| `provider_id` | Stable ID |
| `name` / `endpoint_metadata` | How agents discover/call it |
| `settlement_config` | Off-ramp destination, currency preferences |
| `status` | `active` \| `paused` \| `offboarded` |
| `compliance_profile` | Extra rules (e.g. higher screening for certain categories) |

#### Transaction (PaymentIntent)
Unit of work for one agent payment attempt chain (including retries under one idempotency key).

| Attribute | Description |
| --- | --- |
| `transaction_id` | Internal UUID |
| `idempotency_key` | Client-supplied; unique per agent (or per principal) |
| `agent_id` / `principal_id` | Who is paying |
| `provider_id` | Who is being paid |
| `amount` / `currency` / `network` | Economic terms (stablecoin amount, chain, etc.) |
| `ngn_equivalent` | Optional FX snapshot used for thresholds |
| `state` | See state machine below |
| `x402_payment_ref` | Facilitator / proof reference once paid |
| `created_at` / `terminal_at` | Lifecycle |

**Transaction state machine (logical):**

```
CREATED
  → COMPLIANCE_PENDING
      → COMPLIANCE_PASSED
          → AWAITING_PAYMENT_PROOF   (if not already paid)
              → SETTLEMENT_AUTHORIZED
                  → SETTLEMENT_SUBMITTED
                      → SETTLED
                      → SETTLEMENT_FAILED  → (retry policy) → SETTLEMENT_SUBMITTED
          → COMPLIANCE_FAILED (terminal or review)
          → COMPLIANCE_TIMEOUT → COMPLIANCE_PENDING | COMPLIANCE_FAILED | MANUAL_REVIEW
      → MANUAL_REVIEW → COMPLIANCE_PASSED | COMPLIANCE_FAILED
  → CANCELLED
```

Exactly one terminal business outcome per idempotency key once `SETTLED` or hard-`FAILED` under policy.

#### ComplianceCheck
One evaluation instance for a transaction (or periodic principal re-screen).

| Attribute | Description |
| --- | --- |
| `check_id` | Stable ID |
| `transaction_id` (optional) | Null for scheduled re-screens |
| `principal_id` / `agent_id` | Subjects |
| `check_type` | `identity` \| `sanctions` \| `velocity` \| `composite` |
| `policy_version` | Which rules produced the decision |
| `decision` | `pass` \| `fail` \| `review` \| `timeout` \| `error` |
| `score` / `reasons[]` | Machine-readable explainability |
| `started_at` / `completed_at` | Latency measurement |
| `provider_results[]` | Nested or linked raw provider outcomes |

#### SettlementAttempt
Each try to move value on settlement network / off-ramp.

| Attribute | Description |
| --- | --- |
| `attempt_id` | Stable ID |
| `transaction_id` | FK |
| `rail` | `stablecoin` \| `ngn_psp` \| composite |
| `external_ref` | Network/PSP ID |
| `status` | `submitted` \| `confirmed` \| `failed` \| `unknown` |
| `idempotency_token` | Token sent to rail to prevent double submit |

#### AuditEvent
Append-only security/compliance event stream.

| Attribute | Description |
| --- | --- |
| `event_id` | Monotonic or ULID |
| `event_type` | e.g. `tx.created`, `compliance.decided`, `settlement.authorized` |
| `actor` | `agent:{id}` \| `system` \| `operator:{id}` |
| `subject_refs` | transaction, principal, etc. |
| `payload` | Structured, redacted |
| `prev_hash` / `hash` | Optional hash-chain for tamper evidence |
| `occurred_at` | Event time |

### 4.3 Key relationships (ER description)

- **Principal 1—N Agent**: Every agent has exactly one responsible principal.
- **Principal 1—N IdentityVerification**: History of BVN/NIN checks; latest valid drives `kyc_status`.
- **Agent 1—N Transaction**: Agents create payment intents.
- **Provider 1—N Transaction**: Each tx targets one provider.
- **Transaction 1—N ComplianceCheck**: At least one composite check before settlement authorization; retries/re-evals create new rows.
- **Transaction 1—N SettlementAttempt**: Multiple attempts allowed under congestion/failure; only one may reach `confirmed` for a given tx (enforced by state machine + rail idempotency).
- **Any entity → AuditEvent**: Best modeled as polymorphic references or a generic subject bag; not a strict FK web.

### 4.4 Data classification (brief)

| Class | Examples | Handling |
| --- | --- | --- |
| **Restricted PII** | BVN/NIN numbers, full legal ID payloads | Minimize storage; prefer provider_ref + digest; encrypt at rest; NDPA-aligned retention |
| **Confidential** | API secrets, wallet linkage | Hash/encrypt; never in AuditEvent plaintext |
| **Internal** | Risk scores, policy versions | Access-controlled |
| **Operational** | Tx state, settlement refs | Needed for support and reconciliation |

---

## 5. Trust boundary diagram

### 5.1 Narrative flow

1. **Request entry (agent → our API)**  
   Authenticated agent calls our API to initiate a payment to a provider (or hits a protected resource that returns an x402 challenge coordinated with us).

2. **Compliance (before settlement authorization)**  
   We load principal KYC state, run/refresh sanctions and velocity policy, record `ComplianceCheck`.  
   **Only on PASS** (or policy-defined soft-pass with limits) do we authorize the next step.

3. **Payment proof (x402 facilitator)**  
   Agent pays via facilitator/rail; we verify proof (directly or via facilitator API). Payment without compliance PASS does not unlock off-ramp.

4. **Money movement (our system → settlement network → NGN off-ramp)**  
   Settlement orchestrator submits to stablecoin rail and/or PSP off-ramp **after** compliance authorization and valid payment proof. Confirmation is asynchronous.

5. **Audit**  
   Every transition writes `AuditEvent`. Compliance artifacts are retained independently of settlement success.

### 5.2 Trust boundary ASCII diagram

```
                         ║  TRUST BOUNDARY: PUBLIC / AGENTS
                         ║
   ┌─────────────────────╨──────────────────────┐
   │  AI Agent (untrusted machine principal)     │
   │  - May retry, race, or lie about outcomes   │
   └─────────────────────┬──────────────────────┘
                         │ TLS + agent credentials
                         │ Idempotency-Key
                         ▼
   ╔═════════════════════════════════════════════╗
   ║  EDGE: Agent API Gateway                    ║
   ║  - AuthN/AuthZ                              ║
   ║  - Rate limits / schema validation          ║
   ╚═════════════════════╤═══════════════════════╝
                         │
                         ▼
   ╔═════════════════════════════════════════════╗
   ║  COMPLIANCE ZONE  (hard gate)               ║
   ║  - Identity freshness (BVN/NIN status)      ║
   ║  - Sanctions / risk / velocity              ║
   ║  - Decision + AuditEvent                    ║
   ║  OUTBOUND (egress): ID & sanctions APIs     ║
   ║     ┌─────────────────────────────────┐     ║
   ║     │ BVN/NIN provider  │ Sanctions   │     ║
   ║     │ (semi-trusted)    │ (semi-tr.)  │     ║
   ║     └─────────────────────────────────┘     ║
   ║  Rule: FAIL-CLOSED on critical path unless  ║
   ║  policy explicitly allows timeout handling  ║
   ╚═════════════════════╤═══════════════════════╝
                         │ only if decision = PASS
                         ▼
   ╔═════════════════════════════════════════════╗
   ║  SETTLEMENT AUTHORIZATION ZONE              ║
   ║  - Bind PASS + amount + provider + proof    ║
   ║  - Issue settlement authorization token/row ║
   ╚═════════════════════╤═══════════════════════╝
                         │
            ┌────────────┴────────────┐
            ▼                         ▼
   ┌─────────────────┐      ┌─────────────────────┐
   │ x402 Facilitator│      │ Settlement Network  │
   │ (payment proof) │      │ + NGN Off-ramp PSP  │
   │ semi-trusted    │      │ semi-trusted rails  │
   └─────────────────┘      └──────────┬──────────┘
                                       │
                                       ▼
                              ┌─────────────────┐
                              │ NGN destination │
                              │ (bank/wallet)   │
                              └─────────────────┘

   ╔═════════════════════════════════════════════╗
   ║  AUDIT / CONTROL PLANE (internal)           ║
   ║  - Append-only logs, operator review UI     ║
   ║  - No direct “move money” without authz path║
   ╚═════════════════════════════════════════════╝
```

### 5.3 Trust statements

| Boundary | Trust assumption | Control |
| --- | --- | --- |
| Agent → API | Agent is hostile/buggy | Auth, mTLS/API keys, signed requests optional, strict idempotency |
| API → Compliance providers | Provider may be slow/wrong | Timeouts, dual-source later, fail-closed defaults, cached positive KYC with TTL |
| Compliance → Settlement auth | Must not be bypassable | Single orchestrator path; no public settle endpoint |
| Settlement rails | At-least-once / unknown status possible | Rail-level idempotency tokens, reconcile jobs, `unknown` state |
| Dashboard operators | Insider risk | RBAC, no raw secret access, dual control for manual PASS overrides |

### 5.4 Critical ordering invariant

```
∀ transaction T:
  settle_authorized(T)  ⇒  exists check C where
      C.transaction = T
      ∧ C.decision = PASS
      ∧ C.policy_version = active_at(T)
      ∧ not superseded_fail(C)
```

Compliance is **not** post-hoc monitoring only; it is a **precondition** for settlement authorization.

---

## 6. Failure modes (design from day one)

### 6.1 Compliance check timeout mid-transaction

**Scenario:** Sanctions or identity provider does not respond within SLA while a transaction is in `COMPLIANCE_PENDING`.

**Design:**

| Aspect | Decision |
| --- | --- |
| Default posture | **Fail-closed** for new principals / high-risk / above threshold amount |
| Micro-tx soft path (optional policy) | If principal has **fresh** verified KYC + recent sanctions PASS within TTL, allow **provisional PASS** with hard velocity caps; else timeout → `MANUAL_REVIEW` or `COMPLIANCE_TIMEOUT` → no settlement |
| Client experience | Return `202` / `pending` with `transaction_id`; agent must poll or webhook; do not invent success |
| Storage | Record `ComplianceCheck.decision = timeout` plus latency; never delete |
| Retry | Server-side retry with backoff to provider; client retries must use **same idempotency key** and observe existing tx |

**Anti-pattern:** Treating timeout as PASS to “keep conversion high.”

### 6.2 Settlement network congestion

**Scenario:** Chain mempool congestion, facilitator lag, or PSP queue delay after compliance already PASSed.

**Design:**

| Aspect | Decision |
| --- | --- |
| State | `SETTLEMENT_SUBMITTED` with `SettlementAttempt.status = submitted \| unknown` |
| Compliance | **Do not re-open** compliance unless policy TTL expired or amount/provider changed; congestion ≠ new risk by itself |
| Timeouts | Distinguish *our* submit timeout from *rail confirmation* delay; use reconcile workers |
| User/agent messaging | `processing` not `failed` until terminal rail failure or deadline |
| Deadline policy | Configurable `settlement_max_wait`; on expiry → mark `SETTLEMENT_FAILED` or `NEEDS_RECONCILE`, trigger ops alert; funds reconciliation runbook required |
| Backpressure | Queue depth metrics; optionally shed new non-critical traffic; never double-submit without idempotency token |

**Anti-pattern:** Creating a second settlement attempt with a new rail idempotency token while the first is still `unknown`.

### 6.3 Agent retry when payment actually succeeded (idempotency)

**Scenario:** Agent pays, network blip, agent believes failure, retries with same or different key.

**Design:**

| Layer | Mechanism |
| --- | --- |
| **API idempotency** | Require `Idempotency-Key` on create-payment; unique on `(agent_id, idempotency_key)`; return original `transaction_id` and current state |
| **Payment proof** | Dedupe on facilitator payment hash / on-chain tx hash; second attach of same proof → no-op success |
| **Settlement** | One logical settlement per transaction; rail `idempotency_token = hash(transaction_id)` (or stable derivative) |
| **Different key, same economic intent** | Cannot fully prevent; mitigate with velocity limits, duplicate detection window (same agent, provider, amount, short time → `review` or link) |
| **Response contract** | Retries always return **current** authoritative state (`SETTLED` if settled), never a second charge |

**Client contract (normative for agent SDKs later):**

1. Generate idempotency key **before** first attempt; reuse on all retries.  
2. Treat network errors as **unknown**; poll `GET /transactions/{id}` until terminal.  
3. Never mint a new key for “retry after timeout” of the same business operation.

### 6.4 Additional day-one failure modes

| Failure | Handling sketch |
| --- | --- |
| **Identity provider false negative/positive** | Manual review queue; freeze agent; do not auto-reverse settled without ops playbook |
| **Sanctions list update hits existing principal** | Async re-screen job; suspend agents; block new txs; do not silently claw back without legal process |
| **Partial off-ramp (crypto moved, NGN failed)** | Two-phase settlement records; reconciliation entity; alert; compensating actions via PSP tools |
| **Clock skew / replay** | Short-lived request signatures optional; reject stale timestamps; store nonces if signed requests enabled |
| **Dashboard operator error** | Manual overrides require reason code + dual control for high value; full audit |
| **Regional outage of all compliance providers** | Global degrade mode: block new high-risk; optional allowlist of pre-cleared principals only |

### 6.5 Consistency model summary

- **Strong consistency** for: idempotency key → transaction mapping; transaction state transitions (single writer / transactional updates).  
- **At-least-once** for: outbound webhooks, audit shipping, rail submits (hence idempotent consumers).  
- **Eventual consistency** for: settlement confirmation, analytics, dashboard views.

---

## 7. Repository structure recommendation

### 7.1 Options considered

| Option | Description |
| --- | --- |
| **A. Multi-repo** | Separate git repos: `core-api`, `compliance`, `agent-directory`, `dashboard` |
| **B. Full monorepo** | Single repo for all four from day one |
| **C. Modular monorepo (recommended)** | One monorepo for **core API + compliance + shared packages + dashboard**; **agent directory** stays in-repo as a package/service stub until it has independent scale/team/versioning needs |

### 7.2 Recommendation: **modular monorepo (Option C)**

**Decision:** Start with a **single monorepo** that contains the core API service, compliance as an **internal module** (library or colocated service package—not a separate product repo), shared domain types, and the frontend dashboard. Treat **agent directory** as a future app/package in the same repo until product boundaries force extraction.

#### Why not multi-repo now

1. **Team size / stage** — Pre-Batch-1; multi-repo tax (versioning, cross-repo PRs, shared types drift) dominates benefits.  
2. **Compliance is not a standalone product yet** — It is the critical path of the same request lifecycle as settlement. Separate repo invites API freeze too early or circular releases.  
3. **Shared domain model** — `Principal`, `Agent`, `Transaction`, `ComplianceCheck` must stay in lockstep; monorepo + shared package enforces that.  
4. **Atomic changes** — Policy change that touches API response + check schema + dashboard display should be one PR.

#### Why not “compliance as pure library forever”

Compliance should be a **bounded module** with a stable interface (`evaluate(principal, agent, intent) → Decision`) so it can later extract to a service if:

- Independent scale (CPU-heavy screening),
- Separate compliance audit isolation,
- Multi-product reuse.

Until then: **same deployable or same repo packages**, clear module boundary, **no** reach-in to settlement internals the wrong way.

#### Suggested monorepo layout (illustrative, not implementing)

```
afron/   # product monorepo (local folder may still be agent-compliance-bridge)
├── app/                     # FastAPI core (API, services, models)
├── frontend/                # React partner console + landing
├── alembic/                 # Migrations
├── docs/
│   └── adr/
│       └── 0001-system-architecture.md
└── ...
```

#### Extraction triggers (when to split repos)

| Component | Stay in monorepo until… |
| --- | --- |
| Core API | Always the heart; extract only if multi-tenant isolation requires separate trust zones |
| Compliance module | Separate **service** when latency/scale/isolation demands; still preferably same monorepo (polyglot monorepo) unless legal needs code firewall |
| Agent directory | Separate **deployable** when public read traffic dwarfs payment path; separate **repo** only if external contributors or independent release train |
| Dashboard | Separate repo if a distinct frontend team + design system ownership; otherwise keep for shared API types and Storybook-less speed |

### 7.3 Consequences of this decision

**Positive**

- Faster Batch 1 delivery and coherent ADRs → code mapping.  
- Single CI pipeline with path filters.  
- Easier enforcement of “compliance before settle” via shared tests.

**Negative / accepted costs**

- CI complexity grows with apps; mitigate with affected-path builds.  
- Access control: if contractors only need dashboard, use CODEOWNERS / sparse checkout—not a premature multi-repo split.  
- Must maintain module boundaries so monorepo does not become a ball of mud.

**Rejected alternative summary**

- **Multi-repo now:** Deferred until team or compliance isolation forces it.  
- **Compliance-only separate repo:** Rejected; coupling too high pre-product-market fit.

---

## 8. Decision summary

| Topic | Decision |
| --- | --- |
| **System role** | Own orchestration, compliance decisions, idempotency, audit; delegate x402 facilitation, BVN/NIN, sanctions lists, stablecoin + NGN rails |
| **Compliance placement** | Hard gate **before** settlement authorization |
| **Core entities** | Principal, Agent, Credential, IdentityVerification, Provider, Transaction, ComplianceCheck, SettlementAttempt, AuditEvent |
| **Timeouts** | Fail-closed by default; optional provisional path only with fresh KYC + TTL’d sanctions + strict micro-limits |
| **Congestion** | Async settlement states + reconcile; no double-submit |
| **Retries** | Mandatory idempotency keys; dedupe payment proofs; rail idempotency tokens |
| **Repos** | Modular monorepo: api + compliance package + dashboard; agent-directory in-repo until extraction triggers fire |

---

## 9. Out of scope for this ADR

- Choice of language/runtime, cloud provider, or specific BVN/sanctions vendor contracts  
- Exact HTTP routes, protobuf/JSON schemas, or SQL DDL  
- Token denomination, fee schedule, or FX oracle design (may reference sibling ASP services later)  
- Full NDPA/CBN legal opinion (engineering ADR assumes need for consent, minimization, audit)  
- Implementation of Batch 1 features

---

## 10. Next steps (after approval)

1. **ADR-0002 (optional):** API style (REST vs. RPC), auth scheme, and x402 integration mode (resource server vs. facilitator-adjacent).  
2. **Batch 1 scope freeze:** Transaction state machine + idempotency + one identity provider adapter + one sanctions adapter + mock/sandbox settlement.  
3. **Threat model lite:** STRIDE on agent API and settlement authorization.  
4. **Schema ADR or migration plan** once physical store is chosen.

---

## 11. Review checklist (for stakeholders)

- [ ] Agree that **we never settle without a recorded compliance PASS** (or documented provisional policy).  
- [ ] Agree **Principal vs Agent** split (agents are not KYC subjects alone).  
- [ ] Agree **fail-closed** timeout default for compliance.  
- [ ] Agree **idempotency key** is mandatory for payment creation.  
- [ ] Agree **modular monorepo** for Batch 1.  
- [ ] Note any regulated entity that must **own** off-ramp licenses before production NGN movement.

---

## Document history

| Version | Date | Notes |
| --- | --- | --- |
| 0.1 | 2026-07-13 | Initial proposed ADR for pre-Batch-1 review |
