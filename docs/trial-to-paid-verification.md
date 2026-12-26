# Trial-to-paid implementation review — 24 December 2026

The repository root had no AGENTS.md; the project instructions supplied in the request were used. The working tree was clean before changes. Registration, subscription services, tenant permissions/middleware, mobile attendance, Paystack, migrations and existing tests were inspected before implementation.

## Initial classification

| Requirement | Initial classification | Finding / resulting change |
|---|---|---|
| Organisation creation starts one 14-day trial | Partial | Public registration did this; other creation paths could choose paid access. All service-based creation now starts trial. |
| Aware trial start/end timestamps | Partial | End existed; added start and historical backfill anchored to the existing end or organisation creation. |
| No paid plan or card required | Complete | Public registration already worked without payment or plan selection. |
| Basic/Pro preferences cannot activate access | Partial | Public registration rejected plan input, but profile editing and legacy subscription APIs could grant entitlements. Those paths are closed. |
| Registration/onboarding/account retries cannot restart trial | Partial | Existing subscription was generally preserved; missing-subscription profile updates could create another trial. Profile edits no longer create subscriptions. |
| Central explicit trial features and quotas; no Enterprise access | Missing | Added a trial policy independent of paid catalog values. |
| Existing overview keys and catalog schema | Complete | Preserved; added trial start, overage guidance and missing schema documentation for grace/cancellation. |
| Effective access from server time without expiry job | Partial | Existing dynamic checks missed the exact trial boundary and paid-end-only records. Corrected. |
| Current Basic/Pro prices, quotas and features | Unverified | Endpoint reads current database rows. The configured Render database was unreachable; no live catalog-price claim is made. Paid prices/limits were not overwritten. |
| Enterprise contact-only | Partial | Checkout rejected Enterprise; plan-change did not. Both now reject self-service Enterprise changes. |
| Designated billing Super Admin only | Partial | Checkout/verify were restricted; other billing mutations were open to other Super Admins. Central billing mutation policy now checks primary designation and active membership/role. |
| Tenant, role, membership and suspension authority | Partial | Existing tenant scoping reused; added billing-service authority checks and suspension checks. |
| Checkout and verification request/response contracts | Complete | Existing routes and bodies retained. |
| Server-derived prices/currency/codes/tenant | Complete | Existing server-side Plan/config/tenant authority reused. |
| Starting/abandoning checkout preserves trial | Complete | Existing behavior retained and tested. |
| Activate only after trusted payment verification | Partial | Paystack did this; legacy manual activation paths did not. Legacy activation is now rejected. |
| Atomic/idempotent payment processing | Partial | Existing locks/invoices/webhook IDs reused; added stale checkout/provider-subscription protections and paid-reference replay without another provider call. |
| Duplicate/conflicting charges | Partial | Pending checkout locking existed; local expiry/reconciliation could release unresolved hosted links. Unresolved links now remain blocking. Existing recurring subscriptions must be confirmed inactive before replacement. |
| Early-conversion period policy | Partial | Existing code began at payment time; now explicitly documented and tested. |
| Browser callback alone never activates | Complete | Verification remains server-side; callback/navigation tests added. |
| Preserve data and authenticated reads after expiry | Complete | Existing behavior retained, within ordinary role/tenant permissions. |
| Account/security/billing/payment recovery | Partial | Existing exemptions retained; tightened independent billing authority and preserved active-member password setup. |
| Central web/import/bulk/session/mobile write enforcement | Partial | Existing middleware and mobile check-in service reused; boundary errors and service protections hardened. |
| Attendance policy | Partial | Blocking already existed but needed explicit documentation and mobile regression coverage. Check-in is blocked after trial/paid expiry. |
| Stable HTTP 403 codes and subscription URL | Partial | Existing codes reused; service exceptions now preserve the URL at the top level as well as envelope details. |
| Immediate restoration after confirmed payment | Complete | Existing transactional activation retained and regression-tested. |
| Central quotas/features for relevant writes | Partial | Existing create checks reused; added false-entitlement checks for operational mutations and a quota backstop for reactivation/alternate writes. |
| Concurrent quota enforcement | Missing | Added organisation-row serialization across tenant write requests and creation-service checks. Real PostgreSQL race tests added; SQLite skips them. |
| Trial-to-smaller-plan resolution without deleting data | Missing | Validate capacity before checkout; expose overage guidance if usage grows while paying. No automatic data removal. |
| Requested automated/integration verification | Unverified | Existing suite extended and run; see verification results below. |

