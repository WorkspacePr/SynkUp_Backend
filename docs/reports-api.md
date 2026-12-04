# Reports API

## 1. Overview of the Backend Architecture for Reports

The Reports backend is a tenant-scoped DRF surface centered on `ReportViewSet` at
`/api/reports/`. Swagger operations are grouped under `Tenant - Reports`.

It uses:

- `Reports` for the durable tenant report request, scope, file metadata, lifecycle, and expiry.
- `ReportGenerationJob` for persistent queued report-generation work.
- `AttendanceSession`, `AttendanceRecord`, `OrganizationUsers`, `OrganizationAudience`, and `AudienceMember` as the report source of truth.
- the existing tenant-context resolver, organization-role scope checks, and `TenantAuditLog` service.
- `Notifications` for ready and failed report events.
- `api.services.report_storage` as the private storage boundary.

Design choices:

- the organization is always resolved from the authenticated tenant context; `organization_id` is not accepted in request payloads.
- report creation returns immediately with `generating`; a worker creates CSV files separately.
- Super Admin can request organization-wide and restricted reports. Unit Admin and Audience Admin can only request data within assigned scopes.
- ready reports have a 24-hour expiry. A download URL is signed, user-bound, tenant-bound, and never exposes a permanent storage URL.
- failure details and storage keys are retained internally and are never returned to clients.
- failed and expired reports are regenerated from the original metadata and create an audit event.

## 2. Endpoint Table

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/reports/` | Paginated report history with filters |
| `POST` | `/api/reports/` | Request asynchronous CSV generation |
| `GET` | `/api/reports/{reportId}/` | Read report status and safe metadata |
| `POST` | `/api/reports/{reportId}/regenerate/` | Requeue a failed or expired report |
| `GET` | `/api/reports/{reportId}/download/?token=...` | Download a ready report through a signed link |

## 3. Schema Definitions

### Report Resource

```json
{
  "report_id": 42,
  "name": "Attendance Summary - 2026-08-07",
  "report_type": "attendance_summary",
  "scope": "unit",
  "unit": 1,
  "audience": null,
  "filters": {
    "start_date": "2026-08-01",
    "end_date": "2026-08-07"
  },
  "requested_format": "csv",
  "status": "ready",
  "file_name": "Attendance Summary - 2026-08-07.csv",
  "expires_at": "2026-08-08T14:30:00Z",
  "completed_at": "2026-08-07T14:30:00Z",
  "created_at": "2026-08-07T14:29:51Z",
  "generated_by": 25,
  "generated_by_username": "favour",
  "safe_failure_message": null,
  "download_url": "https://api.example.com/api/reports/42/download/?token=...",
  "download_eligible": true
}
```

`report_type` values are `attendance_summary`, `user_roster`, `audience_report`, and
`unit_overview`. `scope` values are `organization`, `unit`, and `audience`.
`status` values are `generating`, `ready`, `failed`, and `expired`.

### Create Request

```json
{
  "name": "Week one attendance",
  "report_type": "attendance_summary",
  "scope": "unit",
  "unit_id": 1,
  "start_date": "2026-08-01",
  "end_date": "2026-08-07",
  "requested_format": "csv"
}
```

Rules:

- `unit_id` is required for `unit` scope.
- `audience_id` is required for `audience` scope; an optional `unit_id` must match that audience.
- organization scope cannot send a unit or audience.
- `audience_report` requires audience scope. `unit_overview` cannot use audience scope.
- date ranges are inclusive ISO dates, must be ordered, and cannot exceed 366 days.
- when both dates are omitted, the backend uses the previous 30 days through today.
- CSV is the only currently supported output format.

### Standard Paginated List Contract

```json
{
  "count": 42,
  "next": null,
  "previous": null,
  "results": []
}
```

Supported query parameters:

- `search`: report name or type.
- `report_type`: one of the report type values.
- `status`: one of the report lifecycle values.
- `generated_after` and `generated_before`: inclusive request dates.
- `generated_by`: Super Admin only.
- `page` and `page_size`, maximum `100`.
- `ordering`: `created_at`, `name`, `report_type`, or `status`; prefix with `-` for descending.

## 4. Authorization, Download, and Errors

All endpoints require an active tenant membership and resolved tenant context. A report outside
the current tenant is returned as not found and cannot be downloaded, regenerated, or inferred.
Non-Super Admins only see reports they generated.

A ready report exposes `download_url`; it is valid for 24 hours and additionally requires the
same generating user and tenant context. Once expired, the download endpoint returns `410`:

```json
{
  "status": "expired",
  "message": "This report has expired. Regenerate it to download a fresh copy."
}
```

The project-standard error envelope is used for validation, authorization, and not-found errors.

## 5. Worker and Storage Setup

Apply `api.0026_report_generation_backend`, then run the worker independently from the web process:

```bash
python manage.py generate_reports --watch
```

Keep this running in a second terminal alongside `runserver`. It polls every three seconds
and processes up to 25 jobs per batch. Configure with `--interval 3 --batch-size 25`.
Without `--watch`, the command drains the current queue once and exits; it does not process
reports requested later. A report stays `generating` while its job is queued or running.
The frontend should poll the report detail endpoint until `ready` or `failed`, then refresh
the signed download link. Restarting the worker picks up existing queued reports.

Run continuous mode under a deployment worker supervisor, or schedule the one-shot command.
The worker needs the same database and private report storage as the web process.
Local exports are written outside
`MEDIA_ROOT` to `REPORT_STORAGE_ROOT` (default: `private_reports`). For production object storage,
set `REPORT_STORAGE_CLASS` to a private Django storage backend. The backend must not return public
or permanent object URLs.
