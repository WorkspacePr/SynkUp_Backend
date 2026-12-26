"""Link historical membership invitations to directory records without granting access."""
from django.core.management.base import BaseCommand
from django.db import transaction, IntegrityError
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from api.models import Invitations, OrganizationUserRole
from api.services.user_access_service import (
    lock_invitation_organization, provision_invitation_membership,
)


class Command(BaseCommand):
    help = "Reconcile historical membership invitations (dry-run by default)."

    def add_arguments(self, parser):
        parser.add_argument("--organization-id", type=int)
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true")
        mode.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        candidates = Invitations.objects.filter(
            purpose=Invitations.PURPOSE_MEMBERSHIP, provisioned_membership__isnull=True,
        )
        if options["organization_id"]:
            candidates = candidates.filter(organization_id=options["organization_id"])
        groups = list(candidates.annotate(email_key=Lower("invited_email"))
                      .order_by().values_list("organization_id", "email_key").distinct())
        linked = ambiguous = 0
        for organization_id, email in groups:
            try:
                with transaction.atomic():
                    organization = lock_invitation_organization(organization_id)
                    records = list(Invitations.objects.filter(
                        organization=organization, invited_email__iexact=email,
                    ).select_related("invited_role", "invited_unit", "invited_audience")
                        .order_by("-created_at", "-pk"))
                    missing = [item for item in records if item.purpose == Invitations.PURPOSE_MEMBERSHIP
                               and not item.provisioned_membership_id]
                    if not missing:
                        continue
                    latest = records[0]
                    scope = lambda item: (item.invited_role_id, item.invited_unit_id, item.invited_audience_id)
                    if any(scope(item) != scope(latest) for item in missing):
                        raise ValidationError("Historical invitations have conflicting scopes.")
                    pending = [item for item in records if item.status == Invitations.STATUS_PENDING
                               and item.expires_at and item.expires_at > timezone.now()]
                    if len(pending) > 1 or (pending and pending[0].pk != latest.pk):
                        raise ValidationError("Multiple or superseded live invitations.")
                    if not latest.invited_role or latest.invited_role.organization_id != organization_id:
                        raise ValidationError("Invalid invited role.")
                    if (latest.invited_unit and latest.invited_unit.organization_id != organization_id) or (
                        latest.invited_audience and (latest.invited_audience.organization_id != organization_id
                                                     or latest.invited_audience.unit_id != latest.invited_unit_id)
                    ):
                        raise ValidationError("Invalid invited scope.")
                    effective = latest.status
                    if effective == Invitations.STATUS_PENDING and latest.expires_at and latest.expires_at <= timezone.now():
                        effective = Invitations.STATUS_EXPIRED
                    access = {"expired": "invitation_expired", "revoked": "invitation_revoked",
                              "declined": "invitation_revoked"}.get(effective)
                    membership = provision_invitation_membership(
                        organization, email, latest.invited_role, latest.invited_unit, latest.invited_by,
                        invited_at=latest.created_at, access_status=access,
                        existing_only=effective == Invitations.STATUS_ACCEPTED,
                    )
                    if any(item.provisioned_membership_id and item.provisioned_membership_id != membership.pk
                           for item in records):
                        raise ValidationError("Existing links disagree about the directory identity.")
                    if effective == Invitations.STATUS_PENDING and (
                        membership.membership_status != "pending" or membership.access_status not in
                        {"pending_invitation", "pending_setup"} or OrganizationUserRole.objects.filter(
                            organization=organization, user=membership.user).exists()
                    ):
                        raise ValidationError("Live invitation conflicts with an existing membership or role.")
                    if not membership.contact_email and membership.user.email.lower() == email:
                        membership.contact_email = email
                        membership.save(update_fields=["contact_email"])
                    if access and membership.membership_status == "pending" and membership.access_status in {
                        "pending_invitation", "pending_setup"
                    }:
                        membership.access_status = access
                        membership.save(update_fields=["access_status"])
                    count = Invitations.objects.filter(pk__in=[item.pk for item in missing],
                                                       provisioned_membership__isnull=True).update(
                        provisioned_membership=membership,
                    )
                    linked += count
                    self.stdout.write(f"organization={organization_id} invitations={[item.pk for item in missing]} linked={count}")
                    if not options["apply"]:
                        transaction.set_rollback(True)
            except (ValidationError, DjangoValidationError, IntegrityError, ValueError) as exc:
                ambiguous += 1
                self.stdout.write(self.style.WARNING(
                    f"REVIEW organization={organization_id} email={email}: {exc}"
                ))
        self.stdout.write(f"{'APPLIED' if options['apply'] else 'DRY RUN'}: linked={linked} ambiguous_groups={ambiguous}")
