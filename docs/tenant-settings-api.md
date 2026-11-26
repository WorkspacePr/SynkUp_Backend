# Tenant Settings API

All endpoints use the existing authenticated tenant session. The tenant, user, roles,
and scopes are resolved only from that context; callers must not send an organization,
user, role, or scope identifier.

`GET /api/settings/` is available to every active tenant member. It returns organization
identity, the current user's safe profile fields, existing role/permission/scope summary,
and the fixed, non-configurable MVP attendance policy.

`PATCH /api/settings/organization/` accepts only `name` and `primary_admin_email` and is
limited to the existing primary-admin/Super Admin authorization used for onboarding.
Names are trimmed, non-empty, and at most 255 characters. A primary admin, when supplied,
must be an active member of the resolved organization; it never changes that user's login
email. Immutable identity fields (including subdomain) are not accepted.

`POST /api/settings/account/email-change/` accepts `new_email` and `current_password` for
the signed-in account only. It returns a generic result and a masked pending address. The
new address is not applied until `POST /api/settings/account/email-change/confirm/` with
the opaque token delivered by email. Requests are throttled, old pending requests are
cancelled, tokens are hashed at rest, expire after 30 minutes, are single use, tenant/user
bound, and uniqueness is checked again at confirmation. Confirmation revokes recorded
login sessions.

`POST /api/settings/account/password-change/` requires `current_password`, `new_password`,
and `new_password_confirm`; it uses Django's configured password policy and revokes recorded
login sessions. `POST /api/settings/account/password-reset/` sends the existing tenant reset
flow only to the authenticated account's email.

Successful mutations are written through the existing tenant audit logger with safe,
masked metadata. Passwords and raw tokens are never returned or audited. Errors use the
project's standard error envelope and field errors.

Frontend handoff: replace the Settings workspace placeholders with `GET /api/settings/`,
use the PATCH response to refresh organization state, and call the account actions above.
The email confirmation UI must submit the token from the emailed link while the matching
tenant user is authenticated.

## Personal profile

`PATCH /api/settings/account/profile/` requires authentication and active organization
membership. Super Admin, Unit Admin and Audience Admin can edit their own profile without
organization-wide permissions. The target is always the authenticated user.

Supply at least one of `first_name` and `last_name`. Each supplied value must be a string,
trimmed, non-blank, non-null, and at most 150 characters (or the model limit if lower).
Unsupported fields, including user IDs, email, role, permissions, organization, membership,
scopes and account status, return HTTP 400 with field errors. Invalid requests make no changes.

HTTP 200 returns the following object directly (no `current_user` or `data` wrapper):

```json
{"user_id": 123, "email": "jane@example.com", "first_name": "Jane", "last_name": "Doe", "full_name": "Jane Doe"}
```

The saved names also appear under `current_user` in `GET /api/settings/`. Successful edits
use the settings audit logger with the user as target and before/after profile details.
Organization editing remains restricted to Super Admins; email and password changes keep
their existing dedicated workflows.
