# Tenant subscription and billing API

The plan catalog at GET /api/subscription/plans/ is public and ignores bearer tokens. All other tenant billing endpoints require a SimpleJWT bearer token and resolved tenant context. Active tenant Super Admins can read billing details. Only the designated primary billing Super Admin can mutate billing, including plan/cycle changes, checkout, verification, cancellation and payment-method setup. Suspended users and foreign-tenant contexts are denied. Tenant identifiers are never accepted as authority from request bodies.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/subscription/` | Current plan, state, renewal/expiry, price, usage, limits, entitlements, and enforcement state |
| GET | `/api/subscription/plans/` | Active Basic, Pro, and Enterprise catalog |
| POST | `/api/subscription/checkout/` | `{ "plan_id": "basic", "billing_cycle": "monthly" }`; Basic/Pro and monthly/annual only |
| POST | `/api/subscription/verify/` | `{ "reference": "synkup_..." }`; server-side Paystack verification |
| POST | `/api/subscription/plan-change/` | Schedule `{ "plan": "pro" }` for the next renewal |
| POST | `/api/subscription/billing-cycle/` | Schedule `{ "billing_cycle": "annual" }` for the next renewal |
| POST | `/api/subscription/payment-method/setup/` | Create a provider-hosted setup session; raw card details are never accepted or stored |
| GET | `/api/subscription/payment-method/` | Safe display metadata only |
| GET | `/api/subscription/invoices/?page=1&page_size=20` | Tenant-scoped paginated invoices |
| GET | `/api/subscription/invoices/{invoiceId}/download/` | Authorized PDF stream |
| POST | `/api/webhooks/billing-provider/` | Signature-validated, idempotent provider events |

Expired tenants retain authenticated reads within their ordinary tenant/role scope. Operational writes, including attendance check-in, are blocked. Billing and account/security recovery remain available without granting new billing permissions. Subscription state is evaluated against server time on every request; no scheduled expiry job is required.

Paystack checkout/verification and Paystack webhooks use their dedicated service. The legacy generic billing-provider hook remains separate and cannot activate trial/paid access. `BILLING_PROVIDER=mock` is only for its legacy setup/display adapter; it is not a production payment confirmation path.

## Trial and conversion policy

New organisations receive one server-controlled 14-day trial, with aware `trial_started_at` and `trial_ends_at` timestamps. No plan selection or card is required. Existing public-registration requests that submit a plan retain their validation error; a Basic/Pro preference must remain frontend intent until checkout. Profile changes and onboarding retries never restart the trial or activate a plan.

The central policy in `api/services/trial_policy.py` grants 25 active users, 3 non-archived units, Attendance, Reports, Notifications and User Management. Advanced Admin and Priority Support are excluded. Trial access and overview limits do not depend on the paid plan catalog.

Successful early conversion ends trial access immediately and starts the paid period at the verified Paystack `paid_at` time, for one calendar month or twelve calendar months. Remaining trial days are not appended. Trial timestamps are retained as history. Navigation back from Paystack does not activate anything. Initialisation, pending verification and abandonment preserve trial dates and access.

The catalog returns persisted active Basic/Pro prices, limits and entitlements; it never accepts frontend prices or provider plan codes. Enterprise is displayed for sales contact and cannot be self-service checked out or scheduled through plan-change. Existing paid changes remain pending until a separate provider plan-switch process is implemented; do not display them as applied.

Over-capacity organisations must reduce usage during trial, select a larger plan or contact support before checkout. Pending invitations for new members reserve capacity. If usage grows during an open checkout, confirmed payment still activates the paid plan, preserves all data and reports overage in `limit_resolution`. Further capacity-increasing writes are blocked; deactivation/archival within ordinary permissions remains available. No members or units are silently removed.

## Sanitised overview example

`GET /api/subscription/` retains persisted `status` for compatibility. `read_only` and `enforcement_state` describe effective access at current server time; an expired trial may still have persisted `status: "trial"`.

```json
{
  "plan": "free_trial",
  "status": "trial",
  "billing_cycle": "monthly",
  "trial_started_at": "2026-12-24T08:00:00Z",
  "trial_ends_at": "2027-01-07T08:00:00Z",
  "renewal_or_expiry_date": "2027-01-07T08:00:00Z",
  "amount": "0.00",
  "currency": "NGN",
  "usage": {"users": {"used": 1, "limit": 25}, "units": {"used": 0, "limit": 3}},
  "feature_tier": "trial",
  "entitlements": {"attendance": true, "reports": true, "notifications": true, "user_management": true, "advanced_admin": false, "priority_support": false},
  "read_only": false,
  "enforcement_state": "normal",
  "grace_ends_at": null,
  "cancel_at_period_end": false,
  "pending_change": null,
  "limit_resolution": {"users_over_by": 0, "units_over_by": 0, "message": "If usage exceeds a paid limit, archive units or deactivate members, or contact support to upgrade. Existing data is retained; capacity-increasing writes are blocked."}
}
```

Blocked operational writes return HTTP 403 with these stable top-level fields (additional error-envelope and usage fields may be included):

```json
{
  "code": "trial_expired",
  "message": "Your subscription status 'trial_expired' does not allow this write action.",
  "subscription_url": "/dashboard/subscription"
}
```

Other stable billing enforcement codes are `subscription_expired`, `plan_limit_reached` and `feature_not_in_plan`. Billing authority errors remain permission errors.
