# Tenant subscription and billing API

All tenant endpoints require a SimpleJWT bearer token and resolved tenant context. Only an active tenant `Super Admin` may use them. Tenant identifiers are never accepted from request bodies.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/subscription/` | Current plan, state, renewal/expiry, price, usage, limits, entitlements, and enforcement state |
| GET | `/api/subscription/plans/` | Active Basic, Pro, and Enterprise catalog |
| POST | `/api/subscription/plan-change/` | Schedule `{ "plan": "pro" }` for the next renewal |
| POST | `/api/subscription/billing-cycle/` | Schedule `{ "billing_cycle": "annual" }` for the next renewal |
| POST | `/api/subscription/payment-method/setup/` | Create a provider-hosted setup session; raw card details are never accepted or stored |
| GET | `/api/subscription/payment-method/` | Safe display metadata only |
| GET | `/api/subscription/invoices/?page=1&page_size=20` | Tenant-scoped paginated invoices |
| GET | `/api/subscription/invoices/{invoiceId}/download/` | Authorized redirect to an HTTPS provider receipt/invoice |
| POST | `/api/webhooks/billing-provider/` | Signature-validated, idempotent provider events |

Expired and cancelled tenants retain authenticated reads. Non-billing writes return `403` with a structured `SUBSCRIPTION_*` enforcement response. Billing recovery actions remain available.

The MVP defaults to `BILLING_PROVIDER=mock`. Set a strong `BILLING_WEBHOOK_SECRET`; mock webhook signatures are the lowercase hex HMAC-SHA256 of the raw request body. A production adapter is intentionally not included and remains the deployment integration step.
