# Tenant API RBAC audit

The authenticated active `OrganizationUsers` row establishes the tenant. Persisted
`OrganizationUserRole.unit` and `.audience` assignments establish scope. Client role,
organization, unit, and audience values only filter an already-authorized queryset.

| Endpoint / methods | Allowed roles | Scope rule | Permission class | Unresolved ambiguity |
|---|---|---|---|---|
| `/v1/dashboard/super-admin/` GET | Super Admin | Resolved organization only; optional unit must belong to it | `IsTenantSuperAdmin` | None |
| `/v1/dashboard/unit-admin/` GET | Super Admin, Unit Admin | Assigned units only for Unit Admin | Existing server-side dashboard checks | Audience Admin dashboard has no dedicated endpoint |
| `/units/` and `/{id}/` GET, POST, PUT, PATCH, DELETE | Super Admin | Resolved organization only | `IsTenantSuperAdmin` | None |
| `/units/{id}/archive`, `restore`, `admins/*`, `audiences`, `users`, `audit-logs`, exports and bulk actions | Super Admin | Resolved organization only; object comes from tenant queryset | `IsTenantSuperAdmin` | None |
| `/audiences/` and `/{id}/` GET, POST, PATCH | Super Admin, Unit Admin | All tenant audiences for Super Admin; assigned units for Unit Admin | `IsTenantSuperOrUnitAdmin` plus scoped service/queryset | None |
| `/audiences/{id}/admins`, `members`, archive/reactivate and other actions | Super Admin, Unit Admin | Selected audience must be in an assigned unit | `IsTenantSuperOrUnitAdmin` plus scoped object lookup | None |
| `/users/` and `/{id}/` GET, POST, PUT, PATCH | Super Admin, Unit Admin | Tenant-wide for Super Admin; assigned units for Unit Admin | `IsTenantSuperOrUnitAdmin` plus `visible_memberships` | None |
| `/users/*` bulk, invite, deactivate, transfer, import/export and audit actions | Super Admin, Unit Admin | Every selected membership/unit/audience is validated in scope | `IsTenantSuperOrUnitAdmin` plus scoped object maps | None |
| `/invitations/` management GET, POST and revoke | Super Admin, Unit Admin | Tenant payload validation; role service validates assignment scope | `IsTenantSuperOrUnitAdmin` | Invitation accept/decline remains public-by-token by design |
| `/v1/sessions/` standard methods and all custom actions | Super Admin, Unit Admin, Audience Admin | Organization plus assigned units/audiences before filters | `CanAccessSession` plus `scoped_sessions` | None |
| `/v1/sessions/{id}/attendance*`, exports, events and summaries | Super Admin, Unit Admin, Audience Admin | Parent session must be in caller scope | `CanAccessSession` plus scoped parent lookup | None |
| `/v1/attendance/check-in/` POST | Eligible tenant member | Signed QR, active membership and audience eligibility | `IsAuthenticated`; check-in service validates tenant/eligibility | Deliberate member self-service exception to admin matrix |
| `/v1/sessions/{session}/attendance/{record}/correct/` POST | Super Admin, Unit Admin, Audience Admin | Session unit/audience scope plus explicit correction permission | `CanAccessAttendance` | None |
| `/reports/` GET, POST and `/{id}` GET | Super Admin, Unit Admin, Audience Admin | Queryset filtered by organization and assigned unit/audience | `CanAccessReport` plus `scope_queryset` | Legacy organization-scoped reports are hidden from scoped admins |
| `/reports/{id}/regenerate`, `download` | Super Admin, Unit Admin, Audience Admin | Report must first be found in scoped queryset | `CanAccessReport` | None |
| `/reports/audiences/` GET | Super Admin, Unit Admin, Audience Admin | Tenant-wide, assigned units, or assigned audiences | `CanAccessReport` plus scoped queryset | None |
| `/subscription/*` and invoices/payment methods | Super Admin | Resolved organization only | `IsTenantSuperAdmin` | Billing provider webhook is signature-authenticated, not tenant-user RBAC |
| `/organization-subscriptions/`, `/billing/`, `/subscriptions/current/*`, `/subscriptions/access/*` | Super Admin | Resolved organization only | `IsTenantSuperAdmin` | Platform billing actors must use system-admin surfaces |
| `/settings/` GET | All three admin roles | Personal account plus resolved tenant summary | `IsActiveTenantMember` | Ordinary Member access is intentionally excluded from admin settings bootstrap |
| `/settings/account/*` POST | Authenticated active tenant user | Current user only | Existing authentication and tenant-context checks | None |
| `/settings/organization/` PATCH | Super Admin | Resolved organization only | `IsTenantSuperAdmin` | None |
| `/organizations/{id}/onboarding/*` | Primarily Super Admin; some existing scoped reads/actions | Explicit URL tenant match plus existing onboarding scope helpers | Existing `IsAuthenticated` and onboarding authorization helpers | Onboarding is a pre-launch workflow and retains its separate policy; consolidate in a later hardening pass |

System-admin, authentication, member-authentication, reference-data, webhook, and public
registration endpoints are not tenant-admin endpoints and are outside this matrix.