## Implemented policy

- Trial: 14 elapsed days; 25 active users; 3 non-archived units. Includes Attendance, Reports, Notifications and User Management. Excludes Advanced Admin and Priority Support.
- Early conversion: paid access begins at verified Paystack `paid_at`, lasting one or twelve calendar months. Remaining trial days are not appended. Historical trial timestamps remain stored.
- At expiry: ordinary authenticated scoped reads and recovery remain available. Operational writes and attendance check-in are denied. Billing recovery does not promote another admin into the billing role.
- General renewal grace remains configured by `SUBSCRIPTION_GRACE_DAYS`; the existing session service continues restricting session actions/check-in to active or trial access during grace.
- Over-limit conversion is rejected before charging. If trial usage grows during an open checkout, a confirmed payment still activates the paid plan and preserves data; `limit_resolution` explains overage. Further capacity increases are denied until usage fits or a larger plan is arranged.
- Enterprise remains contact-only. Pending paid plan/cycle changes remain pending; a provider plan-switch/proration workflow is outside the existing implementation and must not be presented as applied.
- An unresolved hosted checkout remains blocking even after its local window expires. Verify/reconcile it before taking another payment; late payments outside the window require support reconciliation.

## Verification results

Automated tests use mocked Paystack responses/signatures, real Django HTTP/service/database paths and a temporary SQLite test database. Fast MD5 password hashing was selected only inside the test process; production password settings were unchanged.

Final verification on 25 December 2026 ran 192 tests: 190 passed and 2 PostgreSQL-only quota race tests were skipped. This includes the final checkout initialisation-timeout protection. Results are recorded in `trial-final-tests.log`. No automated failures remain in the selected integration suite.

`python manage.py check` passed. `python manage.py makemigrations --check --dry-run` reported no changes; it warned that the configured database could not resolve. The test runner applies migrations, including 0039, to its temporary database.

`python manage.py migrate --noinput` against the configured deployment database failed on DNS resolution before migrations could run. No deployment migration success is claimed. The two real row-lock tests require PostgreSQL and were not executed under SQLite.

No hosted test checkout, real card charge, live Paystack webhook delivery, live cancellation or live renewal was performed. No secrets were committed; no Git commit was created.

## Deployment and live verification still required

1. Restore database connectivity and apply all migrations through 0039. This backfills trial history without extending deadlines and adds retired provider subscription history.
2. Run the two `ConcurrentQuotaTests` against a PostgreSQL test database. Current project settings intentionally select SQLite whenever running `manage.py test`; configure a dedicated PostgreSQL test settings module for this check.
3. Check actual active Basic/Pro Plan rows, module mappings, entitlements and all four provider plan codes. Catalog prices/limits come from those rows, not hardcoded frontend data. Verify that trial modules exist and are globally active.
4. Configure the Paystack secret key, trusted frontend origin, webhook URL/signing configuration and grace days on the server. Keep test and live plan codes separate.
5. Exercise Basic/Pro monthly/annual hosted checkout, abandonment, return-page verification, duplicated/out-of-order webhooks, exact amounts/currency, renewal/failure/grace, cancellation and replacement recovery in staging. Confirm stored invoices and paid-through dates.
6. Inspect `reconcile_paystack` output and unresolved webhook events before retrying payment. A still-chargeable provider subscription uses payment-method recovery/support, rather than another recurring checkout.

See [API contract and sanitised examples](subscription-billing-api.md) and [Paystack configuration and staging checks](paystack-subscriptions.md).
