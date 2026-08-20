# User Management API

## 1. Overview of the Backend Architecture for User Management

The User Management backend is implemented as a tenant-scoped DRF surface centered on
`UserViewSet` at `/api/users/`. Swagger operations are grouped under `Tenant - User`.
It uses:

- `Users` for the global authentication identity.
- `OrganizationUsers` for tenant membership, tenant-facing name, optional contact email, status, and unit.
- `OrganizationUserIdentifier` for tenant-unique matric/staff IDs.
- `AudienceMember` for active and historical audience membership.
- `OrganizationUserRole` for tenant, unit, and audience administrator assignments.
- `TenantUserImportBatch` for durable CSV preview/confirm state.
- `Invitations` with purpose `user_access` for single-use account setup and membership acceptance.
- `TenantAuditLog` for append-only user-management audit trails.
- tenant context, role scope, and plan enforcement through existing backend services.

Design choices:

- user IDs in this API are `Users.user_id`, not the `OrganizationUsers` membership primary key.
- tenant-facing names and optional emails live on `OrganizationUsers` so editing one tenant does not alter another.
- email is optional at the tenant layer; users without one receive a private non-deliverable authentication address.
- CSV imports are preview-first, insert-only, expiring, and idempotent on repeated confirmation.
- deactivation changes tenant membership status and never deletes attendance, audience, activity, or audit history.
- transfers deactivate old audience memberships and preserve the membership rows for history.
- creating a directory user and enabling login are separate lifecycle steps.
- passwords are selected by users through a single-use setup link and are never emailed.
- invitation emails link to the frontend route
  `{FRONTEND_URL}/users/account-setup/{token}`.

