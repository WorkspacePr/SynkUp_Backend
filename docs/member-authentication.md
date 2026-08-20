# Member Authentication API

## 1. Overview of the Authentication Architecture

Authentication is tenant-scoped and has two intentionally separate client surfaces:

- the mobile app uses the **Member Authentication** route group, `/api/member/auth/`, and accepts every active tenant user, including Members and tenant administrators;
- the tenant-admin website uses `/api/auth/tenant/` and accepts tenant administrators only.

The implementation uses:

- `Users` for global email/password identity;
- `OrganizationUsers` for active tenant membership and access state;
- `OrganizationUserRole` for tenant role assignments;
- `TenantLoginChallenge` and `EmailOTPCodes` for the email OTP login flow;
- SimpleJWT access and refresh tokens for authenticated sessions;
- Django password-reset tokens and the existing email templates/delivery flow.

Design choices:

- no new identity, role, membership, session, or token model was added;
- all login flows require valid email/password credentials followed by a six-digit email OTP;
- the mobile app must provide `organization_hint.subdomain` when starting login;
- an active tenant membership requires active membership status, active account state, and active login access status;
- a tenant-admin website account must also have `Super Admin`, `Unit Admin`, `Audience Admin`, or `Read-Only Admin`; a Member is rejected before an OTP challenge is created and rechecked during OTP verification, resend, and password reset;
- platform roles do not alone grant tenant login; an eligible tenant membership is still required;
- reset request responses remain generic to avoid account enumeration;
- refresh-token rotation, remember-me lifetime, password validation, throttles, and email delivery use the existing backend configuration.

## 2. Endpoint Table

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/member/auth/register/` | Accept a user-access invitation and complete account setup for mobile access |
| `POST` | `/api/member/auth/find-organization/` | Resolve tenant branding and supported authentication methods before mobile login |
| `POST` | `/api/member/auth/login/` | Validate mobile credentials and create an OTP challenge |
| `POST` | `/api/member/auth/logout/` | End the current mobile session; supplied refresh token is blacklisted when supported |
| `GET` | `/api/member/auth/me/` | Return the current mobile user and tenant context |
| `POST` | `/api/member/profile/change-password/` | Confirm current password, change password, and revoke active mobile sessions/older refresh tokens |
| `POST` | `/api/member/auth/forgot-password/` | Request mobile password recovery |
| `POST` | `/api/member/auth/reset-password/` | Complete mobile password recovery |
| `POST` | `/api/member/auth/refresh/` | Rotate a refresh token for an active mobile tenant user |
| `POST` | `/api/auth/tenant/login/` | Validate tenant-admin website credentials and create an OTP challenge |
| `POST` | `/api/auth/tenant/login/verify-otp/` | Verify tenant-admin OTP and issue tenant JWT tokens |
| `POST` | `/api/auth/tenant/login/resend-otp/` | Resend a tenant-admin website OTP |
| `POST` | `/api/auth/tenant/password-reset/request/` | Request tenant-admin password recovery |
| `POST` | `/api/auth/tenant/password-reset/resend/` | Resend tenant-admin password recovery email |
| `POST` | `/api/auth/tenant/password-reset/confirm/` | Complete tenant-admin password recovery |

## 3. Schema Definitions

### Login Request

```json
{
  "organization_identifier": "acme",
  "login_identifier": "member@example.com",
  "password": "StrongPassword123!",
  "remember": false
}
```

For mobile login, `organization_identifier` is the tenant subdomain and `login_identifier` accepts an email address or the tenant's staff/matric identifier. The tenant-admin website retains its existing optional `organization_hint.subdomain` behavior.

### Login Challenge Response

```json
{
  "message": "Login successful",
  "tokens": { "access": "jwt-access-token", "refresh": "jwt-refresh-token" },
  "user": {},
  "organization": {},
  "membership": {},
  "access": {},
  "onboarding": {},
  "redirect_target": "dashboard"
}
```

Send the access token on protected requests as:

```http
Authorization: Bearer jwt-access-token
```

### Invitation Registration Request

```json
{
  "token": "single-use-invitation-token",
  "password": "StrongPassword123!",
  "password_confirm": "StrongPassword123!"
}
```

The invitation must be a valid user-access invitation. Password fields are required when the invited identity does not already have a usable password.

### Password Reset Request

```json
{
  "email": "member@example.com",
  "organization_hint": { "subdomain": "acme" }
}
```

### Password Reset Confirmation Request

```json
{
  "uid": "encoded-user-id",
  "token": "password-reset-token",
  "new_password": "NewStrongPassword123!",
  "organization_hint": { "subdomain": "acme" }
}
```

### Refresh Request

```json
{ "refresh": "jwt-refresh-token" }
```

### Change Password Request

```json
{
  "current_password": "StrongPassword123!",
  "new_password": "NewStrongPassword456!",
  "new_password_confirm": "NewStrongPassword456!"
}
```

The request requires an active mobile tenant access token. The new password must
match confirmation, pass the configured Django policy, and include at least one
uppercase letter, lowercase letter, and number. A successful response is:

```json
{ "message": "Password updated successfully." }
```

## 4. Login and Recovery Flows

### Mobile organization discovery

Call `POST /api/member/auth/find-organization/` before login:

```json
{ "subdomain": "acme" }
```

The public response matches tenant discovery and includes `organization.name`, `organization.logo`, status, and supported authentication methods. A suspended organization returns `403`; an unknown organization returns `404`.

### Mobile app login

1. Call `POST /api/member/auth/login/` with the organization identifier, email or staff/matric identifier, and password.
2. Store the returned token pair securely and use the access token for mobile `/me` and logout requests.
3. Use `/api/member/auth/refresh/` when the access token expires.

### Mobile password change

1. Call `POST /api/member/profile/change-password/` with the active mobile access token.
2. Provide the current password and confirmed new password.
3. On success, sign in again because active sessions are closed and pre-change mobile refresh tokens cannot be renewed.

### Tenant-admin website login

1. Call `POST /api/auth/tenant/login/` with credentials and, where required, the tenant subdomain.
2. Only an active administrator membership can receive a challenge; a Member receives `403`.
3. Verify the OTP through `POST /api/auth/tenant/login/verify-otp/`.
4. If login returns `password_change_required`, use the tenant-admin password reset endpoints before retrying login.

### Password recovery

1. Request recovery from the route for the active client surface.
2. The backend always returns its generic success message for recovery requests.
3. The reset email provides `uid` and `token` values for confirmation.
4. Submit the confirmation payload to the matching client-surface route.

## 5. Authorization Rules

| Attempt | Result |
|---|---|
| Member login on mobile app | Allowed |
| Tenant-admin login on mobile app | Allowed |
| Member login on tenant-admin website | Rejected with `403` |
| Tenant-admin login on tenant-admin website | Allowed |
| Inactive, suspended, disabled, or setup-pending membership on either surface | Rejected |

`GET /api/member/auth/me/`, `POST /api/member/auth/logout/`, and `POST /api/member/auth/refresh/` additionally revalidate that the token belongs to an active tenant membership.
