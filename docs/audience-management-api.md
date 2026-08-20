# Audience Management API

## 1. Overview of the Backend Architecture for Audience Management

The Audience Management backend is a tenant-scoped DRF surface centered on
`AudienceViewSet` at `/api/audiences/`. It reuses the established tenant
context, RBAC, pagination, sorting, plan enforcement, and tenant audit services.

- `OrganizationAudience` is the unit-contained audience record.
- `AudienceMember` is the persisted active/historical membership record.
- `OrganizationUserRole` with role `Audience Admin` is the audience-manager assignment.
- `Invitations.invited_audience` is the pending invitation source of truth.
- `TenantAuditLog` is the audit/activity source; no dashboard health data is fabricated.
- status remains compatible with the existing model: `active` and `inactive` are
  represented by `is_active`; `archived` is represented by `is_archived`.

All reads start with tenant-scoped querysets. Unit Admin visibility and mutation
are additionally constrained in the service layer to explicit Unit Admin role
assignments. Request payload `unit_id` never broadens that scope.

## 2. Endpoint Table

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/audiences/` | Paginated audience list with search, filters, and sorting |
| `POST` | `/api/audiences/` | Create audience, optionally with initial Audience Admins |
| `GET` | `/api/audiences/overview/` | Audience screen summary metrics |
| `GET` | `/api/audiences/{audienceId}/` | Audience detail, assignments, and recent audit activity |
| `PATCH` | `/api/audiences/{audienceId}/` | Update metadata, admins, or lifecycle status |
| `GET` | `/api/audiences/{audienceId}/admins/` | List Audience Admin assignments |
| `POST` | `/api/audiences/{audienceId}/admins/` | Add Audience Admin assignments |
| `DELETE` | `/api/audiences/{audienceId}/admins/` | Remove Audience Admin assignments |
| `GET` | `/api/audiences/{audienceId}/members/` | Paginated audience membership roster |
| `POST` | `/api/audiences/{audienceId}/members/` | Add one or more members |
| `DELETE` | `/api/audiences/{audienceId}/members/` | Soft-remove one or more members |

The report audience selector is at `/api/reports/audiences/`; it is intentionally
separate from this management surface.

## 3. Schema Definitions

### Audience List Item

```json
{
  "id": 101,
  "name": "Year One",
  "identifier": "YR-1",
  "unit": {"id": 12, "name": "Lagos Campus"},
  "type": "class",
  "typeLabel": "Class",
  "status": "active",
  "assignedAdmins": [{"id": 44, "name": "Jane Doe", "email": "jane@example.com", "status": "active"}],
  "assignedAdmin": {"id": 44, "name": "Jane Doe", "email": "jane@example.com", "status": "active"},
  "memberCount": 320,
  "pendingCount": 8,
  "createdAt": "2026-08-13T10:00:00Z",
  "updatedAt": "2026-08-13T12:00:00Z",
  "availableActions": {"view": true, "edit": true, "archive": true, "reactivate": false}
}
```

### Create / Update Request

```json
{
  "name": "Year One",
  "unit_id": 12,
  "identifier": "YR-1",
  "type": "class",
  "description": "First-year cohort",
  "status": "active",
  "assigned_admin_ids": [44, 45]
}
```

`type` and `audience_type` are accepted aliases. `unit_id` is required for
creation. Unit Admin requests are validated against server-side Unit Admin scope.

### Standard List Response

```json
{
  "data": [],
  "meta": {
    "pagination": {"page": 1, "pageSize": 20, "total": 0, "totalPages": 0, "hasNext": false, "hasPrevious": false},
    "filters": {"types": [], "statuses": ["active", "inactive", "archived"]}
  }
}
```

### Overview Response

```json
{
  "data": {
    "totalAudiences": 18,
    "totalMembers": 320,
    "distinctAudienceAdmins": 4,
    "pendingInvitations": 8
  }
}
```

### Membership / Assignment Mutation Request

```json
{"user_ids": [44, 45]}
```

`user_id` is also accepted for a single user.

## 4. Query Parameters

| Parameter | Applies to | Notes |
|---|---|---|
| `q` or `search` | list | Name, identifier, assigned admin name/email |
| `type` | list | `class`, `department`, `service`, or `team` |
| `status` | list/members | Audience: `active`, `inactive`, `archived`; member: `active` |
| `unit_id` | list | Super Admin only; ignored for Unit Admin scope expansion |
| `admin_id` | list | Super Admin-only Audience Admin filter |
| `sort` | list | `name`, `identifier`, `createdAt`, `members`, `status` |
| `page`, `page_size` | list/members | Standard project pagination |

## 5. Permission Matrix

| Capability | Super Admin | Unit Admin | Audience Admin |
|---|---|---|---|
| View audiences | All audiences in resolved tenant | Assigned Unit Admin scopes only | Not exposed through this dashboard surface |
| Filter by unit/admin | Yes | No scope expansion | No |
| Create audience | Yes, within resolved tenant | Assigned unit only | No |
| Update/archive/reactivate | Yes, within resolved tenant | Assigned unit only | No |
| Assign/remove Audience Admin | Yes, same tenant/unit only | Assigned unit only | No |
| Add/remove audience member | Yes, same tenant/unit only | Assigned unit only | No |
| View membership/activity | Yes, tenant-scoped | Assigned unit only | No |

## 6. Validation and Business Rules

- audience name is required and unique per unit, case-insensitively.
- identifier is optional and unique per unit when supplied.
- assigned admins and members must have active organization membership in the
  same tenant and the audience’s unit.
- duplicate active memberships and duplicate Audience Admin assignments fail
  validation; memberships retain their historical row and reactivate when allowed.
- creates with initial admins, admin replacement, and member additions are atomic.
- archived audiences remain readable but reject normal admin and member changes;
  PATCH with `status: active` reactivates them.
- the last Audience Admin cannot be removed while the audience has active sessions.
- sessions require an active, non-archived audience.
- all successful mutations are emitted through the existing tenant audit logger.

## 7. Error Contract

All validation, permission, and not-found errors use the standard API envelope:

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed.",
  "fieldErrors": {"user_ids": ["One or more users are already active audience members."]},
  "details": {},
  "actionHint": null,
  "correlationId": "0f46..."
}
```

Common codes: `AUTHENTICATION_REQUIRED`, `ACCESS_DENIED`,
`RESOURCE_NOT_FOUND`, `VALIDATION_ERROR`, and plan-limit errors from the existing
plan enforcement service.
