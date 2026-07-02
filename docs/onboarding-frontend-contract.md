# SynkUp Onboarding Frontend Contract

## Step Keys
The frontend should use these backend step keys exactly:

- `organization_profile`
- `primary_admin`
- `plan_selection`
- `review_details`
- `unit_setup`
- `admin_invites`
- `audience_setup`
- `launch`

## Public Registration Flow

1. `GET /api/onboarding/registration/check-subdomain/?subdomain=acme`
2. `POST /api/onboarding/registration/send-verification/`
3. `POST /api/onboarding/registration/verify-code/`
4. `POST /api/onboarding/registration/create-organization/`
5. Store auth/session context from your login flow if needed
6. Continue with tenant onboarding endpoints

## Reference Data
Use backend-managed dropdown values from:

- `GET /api/reference-data/`
- `GET /api/reference-data/{category_code}/`

Relevant categories:
- `organization_type`
- `industry_sector`
- `attendance_identifier`
- `unit_type`
- `audience_type`
- `country`
- `timezone`

## Expected Mutation Order

1. Profile update
2. Unit creation
3. Admin invites or explicit skip
4. Audience creation
5. Review completion if required by UI flow
6. Launch checklist
7. Launch

## Important Backend Rules
- Tenant routes are organization-scoped.
- Frontend must not rely on raw payload `organization_id` alone.
- Plan and subscription limits are enforced server-side.
- Platform admins are read-only on tenant onboarding routes.
- Launch can only proceed when backend checklist says `can_launch = true`.

## Key Endpoints

### Onboarding status
- `GET /api/organizations/{id}/onboarding/`

### Profile
- `GET /api/organizations/{id}/onboarding/profile/`
- `PATCH /api/organizations/{id}/onboarding/profile/`

### Review
- `GET /api/organizations/{id}/onboarding/review/`

### Units
- `GET /api/organizations/{id}/onboarding/units/`
- `POST /api/organizations/{id}/onboarding/units/`
- `PATCH /api/organizations/{id}/onboarding/units/{unit_id}/`
- `DELETE /api/organizations/{id}/onboarding/units/{unit_id}/`

### Admin invites
- `GET /api/organizations/{id}/onboarding/admin-invites/`
- `POST /api/organizations/{id}/onboarding/admin-invites/`
- `DELETE /api/organizations/{id}/onboarding/admin-invites/{invite_id}/`
- `POST /api/organizations/{id}/onboarding/admin-invites/skip/`

### Audiences
- `GET /api/organizations/{id}/onboarding/audiences/`
- `POST /api/organizations/{id}/onboarding/audiences/`
- `PATCH /api/organizations/{id}/onboarding/audiences/{audience_id}/`
- `DELETE /api/organizations/{id}/onboarding/audiences/{audience_id}/`

### Launch
- `GET /api/organizations/{id}/onboarding/launch-checklist/`
- `POST /api/organizations/{id}/onboarding/launch/`

## High-Value Response Fields

### Review / checklist
Frontend should actively consume:
- `blocking_issues`
- `warnings`
- `can_launch`
- `subscription_status`
- `plan_name`
- `unit_count`
- `audience_count`
- `pending_admin_invite_count`
- onboarding step statuses

### Subdomain availability
Frontend should handle:
- `available`
- `reason`
- `message`
- `suggestions`

### Validation
Treat backend `400` responses as authoritative for:
- invalid reference-data selections
- cross-tenant scope mismatches
- permission failures
- subscription or plan blocks
- launch blockers
