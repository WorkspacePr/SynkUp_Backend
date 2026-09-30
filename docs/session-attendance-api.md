# SynkUp session and attendance API (MVP)

Base path: `/api/v1`. All requests use `Authorization: Bearer <access-token>` and the existing tenant-resolution contract. Timestamps are UTC ISO-8601 values. Mutations return `{ "success": true, "data": ..., "message": "...", "errors": null }`; errors use the project correlation-ID envelope and stable codes.

## Lifecycle

| From | Allowed next state |
|---|---|
| DRAFT | SCHEDULED, CANCELLED |
| SCHEDULED | LIVE, CANCELLED |
| LIVE | COMPLETED |
| COMPLETED | LOCKED, ARCHIVED |
| LOCKED | ARCHIVED |
| ARCHIVED / CANCELLED | none |

Every PATCH and lifecycle POST requires `version`. A stale version returns HTTP 409 `SESSION_VERSION_CONFLICT` with `current_version`. Starting, overlap checks, and check-in are transactional. Only `extend` and `late-allowance` mutate a LIVE session.

## Permission matrix

| Operation | Audience Admin | Unit Admin | Super Admin |
|---|---:|---:|---:|
| List/detail | Assigned audiences | Assigned units | Tenant-wide |
| Create/start/run/QR | Assigned audiences | No | No (MVP) |
| Attendance/live feed/export source | Assigned audiences | Assigned units | Tenant-wide |
| Correct attendance | No | Assigned unit + `correct_attendance` permission | `correct_attendance` permission |

Out-of-scope objects return a generic permission response. Tenant, role, scope, user, status, and timestamps are resolved on the server.

## Endpoints

- `GET|POST /api/v1/sessions/` — list/create. Filters: `audience_id`, `unit_id`, `status`, `date_from`, `date_to`, `search`, `page`, `page_size`.
- `GET|PATCH /api/v1/sessions/{session_id}/`
- `POST /api/v1/sessions/{session_id}/start|extend|late-allowance|complete|lock|archive|cancel/`
- `GET /api/v1/sessions/{session_id}/qr/`
- `POST /api/v1/attendance/check-in/` with `{ "qr_token": "..." }`. The attendee always comes from the access token.
- `GET /api/v1/sessions/{session_id}/attendance/summary/`
- `GET /api/v1/sessions/{session_id}/attendance/` with `status`, `search`, `recorded_from`, `recorded_to`.
- `GET /api/v1/sessions/{session_id}/events/?cursor=0` — efficient conditional-polling feed and initial session snapshot.
- `POST /api/v1/sessions/{session_id}/attendance/{record_id}/correct/` with `{ "status": "PRESENT", "reason": "..." }`.

Create example:

```json
{"audience_id":12,"name":"Friday briefing","scheduled_date":"2026-10-02","scheduled_start_at":"2026-10-02T09:00:00Z","scheduled_end_at":"2026-10-02T10:00:00Z","late_allowance_minutes":10,"eligibility_rule":{"type":"audience_members"},"qr_refresh_interval_seconds":30,"status":"SCHEDULED"}
```

Lifecycle example: `{ "version": 3 }`; cancel additionally requires `reason`; extend requires `scheduled_end_at`; late-allowance requires `late_allowance_minutes`.

## QR security

Tokens are HS256 JWS values signed only by the backend, with an algorithm allow-list and mandatory `iss`, `aud`, `typ`, `iat`, `exp`, and `jti`. Claims bind tenant, unit, audience, session, and persisted generation. The payload contains no personal data. Default clock skew is 3 seconds. Check-in revalidates the persisted token generation, live state, scope, membership, audience eligibility, server attendance window, and the database unique constraint. Logs store only a SHA-256 token fingerprint.

Required environment:

- `QR_SIGNING_KEY`: independent high-entropy secret of at least 32 random bytes; do not reuse Django `SECRET_KEY`.
- `QR_CLOCK_SKEW_SECONDS`: optional, default `3`.

The MVP live transport is conditional polling because this repository has no Channels/Redis runtime. Event types are `session.started`, `qr.rotated`, `attendance.accepted`, `attendance.rejected`, `attendance.corrected`, `session.extended`, `session.late_allowance_updated`, `session.completed`, `session.locked`, and `session.archived`. Payloads contain the event-specific changed fields; the feed always includes a current authorized snapshot.

## Error codes

Session: `SESSION_NOT_FOUND`, `SESSION_PERMISSION_DENIED`, `SESSION_INVALID_STATE`, `SESSION_VERSION_CONFLICT`, `SESSION_OVERLAP`, `SUBSCRIPTION_RESTRICTED`, `AUDIENCE_INACTIVE`, `INVALID_SESSION_TIME`, `INVALID_QR_INTERVAL`, `SESSION_LOCKED`, `SESSION_ARCHIVED`.

Check-in: `ATTENDANCE_RECORDED`, `ATTENDANCE_ALREADY_RECORDED`, `QR_INVALID`, `QR_EXPIRED`, `SESSION_NOT_LIVE`, `USER_INACTIVE`, `USER_NOT_ELIGIBLE`, `OUTSIDE_ATTENDANCE_WINDOW`, `RATE_LIMITED`.

Subscription policy assumption requiring product approval: `grace` is read-only for session creation, activation, QR generation, and attendance recording. Existing session and attendance history remains readable. Super Admin session operation is disabled for MVP; oversight and explicitly permissioned correction remain available.
