# SynkUp mobile member API

Canonical prefix: `/api/member/`. The existing tenant dashboard routes and DTOs remain available. Member routes use Bearer access JWTs issued by the existing mobile login. Organisation authority comes from the signed `organization_id` claim and the current active membership, never a request parameter. Administrative roles do not confer audience eligibility.

## Routes

| Method | Path after `/api/member/` | Implementation |
|---|---|---|
| POST | attendance/scan/ | New mobile adapter over the existing QR verifier, check-in writer, audit events and attendance uniqueness constraint |
| GET | attendance/ | New own-record projection, filters and pagination |
| GET | attendance/{id}/ | New own-record lookup; foreign/unknown IDs return 404 |
| GET | sessions/ | New audience-assigned projection, filters and pagination |
| GET | sessions/{id}/ | New assigned-session lookup; foreign/ineligible IDs return 404 |
| GET | dashboard/ | New personal dashboard over the same records and lifecycle rules |
| GET | organisation/ | New safe organisation projection |
| GET, PATCH | preferences/ | New durable membership preferences |
| POST | auth/find-organization/ | Existing organisation discovery |
| POST | auth/login/ | Existing direct mobile JWT login, email/member identifier support |
| POST | auth/refresh/ | Existing rotating refresh flow, with account/password revocation checks |
| GET | auth/me/ | Existing identity response; no token issuance |
| POST | auth/logout/ | Existing logout auditing, with required matching refresh-token revocation |
| POST | auth/forgot-password/ | Existing reset email flow, with mobile organisation-bound token |
| POST | auth/reset-password/ | Existing password validation/reset service, single-use token and organisation check |
| POST | auth/register/ | Existing user-access invitation setup flow; no public registration |
| POST | profile/change-password/ | Existing current-password check/password policy; invalidates older mobile tokens |

The full machine-readable contract is [member-api-openapi.yaml](member-api-openapi.yaml). Live application schema remains `/api/api/schema/` and Swagger `/api/api/docs/`.

## Scan examples

```http
POST /api/member/attendance/scan/
Authorization: Bearer <access>
Idempotency-Key: 747c9a74-62fc-4a0b-a239-5714795c8bcc
Content-Type: application/json

{"payload":"<raw JWT QR content from the dashboard>"}
```

Only `payload` is accepted. It must be a string containing a signed QR JWT, at most 8192 characters. The key is required: 1–128 ASCII letters/digits or `.`, `_`, `:`, `-`. Use a fresh UUID for each new attempt and retain it for transport retries of that attempt.

HTTP 201 (illustrative IDs and timestamps; responses use actual stored IDs):

```json
{
  "status": "success",
  "record": {
    "id": "07cfa2de-2e60-4420-b60b-e10501bdb4ba",
    "sessionId": "53cbdbd0-d884-431e-8286-eaafbe31640d",
    "sessionName": "Software Engineering",
    "audience": "Computer Science 401",
    "confirmedAt": "2026-11-18T09:03:00Z",
    "status": "Present",
    "manager": "Dr. Jane Doe",
    "organisation": "Example University"
  },
  "server_time": "2026-11-18T09:03:00Z"
}
```

New key after the same attendance was recorded, HTTP 409:

```json
{"status":"duplicate","code":"duplicate","message":"Attendance has already been recorded.","existingRecordId":"07cfa2de-2e60-4420-b60b-e10501bdb4ba"}
```

Domain failure example, HTTP 400:

```json
{"status":"expired","code":"expired","message":"The QR code has expired."}
```

| Domain code/status | HTTP | Meaning |
|---|---|---|
| invalid_qr | 400 | Invalid signature, structure, claims, database binding or superseded QR generation |
| expired | 400 | QR expiry exceeded, allowing configured clock skew |
| not_started | 409 | Scheduled session has not been opened, or scheduled start is still in the future |
| closed | 409 | Ended, closed early, cancelled or otherwise not accepting attendance |
| wrong_org | 403 | Generic organisation mismatch; no foreign tenant/session details |
| ineligible | 403 | No active audience membership, or audience no longer active |
| duplicate | 409 | Own record already exists |
| idempotency_conflict | 409 | Same member/organisation/operation key, different payload |
| server_error | 503 | Signing configuration or database verification temporarily unavailable; retryable |

