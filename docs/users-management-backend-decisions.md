# Users management backend decisions

## Tenant-facing identity

The existing authentication model requires a globally unique email address, while
tenant user management requires an optional email that is unique within a tenant.
`OrganizationUsers.display_name` and `OrganizationUsers.contact_email` therefore
store the tenant-facing values. `Users.email` remains the login identity. A member
without a contact email receives a non-deliverable internal login address and the
Users API returns `email: null`.

This also prevents editing a tenant profile from silently changing the person's
name or contact email in another tenant.

## Provisioned directory user versus login access

Creating a user provisions the tenant directory record immediately, while
`OrganizationUsers.access_status` controls whether that person may authenticate
into the tenant. New emailed accounts use `pending_setup`; existing SynkUp
accounts use `pending_invitation`; users without email use `no_email`.

Passwords are never generated or emailed. A single-use, 72-hour `user_access`
invitation lets a new account select a password or lets an existing account
accept the tenant without changing its existing password. Only
`access_status=active` memberships participate in tenant context resolution and
tenant login.

## Import flow

The onboarding audience-member import remains an immediate import for backwards
compatibility. The tenant Users import uses a separate durable, expiring
`TenantUserImportBatch` identified by `import_id`, followed by a confirm endpoint.
Confirmation revalidates every row against current database state and is
insert-only. Repeating confirmation is idempotent and returns the saved report.

## Transfer behavior

Moving a user to a different unit deactivates all active audience memberships in
the old unit. Historical `AudienceMember`, attendance, and audit rows are retained.
The response reports every cleared audience.

## Scope

Super Admins can manage the entire tenant. Unit Admins are limited to their
assigned unit scopes. Audience Admins are limited to explicitly assigned audience
scopes. Only Super Admins can change roles or deactivate/reassign administrators.