## 2. Endpoint Table

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/users/overview/` | User overview metrics and unit distribution |
| `GET` | `/api/users/` | Paginated user list with search, filters, and ordering |
| `POST` | `/api/users/` | Create one tenant user |
| `GET` | `/api/users/{userId}/` | Full user detail |
| `PATCH` | `/api/users/{userId}/` | Update tenant profile, audiences, role, or status |
| `POST` | `/api/users/import/preview/` | Validate CSV and create an expiring import batch |
| `POST` | `/api/users/import/confirm/` | Create valid users from a previewed batch |
| `POST` | `/api/users/{userId}/transfer/` | Transfer a user to another unit |
| `POST` | `/api/users/{userId}/activate/` | Reactivate tenant access |
| `POST` | `/api/users/{userId}/deactivate/` | Deactivate tenant access with admin reassignment guard |
| `GET` | `/api/users/{userId}/audit-logs/` | Paginated user-management audit history |
| `GET` | `/api/users/duplicate-check/` | Check tenant email and matric/staff ID availability |
| `GET` | `/api/users/{userId}/invitation-status/` | Read login-access and invitation delivery status |
| `POST` | `/api/users/{userId}/send-invitation/` | Send the first account setup invitation |
| `POST` | `/api/users/{userId}/resend-invitation/` | Revoke old links and send a replacement |
| `POST` | `/api/users/{userId}/revoke-invitation/` | Revoke a pending setup invitation |
| `POST` | `/api/users/bulk/send-invitations/` | Send setup invitations to selected users |
| `POST` | `/api/users/bulk/resend-invitations/` | Replace and resend selected users' invitations |
| `POST` | `/api/users/bulk/deactivate/` | Deactivate selected users with per-user safeguards |
| `POST` | `/api/users/bulk/assign-audience/` | Add selected users to an audience |
| `POST` | `/api/users/bulk/export/` | Export selected visible users as CSV |
| `GET` | `/api/users/account-setup/{token}/` | Publicly inspect a single-use setup invitation |
| `POST` | `/api/users/account-setup/{token}/` | Set a password or accept access |

## 3. Schema Definitions

### User Resource

```json
{
  "id": 25,
  "full_name": "Favour Ebosereme",
  "email": "favour@synkup.edu",
  "matric_or_staff_id": "SCN/CSC/279132",
  "unit": {
    "id": 1,
    "name": "Legacy Campus"
  },
  "audiences": [
    {
      "id": 101,
      "name": "Jurisprudence"
    }
  ],
  "role": "user",
  "status": "active",
  "date_added": "2026-07-27",
  "last_login": null,
  "created_at": "2026-07-27T10:00:00Z",
  "updated_at": "2026-07-27T10:00:00Z",
  "access_status": "pending_setup",
  "login_enabled": false,
  "invitation": {
    "id": 88,
    "status": "pending",
    "delivery_status": "sent",
    "sent_at": "2026-07-27T10:00:01Z",
    "expires_at": "2026-07-30T10:00:00Z",
    "accepted_at": null
  }
}
```

### Create Request

```json
{
  "full_name": "Favour Ebosereme",
  "email": "favour@synkup.edu",
  "matric_or_staff_id": "SCN/CSC/279132",
  "unit_id": 1,
  "initial_audience_ids": [101, 102],
  "role": "user",
  "status": "active",
  "send_invitation": true
}
```

### Update Request

```json
{
  "full_name": "Favour Ebosereme",
  "email": "favour.ebosereme@synkup.edu",
  "matric_or_staff_id": "SCN/CSC/279132",
  "unit_id": 1,
  "audience_ids": [101, 102],
  "role": "user",
  "status": "active",
  "reason": "Profile correction"
}
```

Changing `unit_id` through PATCH is blocked. Use the transfer endpoint so audience cleanup and
transfer auditing are applied consistently.

### Standard Paginated List Contract

```json
{
  "count": 18421,
  "next": null,
  "previous": null,
  "results": []
}
```

Supported query parameters:

- `search`: name, tenant email, or matric/staff ID.
- `unit_id`
- `audience_id`
- `status`: `active` or `inactive`.
- `role`: `user`, `super_admin`, `unit_admin`, `audience_admin`, or `read_only_admin`.
- `access_status`: `no_email`, `pending_invitation`, `pending_setup`, `active`,
  `invitation_expired`, or `disabled`.
- `page`
- `page_size`, maximum `100`.
- `ordering`: name, email, date added, or last login; prefix with `-` for descending.

### Overview Response

```json
{
  "total_users": 438,
  "active_users": 438,
  "pending_access": 0,
  "no_email": 0,
  "plan_usage": {
    "used": 438,
    "limit": 500,
    "percentage": 87.6,
    "is_unlimited": false
  },
  "total_active_users": 438,
  "new_registrations_this_week": 153,
  "unit_distribution": [
    {
      "unit_id": 1,
      "unit_name": "Legacy Campus",
      "user_count": 11052,
      "percentage": 60.0
    }
  ]
}
```

The overview accepts `unit_id`, `audience_id`, `status`, `role`, and `access_status`. Metrics are
calculated only over users visible to the requesting administrator and matching every supplied
filter.

### Bulk Actions

Invitation and export requests use:

```json
{
  "user_ids": [12, 25, 44]
}
```

Bulk deactivation adds a reason and explicit administrator confirmation:

```json
{
  "user_ids": [12, 25, 44],
  "reason": "End of contract",
  "confirm_admins": true
}
```

Bulk audience assignment uses:

```json
{
  "user_ids": [12, 25, 44],
  "audience_id": 101
}
```

JSON bulk actions return partial-success results:

```json
{
  "requested_count": 3,
  "succeeded_count": 2,
  "failed_count": 1,
  "partial_success": true,
  "results": [
    {
      "user_id": 12,
      "status": "success",
      "code": "USER_DEACTIVATED",
      "message": "User deactivated successfully."
    },
    {
      "user_id": 44,
      "status": "failed",
      "code": "SELF_DEACTIVATION_NOT_ALLOWED",
      "message": "You cannot deactivate your own account in a bulk action."
    }
  ]
}
```

Selection is always intersected with the caller's tenant and administrator scope. Unknown and
out-of-scope IDs are reported as `NOT_FOUND_OR_OUT_OF_SCOPE`. Bulk deactivation never permits
self-deactivation. Administrator selections require `confirm_admins=true`, and an administrator
whose scope would be orphaned must first be reassigned through the individual deactivation flow.
Audience assignment rejects users whose unit does not match the target audience. CSV export omits
unknown or out-of-scope IDs and reports exported/skipped counts in response headers.

### Detail Response Additions

```json
{
  "attendance_summary": {
    "sessions_attended": 45,
    "late_count": 3,
    "absences": 1,
    "last_attendance": "2026-07-24"
  },
  "recent_activity": [
    {
      "id": 1,
      "title": "user.updated",
      "timestamp": "2026-07-27T11:00:00Z"
    }
  ],
  "available_actions": {
    "can_edit": true,
    "can_transfer": true,
    "can_deactivate": true,
    "requires_reassignment_before_deactivation": false
  }
}
```

`last_login` is updated when authentication successfully completes and tokens are issued.
`recent_activity` contains at most the five newest tenant audit entries for the user.

### CSV Preview Request and Response

Request is `multipart/form-data` with a `file` field.

```json
{
  "import_id": "imp_20260727120000_a1b2c3d4",
  "total_rows": 50,
  "valid_count": 43,
  "flagged_count": 7,
  "rows": [
    {
      "row_number": 2,
      "full_name": "Favour Ebosereme",
      "email": "favour@synkup.edu",
      "matric_or_staff_id": "SCN/CSC/279132",
      "unit_name": "Legacy Campus",
      "unit_id": 1,
      "audience_names": ["Jurisprudence"],
      "audience_ids": [101],
      "status": "valid",
      "reason": null
    }
  ]
}
```

CSV columns:

- required: `Name`, `Matric/Staff ID`, `Unit`.
- optional: `Email`, `Audience`, `Role`, `Status`.
- multiple audiences may be separated with commas or semicolons.
- maximum file size: `5 MB`.
- maximum data rows: `5,000`.
- encoding: UTF-8, with optional BOM.

### CSV Confirm Request and Response

```json
{
  "import_id": "imp_20260727120000_a1b2c3d4"
}
```

```json
{
  "created_count": 43,
  "skipped_count": 5,
  "failed_count": 2,
  "created_users": [],
  "report_url": null
}
```

Confirmation revalidates current tenant uniqueness. Flagged rows and duplicates are skipped.
Calling confirm again returns the stored result without inserting users twice.

`send_invitations` is optional and defaults to `false` for imports:

```json
{
  "import_id": "imp_20260727120000_a1b2c3d4",
  "send_invitations": false
}
```

### Account Access Lifecycle

Operational membership status is separate from login access:

- `no_email`: directory-only user; login is unavailable.
- `pending_invitation`: an existing SynkUp account must accept tenant access.
- `pending_setup`: a new SynkUp account must choose a password.
- `active`: tenant login is enabled.
- `invitation_expired`: the setup link expired.
- `invitation_revoked`: an administrator revoked the setup link.
- `disabled`: tenant access was deactivated.

New emailed users receive a branded, single-use setup link that expires after 72 hours. The
email contains the organization, inviting administrator, assigned unit, setup button, expiry,
and security guidance. It never contains a generated or temporary password.

New accounts complete setup with:

```json
{
  "password": "UserSelectedPassword",
  "password_confirm": "UserSelectedPassword"
}
```

Existing SynkUp accounts submit an empty object and keep their existing password:

```json
{}
```

### Transfer Request and Response

```json
{
  "target_unit_id": 2,
  "reason": "User changed department"
}
```

```json
{
  "id": 25,
  "full_name": "Favour Ebosereme",
  "previous_unit": {
    "id": 1,
    "name": "Legacy Campus"
  },
  "new_unit": {
    "id": 2,
    "name": "Heritage Campus"
  },
  "audiences_removed": [
    {
      "id": 101,
      "name": "Jurisprudence"
    }
  ],
  "message": "User transferred successfully. Audience memberships were removed and must be reassigned."
}
```

### Deactivation Reassignment Block

```json
{
  "message": "This administrator cannot be deactivated until their scope is reassigned.",
  "requires_reassignment": true,
  "admin_scopes": [
    {
      "type": "unit",
      "id": 1,
      "name": "Legacy Campus"
    }
  ],
  "eligible_replacements": [
    {
      "id": 44,
      "full_name": "Prof. Jane Doe",
      "role": "unit_admin"
    }
  ]
}
```

This response uses `409 Conflict`. Resubmit the deactivation request with
`replacement_admin_id`.

## 4. Permission Matrix

| Capability | Super Admin | Unit Admin | Audience Admin |
|---|---|---|---|
| View users | All tenant users | Assigned units only | Assigned audiences only |
| Search/filter users | All tenant users | Within visible scope | Within visible scope |
| View overview metrics | Tenant-wide | Assigned units only | Assigned audiences only |
| Create user/member | Any active unit | Assigned unit only | Assigned audience only |
| Assign administrator role | Yes | No | No |
| Edit ordinary user | Yes | Assigned unit only | Assigned audience only |
| Change administrator role/status | Yes | No | No |
| Transfer ordinary user | Yes | Only when both scopes are allowed | Only through assigned audience scope |
| Transfer administrator | Reassign/remove admin scope first | No | No |
| Activate/deactivate ordinary user | Yes | Assigned unit only | Assigned audience only |
| Reassign orphaned admin scope | Yes | No | No |
| View user audit logs | Yes | Assigned unit only | Assigned audience only |
| Import users | Yes | Assigned units only | Assigned audiences only |
| Send/resend/revoke login invitation | Yes | Users in assigned unit | Users in assigned audience |
| Complete account setup | Invitation token holder | Invitation token holder | Invitation token holder |

All reads and mutations are constrained by the resolved tenant context. Request filters never
expand authorization scope.

## 5. Validation and Business Rules

- `full_name`, `matric_or_staff_id`, and `unit_id` are required.
- tenant contact email is optional.
- contact email is unique per tenant, case-insensitive, when supplied.
- matric/staff ID is unique per tenant, case-insensitive.
- the selected unit must be active, unarchived, and inside the caller's scope.
- every selected audience must be active, unarchived, and belong to the selected unit.
- administrator creation must be active and is Super Admin-only.
- Audience Admin assignment requires at least one audience.
- profile PATCH cannot silently transfer a user between units.
- import preview never creates users.
- import confirm is insert-only and never overwrites existing users.
- import batches expire after one hour.
- deactivation sets tenant membership to suspended/inactive.
- only `access_status=active` memberships can resolve tenant context or complete tenant login.
- adding an email to a directory-only user makes the user eligible for invitation.
- removing an email revokes a pending invitation and returns the user to `no_email`.
- setup tokens are single-use and expire after 72 hours.
- existing SynkUp users never have their password replaced when accepting another tenant.
- deactivation does not set the global authentication user inactive because that user may belong to another tenant.
- transfer and deactivation preserve attendance and audit history.
- a user with administrator assignments cannot transfer until those assignments are removed or reassigned.
- deactivation may remove non-orphaned administrator assignments.
- deactivation that would orphan a scope requires an eligible replacement.

## 6. Error / Warning / Empty State Contract

### Standard Error Payload

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Validation failed.",
  "fieldErrors": {
    "unit_id": ["Select a valid active tenant unit."]
  },
  "details": {
    "unit_id": ["Select a valid active tenant unit."]
  },
  "actionHint": null,
  "correlationId": "0f46..."
}
```