Authentication, membership, plan/subscription, validation and throttling errors use the existing standard error envelope (`code`, `message`, `fieldErrors`, `details`, `actionHint`, `correlationId`). Typical stable codes are `AUTHENTICATION_REQUIRED`, `TOKEN_NOT_VALID`, `AUTHENTICATION_FAILED`, `ACCESS_DENIED`, `VALIDATION_ERROR`, `RESOURCE_NOT_FOUND`, `THROTTLED`, plus existing subscription/plan restriction codes. Missing/expired authentication is 401; authenticated membership/account restrictions are 403. Honour `Retry-After` on 429. `network` is never a backend scan result.

The request fingerprint and completed domain response are stored transactionally in `MemberScanRequest`, scoped through the organisation membership and scan-specific table. Identical key/payload retries replay the exact stored body and HTTP status, including the original `server_time`. No extra attendance/rejection write occurs on replay. Transient 503 failures are not cached. Membership-row and session-row locks plus `uniq_attendance_user_session` prevent concurrent duplicates. Raw QR content is neither stored nor logged; only its fingerprint is retained. QR validation uses server time, signed claims and the persisted generation; any newer generation revokes older codes immediately. Present means server confirmation is at or before scheduled start plus late allowance; later accepted scans are Late. Attendance stops at scheduled end or early closure.

## History and sessions

```http
GET /api/member/attendance/?search=engineering&status=Present&date_from=2026-11-01&date_to=2026-11-30&page=1&page_size=20
Authorization: Bearer <access>
```

Each `results` item is the AttendanceRecord above. Absences have `status: "Absent"` and `confirmedAt: null`. Corrections use `corrected_status` consistently in the displayed record, filters and dashboard summary. Empty history:

```json
{"count":0,"next":null,"previous":null,"results":[]}
```

History sorts by descending session start, then descending record ID. `status` accepts exactly `Present`, `Late`, `Absent`. Dates use inclusive `YYYY-MM-DD` session-start dates in the organisation timezone, with UTC fallback for missing/invalid configuration. Invalid dates, reversed ranges, invalid status, non-positive pagination or page sizes over 100 return 400. Defaults: page 1, page size 20. Pages beyond the result set return 404.

```http
GET /api/member/sessions/?state=active&date_from=2026-11-18&page=1&page_size=20
Authorization: Bearer <access>
```

```json
{
  "count":1,"next":null,"previous":null,
  "results":[{
    "id":"53cbdbd0-d884-431e-8286-eaafbe31640d",
    "name":"Software Engineering","audience":"Computer Science 401","manager":"Dr. Jane Doe",
    "startsAt":"2026-11-18T09:00:00Z","endsAt":"2026-11-18T10:00:00Z",
    "state":"active","canMarkAttendance":true,"attendanceRecordId":null
  }],
  "server_time":"2026-11-18T09:01:00Z"
}
```

Session filters: `state=upcoming|active|ended|cancelled`, dates and pagination as above. Sessions sort by ascending scheduled start, then ID. Drafts are never exposed. `LIVE` within its scheduled window is active; scheduled but unopened sessions are upcoming; early closure/completed/locked/archived sessions are ended; cancellation takes precedence over timestamps. `canMarkAttendance` requires active state, an active audience, and no own record. Scan remains the final authority for subscription limits, QR validity and eligibility.

`GET /api/member/sessions/{id}/` returns `{"session": <Session>, "server_time": "..."}`. `GET /api/member/attendance/{id}/` returns the AttendanceRecord directly. Session access requires current audience assignment joined before the session ended, or a retained own attendance record. Removing audience membership does not expose anyone else's history or delete existing personal records. No session response includes QR credentials.

## Dashboard, organisation and preferences

Empty personal dashboard, `GET /api/member/dashboard/`:

```json
{
  "server_time":"2026-11-18T09:01:00Z",
  "summary":{"present":0,"late":0,"absent":0,"total":0,"attendance_rate":0},
  "active_sessions":[],"upcoming_sessions":[],"recently_ended_session":null,"latest_record":null
}
```

