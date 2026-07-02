# SynkUp Backend

## Onboarding Readiness
The backend onboarding flow is now structured for frontend integration around these stages:

1. Public registration verification
2. Organization creation
3. Organization profile
4. Unit setup
5. Admin invites
6. Audience setup
7. Review details
8. Launch checklist and final launch

## API Docs
- OpenAPI schema: `/api/api/schema/`
- Swagger UI: `/api/api/docs/`

If your local server runs at `http://localhost:8000`, those become:
- `http://localhost:8000/api/api/schema/`
- `http://localhost:8000/api/api/docs/`

## Frontend Integration Contract
Use the backend as the source of truth for:
- onboarding step status
- tenant-scoped permissions
- reference dropdown data
- verification and organization registration
- launch blocking issues
- plan/subscription enforcement

### Public endpoints
- `GET /api/reference-data/`
- `GET /api/reference-data/{category_code}/`
- `GET /api/onboarding/registration/check-subdomain/?subdomain=acme`
- `POST /api/onboarding/registration/send-verification/`
- `POST /api/onboarding/registration/verify-code/`
- `POST /api/onboarding/registration/create-organization/`

### Tenant onboarding endpoints
- `GET /api/organizations/{id}/onboarding/`
- `GET /api/organizations/{id}/onboarding/profile/`
- `PATCH /api/organizations/{id}/onboarding/profile/`
- `GET /api/organizations/{id}/onboarding/review/`
- `GET /api/organizations/{id}/onboarding/units/`
- `POST /api/organizations/{id}/onboarding/units/`
- `PATCH /api/organizations/{id}/onboarding/units/{unit_id}/`
- `DELETE /api/organizations/{id}/onboarding/units/{unit_id}/`
- `GET /api/organizations/{id}/onboarding/admin-invites/`
- `POST /api/organizations/{id}/onboarding/admin-invites/`
- `DELETE /api/organizations/{id}/onboarding/admin-invites/{invite_id}/`
- `POST /api/organizations/{id}/onboarding/admin-invites/skip/`
- `GET /api/organizations/{id}/onboarding/audiences/`
- `POST /api/organizations/{id}/onboarding/audiences/`
- `PATCH /api/organizations/{id}/onboarding/audiences/{audience_id}/`
- `DELETE /api/organizations/{id}/onboarding/audiences/{audience_id}/`
- `POST /api/organizations/{id}/onboarding/steps/{step_key}/activate/`
- `POST /api/organizations/{id}/onboarding/steps/{step_key}/complete/`
- `POST /api/organizations/{id}/onboarding/steps/{step_key}/skip/`
- `GET /api/organizations/{id}/onboarding/launch-checklist/`
- `POST /api/organizations/{id}/onboarding/launch/`

## Reference Data Categories
- `organization_type`
- `industry_sector`
- `attendance_identifier`
- `unit_type`
- `audience_type`
- `country`
- `timezone`

Frontend should submit the returned `code` values for reference-backed fields.

## Tenant Context
Tenant admin routes require a valid resolved organization context. The backend does not trust raw payload `organization_id` values for tenant-scoped actions.

Frontend should ensure requests include whichever tenant context mechanism your auth/session flow uses, such as:
- current organization in the authenticated context
- URL organization id that matches active membership
- any verified organization claim already supported by the backend

## Integration Notes
- Platform System Admin can view tenant onboarding read-only but cannot mutate through tenant onboarding endpoints.
- Plain members can view some onboarding resources but cannot perform admin mutations.
- Launch readiness must come from `launch-checklist`, not frontend assumptions.
- Reference dropdowns should no longer be hardcoded in the frontend.

## Suggested Local Validation
Run these before frontend hookup:

```bash
python manage.py test api.tests.OnboardingJourneyStabilizationTests --noinput
python manage.py test api.tests.OrganizationRegistrationVerificationTests --noinput
python manage.py test api.tests.ReferenceDataTests --noinput
python manage.py spectacular --file openapi-schema.yml
```
