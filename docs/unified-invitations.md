# Unified invitation directory

## Behaviour and compatibility

Both onboarding and dashboard invitations issue tokens through the directory invitation
service and link the invitation to an `OrganizationUsers` row. Onboarding still
uses the invitation acceptance URL and the dashboard still uses the account setup
URL. A pending onboarding membership is deliberately non-active and has **no role
assignment** until acceptance. The directory displays the intended role and audience
from its latest linked invitation. Unknown names are null (not fabricated). The
existing directory status and access_status fields are distinct: onboarding-only
pending rows are inactive until accepted, while manually created dashboard directory
records retain their existing directory status. Both count as pending access, not
active login users. Directory IDs are actual user IDs; invitation IDs identify only
invitation records. The invitation response includes a nullable user_id for this
purpose.

Duplicate pending submissions are rejected or reuse a compatible directory row;
dashboard create may enrich a matching pending onboarding row with its missing
name and identifier without changing its intended scope. An existing active
membership must be managed through Users rather than reinvited to another role.
Conflict cases are rejected instead of overwriting an identity, unit, audience or
role. Sending again through the explicit resend action invalidates the prior token.
The original invitation link remains usable until a resend, expiry, revoke or
acceptance. Onboarding resends preserve the membership-invite URL and dashboard
resends preserve the account-setup URL. Generic invitation update/delete is
disabled: use the lifecycle actions instead.

## Historical records

No schema migration is needed. Back up the database and review dry-run output before
applying. Start with one organization:

```powershell
python manage.py reconcile_invitations --organization-id 123 --dry-run
python manage.py reconcile_invitations --organization-id 123 --apply
```

All organizations (dry-run is also the default):

```powershell
python manage.py reconcile_invitations --dry-run
python manage.py reconcile_invitations --apply
```

The command links matching records without sending email, resetting passwords,
activating access, or assigning roles. Existing invitation tokens, status, expiry,
and timestamps are preserved. Ambiguous cases (multiple live links, conflicting
scopes, mismatched identities, accepted records without a membership, or pending
invites conflicting with existing access) are reported for manual review rather
than automatically overwritten. Rerun after resolving conflicts. Dry-run rolls
back changes in each group; PostgreSQL sequence gaps are possible.

## Frontend

- Use `GET /api/users/` and `GET /api/users/overview/` as the directory and counts
  source; do not concatenate onboarding invitations into a second Users table.
- Refresh directory and overview after onboarding invite creation/resend/revoke.
- Display the existing `access_status`, `login_enabled` and `invitation` fields.
  Display the email if full_name is null; show an em dash for missing staff ID.
- Use row `id` (not invitation.id or provisioned_membership) in
  `/api/users/{id}/invitation-status/`, `/resend-invitation/`, and
  `/revoke-invitation/`. Pending onboarding rows should use invitation actions
  rather than edit/transfer/activate until accepted.
- Keep both existing frontend acceptance routes working.
- Do not filter the main Users table to status=active by default if it is intended
  to show pending onboarding records too; use access_status for access filtering.

## Verification

Use the isolated test settings for SQLite:
```powershell
python manage.py test api.tests.InvitationLifecycleTests api.tests.OrganizationOnboardingAdminInvitesTests api.test_user_management api.test_invitation_concurrency --settings=synkupProject.member_test_settings --noinput
```

For the concurrent row-lock test, configure SYNKUP_TEST_DATABASE_URL with a disposable
PostgreSQL test database, never the production database. The concurrency test skips
SQLite because SQLite does not implement PostgreSQL row-level locks.