All active assigned sessions are returned; upcoming sessions are limited to the next three. Recently ended uses the effective early/scheduled end within the preceding two hours. Latest record uses newest session start and ID. Summary counts all own persisted effective outcomes, independently of pagination; `total=present+late+absent`, rate is `round((present+late)/total*100)`, or zero. Open/pending outcomes do not become absences.

`GET /api/member/organisation/`:

```json
{"id":"12","name":"Example University","subdomain":"example","code":"EXAMPLE","logo":null,"supportEmail":null,"timezone":"Africa/Lagos"}
```

There is no dedicated organisation-code or support-email field in the existing model. `code` is the uppercase subdomain; `supportEmail` uses `official_email`, or null. Logo is its absolute media URL, or null. Billing, settings, secrets and other memberships are excluded.

`GET /api/member/preferences/` defaults to `{"session_alerts_enabled":true}`. To change it:

```http
PATCH /api/member/preferences/
Authorization: Bearer <access>
Content-Type: application/json

{"session_alerts_enabled":false}
```

HTTP 200 returns exactly the saved object. Only actual JSON booleans are accepted; unknown fields, null, strings/numbers and empty PATCH bodies return 400. Preferences are per membership and control in-app alerts only.

## Existing mobile authentication contracts

| Path after `/api/member/` | Exact request body | Successful response |
|---|---|---|
| auth/find-organization/ | `{"subdomain":"example"}` | Existing discovery/branding response, documented in OpenAPI |
| auth/login/ | `{"organization_identifier":"example","login_identifier":"jane@example.com","password":"...","remember":false}` | Identity fields plus `tokens: {access, refresh}` |
| auth/refresh/ | `{"refresh":"..."}` | `{"access":"...","refresh":"..."}`; save both rotated tokens |
| auth/me/ (GET) | None | `user`, `organization`, `membership`, `access`, `onboarding`, `redirect_target`; no tokens |
| auth/logout/ | `{"refresh":"..."}` | `{"message":"Logout successful"}` |
| auth/forgot-password/ | `{"email":"jane@example.com","organization_hint":{"subdomain":"example"}}` | `{"message":"If the account exists, a reset link will be sent."}` for known and unknown accounts |
| auth/reset-password/ | `{"organization_hint":{"subdomain":"example"},"uid":"<uid from email>","token":"<token from email>","new_password":"..."}` | `{"message":"Password reset successful"}` |
| auth/register/ | `{"token":"<invitation token>","password":"...","password_confirm":"..."}` | `{"message":"Invitation accepted successfully","invitation_id":7,"organization_id":12,"user_id":34,"created_user":false,"already_accepted":false}`; then log in |
| profile/change-password/ | `{"current_password":"...","new_password":"...","new_password_confirm":"..."}` | `{"message":"Password updated successfully."}` |

Authenticated routes require Bearer JWT. Discovery/login/register/reset request/reset confirmation/refresh are public but validate their respective credentials or tokens. Authentication throttles use the existing `tenant_login`, `tenant_password_reset_request` and `tenant_password_reset_confirm` scopes; scans use `attendance_check_in`.

Logout requires the current refresh token and verifies both user and organisation before blacklisting. Delete access and refresh tokens locally on success. The already-issued access JWT remains valid until its expiry under the existing JWT policy. Password changes/resets invalidate older mobile access/refresh tokens through password revision checks; newly issued tenant tokens include a password-hash revision claim. Legacy tokens without this claim use the existing second-resolution password-change timestamp check. Mobile reset links now carry a signed organisation/UID binding with a 15-minute lifetime; old unbound mobile reset links must be requested again. Dashboard reset links keep their existing format. Invitation acceptance is transactionally locked and consumed once on the mobile route.

## Absence execution policy

The existing attendance model supported only Present/Late and no durable absence finaliser. Migration 0033 adds ABSENT to that same model and permits a null confirmation timestamp. Migration 0034 adds a finalisation marker on the existing session. There is no separate attendance ledger.

Finalisation runs synchronously on administrative complete/lock/archive transitions, and before member history/dashboard reads for eligible sessions that elapsed naturally. Run `python manage.py finalize_attendance` every minute in the existing job scheduler for timely background completion even when nobody opens the app. It is idempotent, locks the session and uses the existing unique member/session constraint. It does not finalise open, cancelled, draft or never-opened scheduled sessions. An early closure before scheduled start creates no absences.