Manual create duplicate/field validation uses:

```json
{
  "message": "Unable to create user.",
  "errors": {
    "matric_or_staff_id": [
      "A user with this matric/staff ID already exists."
    ]
  }
}
```

### Common Error Codes

- `AUTHENTICATION_REQUIRED`
- `ACCESS_DENIED`
- `RESOURCE_NOT_FOUND`
- `VALIDATION_ERROR`
- `PLAN_USER_LIMIT_REACHED`
- `SUBSCRIPTION_*`
- HTTP `409` for required administrator reassignment

### Empty States

The paginated list returns `count: 0` and `results: []`. Import preview rejects a file with no
data rows rather than returning an empty preview.

## 7. Audit Log Event List

- `user.created`
- `user.updated`
- `user.import_previewed`
- `user.import_confirmed`
- `user.transferred`
- `user.deactivated`
- `user.activated`
- `user.admin_scope_reassigned`
- `user.invitation_created`
- `user.invitation_sent`
- `user.invitation_resent`
- `user.invitation_revoked`
- `user.invitation_delivery_failed`
- `user.account_setup_completed`

Denied deactivation caused by missing reassignment is logged as `user.deactivated` with
`result=denied`.

Audit records are append-only and include:

- actor user and resolved actor role
- organization
- affected user ID and display name
- optional unit and audience
- result
- reason
- before data
- after data
- metadata, including import batch ID where relevant
- IP address and user agent
- created timestamp

## 8. Import and Reassignment Design

- import preview state is stored in `TenantUserImportBatch`.
- an `import_id` is tenant-bound and creator-bound; a Super Admin may confirm another tenant
  administrator's batch.
- preview and confirm actions each create an aggregate audit event.
- every imported user also creates `user.created` with `source=csv_import`.
- repeated confirmation is idempotent.
- eligible replacements must be active tenant members and satisfy every unit/audience scope being
  transferred.
- one replacement receives all administrator assignments removed from the deactivated user.
- primary-admin responsibility is transferred when required by the organization invariant.

## 9. Frontend Integration Order

1. Connect overview and paginated list reads.
2. Connect detail drawer and duplicate checking.
3. Connect create and profile update.
4. Connect CSV preview and confirmation using `import_id`.
5. Connect transfer and display `audiences_removed`.
6. Connect deactivate, handle HTTP `409`, and render `eligible_replacements`.
7. Connect activate and paginated audit history.
8. Add the public account setup page and invitation delivery/status controls.
