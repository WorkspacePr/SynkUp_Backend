# Paystack subscription integration

## Configuration

Create separate Paystack **test** monthly and annual plans for Basic and Pro. Their amounts in kobo must exactly match the `Plan` rows. Set `PAYSTACK_SECRET_KEY=sk_test_...`, `PAYSTACK_BASIC_MONTHLY_PLAN_CODE`, `PAYSTACK_BASIC_ANNUAL_PLAN_CODE`, `PAYSTACK_PRO_MONTHLY_PLAN_CODE`, `PAYSTACK_PRO_ANNUAL_PLAN_CODE`, `PAYSTACK_FRONTEND_ORIGIN`, and `SUBSCRIPTION_GRACE_DAYS` on the backend. If Paystack's newer `Paystack-Signature` header is enabled, also set `PAYSTACK_WEBHOOK_SECRET=whsec_...`. Keep these server-side. Never paste them into the frontend or commit them.

Register `https://<reachable-backend>/api/subscription/webhooks/paystack/` as the Paystack webhook URL. A localhost backend requires a tunnel for hosted callbacks. The backend accepts legacy `x-paystack-signature` using the secret key and the newer timestamped `Paystack-Signature` using the separate webhook signing secret.

## API contract

`POST /api/subscription/checkout/` accepts `{"plan_id":"basic","billing_cycle":"monthly"}` from the active primary Super Admin and returns `{"authorization_url":"https://checkout.paystack.com/...","reference":"synkup_..."}`. `annual` is the accepted annual spelling. The frontend should normalize any legacy `yearly` state before posting. The callback points at `${PAYSTACK_FRONTEND_ORIGIN}/dashboard/subscription`; that page should read the reference from the URL and call `POST /api/subscription/verify/` with `{"reference":"synkup_..."}` through the existing subscription proxy. Only the server-verified `data.status=success` activates access; retry a pending verification later.

Responses to expired writes carry `403` and `code=trial_expired` or `subscription_expired`, plus `subscription_url=/dashboard/subscription`. Limit failures carry `plan_limit_reached`, and excluded modules carry `feature_not_in_plan`. Billing and account recovery routes remain available during expiry. Existing member attendance is blocked in read-only mode. Failed renewals allow writes until the paid-through date plus `SUBSCRIPTION_GRACE_DAYS` (default 3). Non-renewal preserves the current paid period and blocks writes afterward.

Enterprise checkout remains unavailable until pricing and plan codes are configured. Upgrades during an active paid period remain scheduled; there is no proration or provider plan switch in this release. Do not represent a pending change as already active.

Only a confirmed reusable authorization from a verified transaction or the provider's updated subscription is displayed as a payment method. Invoice downloads stream a trusted Paystack PDF when available; for a paid Paystack invoice without a provider PDF, SynkUp renders a payment record from persisted invoice fields. It does not invent tax or company-registration details. Unpaid invoices without a provider PDF return 404.

### Updating an existing payment method

`POST /api/subscription/payment-method/setup/` accepts `{"return_url":"https://<configured-frontend>/dashboard/subscription"}` for the primary billing Super Admin. It returns `{"provider":"paystack","setup_id":"<uuid>","setup_url":"https://paystack.com/manage/subscriptions/...","return_url":"https://<configured-frontend>/dashboard/subscription?payment_method_setup_id=<uuid>"}`. Only the `setup_url` is the provider-managed update page. Paystack's manage link does not document a custom return redirect, so the frontend must save the `setup_id` before navigating away and offer a clear way back to its returned `return_url` (or restore the attempt from session storage when the admin navigates back). Never assume a successful change from navigation alone.

On return, call `GET /api/subscription/payment-method/setup/<setup_id>/`, which returns `{"status":"pending|success|failed","payment_method":<safe current card metadata or null>}`. It fetches the Paystack subscription and changes the local default only when that same subscription's customer, plan, and reusable authorization have changed. Pending and failed attempts preserve the old card. After success, refresh `GET /api/subscription/payment-method/`. The setup expires after 24 hours. Paystack may make a small, immediately refunded tokenization charge when the admin chooses a new card on its hosted page; SynkUp does not initiate a charge by creating the setup attempt.

Use `python manage.py backfill_subscription_trials` to preview missing trial dates and `--apply` to backfill from tenant creation. Use `python manage.py reconcile_paystack` to verify pending checkout transactions and report unresolved webhook events. Both commands require a configured backend database; reconciliation also requires the Paystack secret key.

## Staging verification

Apply migration 0037, configure test keys and plans, then run a hosted checkout, callback verification, initial `subscription.create`/`charge.success`, and a full renewal or failure cycle. Inspect unmatched webhook events and check the invoice and entitlement rows. Configure live keys, codes and webhook only after confirming prices, grace policy, support and refund process.
