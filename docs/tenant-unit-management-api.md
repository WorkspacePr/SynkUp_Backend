# Unit Management API

## 1. Overview of the Backend Architecture for Unit Management

The Unit Management backend is implemented as a tenant-scoped DRF surface centered on `UnitViewSet` at `/api/units/`. It uses:

- `Unit` as the governance boundary record.
- `OrganizationUsers.unit` for one-unit-per-user membership.
- `OrganizationAudience.unit` for unit-contained audiences.
- `OrganizationUserRole` with role `Unit Admin` for unit admin assignment.
- `TenantAuditLog` for append-only governance and operational audit trails.
- plan enforcement through `plan_enforcement_service`.

Design choices:

- `GET /api/units/{unitId}/` is an aggregated unit detail endpoint for header, summary, warnings, admin assignments, capabilities, and preview data.
- large child collections remain separate paginated endpoints:
  - `/api/units/{unitId}/audiences/`
  - `/api/units/{unitId}/users/`
  - `/api/units/{unitId}/audit-logs/`
- lifecycle is archive-first: a unit must be archived before it can be restored or permanently deleted.
- report export is async-facing and returns a queued job contract.

## 2. Endpoint Table

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/units/overview/` | Unit overview cards and featured unit cards |
| `GET` | `/api/units/` | Paginated units list with search/filter/sort |
| `POST` | `/api/units/` | Create unit |
| `GET` | `/api/units/{unitId}/` | Aggregated unit detail |
| `PATCH` | `/api/units/{unitId}/` | Edit unit metadata and optional admin sync |
| `DELETE` | `/api/units/{unitId}/` | Permanently delete an already archived unit |
| `POST` | `/api/units/{unitId}/archive/` | Archive unit with reason and confirmation |
| `POST` | `/api/units/{unitId}/restore/` | Restore an archived unit |
| `GET` | `/api/units/admin-candidates/` | Searchable, paginated picker for assignable unit admin candidates |
| `GET` | `/api/units/{unitId}/admins/` | List assigned unit admins |
| `POST` | `/api/units/{unitId}/admins/assign/` | Assign admin to unit |
| `POST` | `/api/units/{unitId}/admins/remove/` | Remove admin from unit |
| `POST` | `/api/units/{unitId}/admins/reassign/` | Reassign admin |
| `GET` | `/api/units/{unitId}/audiences/` | Paginated audiences under a unit |
| `GET` | `/api/units/{unitId}/users/` | Paginated users in a unit |
| `GET` | `/api/units/{unitId}/audit-logs/` | Paginated unit-scoped audit logs |
| `POST` | `/api/units/{unitId}/reports/export/` | Queue unit report export |
| `POST` | `/api/units/bulk/users/assign/` | Bulk assign users into a unit |
| `POST` | `/api/units/bulk/users/move/` | Bulk move users between units |
| `POST` | `/api/units/bulk/admins/assign/` | Bulk assign unit admins |
| `POST` | `/api/units/bulk/admins/remove/` | Bulk remove unit admins |

## 3. Schema Definitions

### Unit Resource

```json
{
  "unit_id": 12,
  "name": "Lagos Campus",
  "short_code": "LAG",
  "status": "active",
  "lifecycle_status": "active",
  "type": "campus",
  "description": "Main operations campus",
  "location": "Ikeja",
  "city": "Lagos",
  "state_region": "Lagos",
  "country": "Nigeria",
  "created_at": "2026-07-09T10:00:00Z",
  "updated_at": "2026-07-09T12:00:00Z"
}
```

### Create / Update Request

```json
{
  "name": "Lagos Campus",
  "short_code": "LAG",
  "type": "campus",
  "description": "Main operations campus",
  "location": "Ikeja",
  "city": "Lagos",
  "state_region": "Lagos",
  "country": "Nigeria",
  "status": "active",
  "assigned_admin_ids": [44, 45],
  "last_updated_at": "2026-07-09T12:00:00Z"
}
```

### Aggregated Detail Response

```json
{
  "data": {
    "unit_id": 12,
    "name": "Lagos Campus",
    "short_code": "LAG",
    "status": "active",
    "total_users": 320,
    "total_audiences": 18,
    "active_sessions": 3,
    "critical_alerts_count": 0,
    "health_state": "healthy",
    "warnings": [],
    "restrictions": [],
    "assigned_admins": [],
    "action_availability": {},
    "audience_preview": [],
    "links": {},
    "plan_usage": {}
  }
}
```

### Standard List Contract

```json
{
  "data": [],
  "meta": {
    "pagination": {
      "page": 1,
      "pageSize": 20,
      "total": 0,
      "totalPages": 0,
      "hasNext": false,
      "hasPrevious": false
    },
    "filters": {},
    "emptyState": null,
    "query": {}
  },
  "planUsage": {}
}
```

### Admin Candidate Picker Response

```json
{
  "data": [
    {
      "user_id": 44,
      "name": "Jane Doe",
      "email": "jane@example.com",
      "role": "Member",
      "eligible_roles": ["Unit Admin"],
      "status": "active",
      "assigned_unit_id": 12,
      "current_scope": {
        "assigned_unit_id": 12,
        "assigned_unit_name": "Lagos Campus",
        "role_assignments": [
          {
            "role": "Member",
            "unit_id": null,
            "unit_name": null,
            "audience_id": null,
            "audience_name": null
          }
        ]
      },
      "is_primary_admin": false
    }
  ],
  "meta": {
    "pagination": {
      "page": 1,
      "pageSize": 20,
      "total": 1,
      "totalPages": 1,
      "hasNext": false,
      "hasPrevious": false
    },
    "query": {
      "assignable_to": "unit",
      "unit_id": 12,
      "q": "jane"
    }
  }
}
```

## 4. Permission Matrix

| Capability | Super Admin | Unit Admin | Audience Admin |
|---|---|---|---|
| View units | Yes | Assigned unit only | Parent unit visibility only |
| Switch units | Yes | No | No |
| Create unit | Yes | No | No |
| Edit unit | Yes | No | No |
| Archive unit | Yes | No | No |
| Restore unit | Yes | No | No |
| Delete archived unit | Yes | No | No |
| Assign unit admins | Yes | No | No |
| Remove unit admins | Yes | No | No |
| View users in unit | Yes | Assigned unit only | Parent unit only if visible |
| Move users across units | Yes | No cross-unit moves | No |
| View audiences in unit | Yes | Assigned unit only | Parent unit only |
| Create audience in unit | Yes | Assigned unit only | No |
| Export unit report | Yes | Assigned unit only | No |
| View unit audit logs | Yes | Assigned unit only | No |

## 5. Validation and Business Rules

- unit names must be unique per tenant, case-insensitive.
- short codes must be unique per tenant when provided.
- an active unit may be created without an assigned unit admin so a new tenant
  can establish its first unit before creating unit-scoped users. It is returned
  with the critical `UNIT_NO_ASSIGNED_ADMIN` governance warning.
- after creation, active unit updates and administrator removal retain the
  at-least-one-admin safeguard.
- draft units may exist without admin assignment.
- assigned unit admins must:
  - belong to the same tenant,
  - have active membership,
  - already belong to the target unit.
- audience and user reads are always unit-scoped.
- bulk assign does not move a user from another unit; it fails that record.
- bulk move deactivates source-unit audience memberships by default.
- archive is blocked when the unit still has:
  - active users,
  - active audiences,
  - active sessions.
- direct deletion of active or draft units is blocked.
- restore is available only for archived units.
- permanent delete is available only for archived units and remains Super Admin-only.
- optimistic concurrency is supported through `last_updated_at`.

## 6. Error / Warning / Empty State Contract

### Error Payload

```json
{
  "code": "UNIT_ARCHIVE_BLOCKED",
  "message": "This unit cannot be archived until dependent records are resolved.",
  "fieldErrors": {},
  "details": {
    "blockers": []
  },
  "actionHint": "Move users, archive audiences, and close active sessions before retrying.",
  "correlationId": "0f46..."
}
```

### Common Error Codes

- `AUTHENTICATION_REQUIRED`
- `ACCESS_DENIED`
- `RESOURCE_NOT_FOUND`
- `VALIDATION_ERROR`
- `UNIT_NOT_FOUND`
- `UNIT_ARCHIVE_BLOCKED`
- `UNIT_DELETE_REQUIRES_ARCHIVED_STATE`
- `UNIT_RESTORE_REQUIRES_ARCHIVED_STATE`
- `UNIT_CONFLICT`
- `UNIT_ADMIN_NOT_FOUND`
- `UNIT_ARCHIVE_ENDPOINT_REQUIRED`
- `PLAN_UNIT_LIMIT_REACHED`
- `SUBSCRIPTION_*`
- `USER_ALREADY_IN_ANOTHER_UNIT`
- `USER_NOT_IN_SOURCE_UNIT`

### Warning Codes

- `UNIT_NO_ASSIGNED_ADMIN`
- `UNIT_DRAFT`
- `UNIT_HAS_ACTIVE_SESSIONS`
- `UNIT_HAS_CRITICAL_ALERTS`
- `BULK_PARTIAL_FAILURE`

### Empty State Codes

- `NO_UNITS_YET`
- `NO_UNITS_MATCH`
- `NO_ASSIGNED_ADMINS`
- `NO_UNIT_AUDIENCES`
- `NO_UNIT_USERS`
- `NO_UNIT_AUDIT_EVENTS`

## 7. Audit Log Event List

- `Created unit '{name}'`
- `Updated unit '{name}'`
- `Archived unit '{name}'`
- `Restored unit '{name}'`
- `Deleted archived unit '{name}'`
- `Assigned unit admin '{email}'`
- `Removed unit admin '{email}'`
- `Bulk assigned users to unit '{name}'`
- `Bulk moved users from '{from}' to '{to}'`
- `Triggered unit report export for '{name}'`
- denied unit governance attempts are logged with `result=denied`

Audit record shape is append-only and includes:

- actor user
- actor role
- organization
- unit
- optional audience
- target entity type/id/display
- result
- reason
- before data
- after data
- metadata
- created timestamp

## 8. Bulk Operations Design

- max batch size is `100`.
- bulk unit operations are synchronous in this implementation.
- partial success is supported and returned per-record.
- bulk archive is deliberately not exposed.
- bulk audience actions are not exposed from the unit surface yet.
- report export is queue-based and returns `202 Accepted`.

## 9. Recommended Implementation Order

1. Ship `overview`, `list`, `detail`, `create`, `edit`, and `archive`.
2. Enable unit admin assignment and unit-scoped users/audiences.
3. Wire frontend mock flows to real contracts.
4. Adopt unit audit log view in the detail overflow actions.
5. Integrate bulk user assignment/move and admin bulk actions.
6. Connect report export polling once the report worker is implemented.