Absences are created only for currently active audience members who joined no later than scheduled start and have active organisation membership, excluding existing outcomes. Users added after the start are conservatively excluded from absence finalisation; they can still scan while open. The schema does not retain historical audience removal/reactivation timestamps or a per-session eligibility snapshot. Consequently, exact retrospective absence reconstruction for removed/re-added users is not possible. The implementation retains real existing records and deliberately does not invent those historical absences. Existing finalised sessions are not repeatedly backfilled after roster changes.

## Deployment and verification

1. Deploy the code and run `python manage.py migrate`. New migrations: `0033_alter_attendancerecord_corrected_status_and_more`, `0034_attendancesession_attendance_finalized_at`.
2. Keep the same securely configured `QR_SIGNING_KEY` (at least 32 bytes) on dashboard and scan workers; never generate a new key per process. Existing `QR_CLOCK_SKEW_SECONDS` applies to issue/expiry validation. No new mandatory environment variables are introduced.
3. Retain the installed SimpleJWT blacklist application and apply its migrations. Refresh rotation remains enabled. Configure the existing throttle rates and shared cache as appropriate for multiple workers.
4. Schedule `python manage.py finalize_attendance` every minute; run it once after reviewing the conservative historical policy above. Do not delete `MemberScanRequest` rows while clients can retry their keys; no automatic retention deletion is introduced.
5. Regenerate the focused contract with `python manage.py spectacular --urlconf api.member_schema_urls --file docs/member-api-openapi.yaml --validate --fail-on-warn`.

Regression command:

```powershell
python manage.py test api.test_member_api api.test_member_auth api.test_session_attendance api.test_tenant_rbac api.test_account_profile api.test_super_admin_dashboard api.test_unit_admin_dashboard api.test_security_recovery --settings=synkupProject.member_test_settings --noinput
```

The dedicated test settings use fast test-only password hashing. Never use that settings module for the application server. By default tests use isolated SQLite. To repeat concurrency tests against PostgreSQL, set `SYNKUP_TEST_DATABASE_URL` to a disposable test-capable PostgreSQL connection and use the same settings module. SQLite tests exercise genuine parallel scans, retryable lock contention, exact replay and uniqueness; PostgreSQL row-lock behaviour must also be checked in a PostgreSQL-enabled environment.

Verification on 19 November 2026: **98 tests passed** across two runs: 79 covering member API/authentication, session attendance, account profile and v1 audience management; 19 covering tenant RBAC, Super Admin/Unit Admin dashboards and security recovery. The focused OpenAPI export passed `--validate --fail-on-warn` with no warnings/errors. `makemigrations --check --dry-run --settings=synkupProject.member_test_settings` reported no model changes awaiting migrations. Tests apply migrations to an isolated SQLite database; the production database was not changed. Fixtures include the required primary administrator and align the older Unit Admin session-creation assertion with the existing scoped RBAC policy.

List/session projections use select-related joins, correlated eligibility queries and one batched own-record lookup. History filtering/pagination occurs in SQL; dashboard aggregates all personal effective outcomes. Finalisation scans only unfinalised ended sessions, recording its marker to avoid repeated per-session work. Tests assert that list query counts do not grow per returned session.

Frontend integration changes: use camelCase member DTOs; allow nullable `confirmedAt`; display authoritative `state` and `canMarkAttendance`; treat manager/organisation names as display values; use session detail's `session` wrapper and `server_time`; persist rotated refresh tokens; retain scan idempotency keys across transport retries; parse domain errors separately from standard API errors; send refresh in logout; retrieve identity with GET me instead of refreshing tokens for identity. These routes do not register or deliver push notifications.

Environment limitation: this workspace cannot resolve the configured production PostgreSQL host, so production migrations/deployment and PostgreSQL-specific row-lock verification have not been executed here. Migrations and concurrent scans are verified on isolated SQLite. The existing full-project schema has unrelated serializer-inference issues in report/audience viewsets; the focused member schema validates independently.

An additional broader run including `api.test_reports` found five report-test issues: three report access/filter assertions, a test fixture passing `scope` twice, and a Windows temporary-file cleanup error caused by an open download handle. These are outside the mobile member routes; that run is not an all-green project-wide result. The focused command above includes the administrative session and dashboard regression tests.
