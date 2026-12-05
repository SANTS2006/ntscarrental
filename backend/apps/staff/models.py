from django.core.exceptions import ValidationError
from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel


class StaffProfile(UUIDModel, TimeStampedModel):
    class EmploymentStatus(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_LEAVE = "on_leave", "On leave"
        TERMINATED = "terminated", "Terminated"

    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="staff_profile")
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+")
    employment_id = models.CharField(max_length=40, blank=True)
    employment_date = models.DateField(null=True, blank=True)
    employment_status = models.CharField(max_length=12, choices=EmploymentStatus.choices,
                                         default=EmploymentStatus.ACTIVE)
    extra_permissions = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "employment_id"], condition=~models.Q(employment_id=""),
                                    name="staff_employment_id_unique_per_tenant"),
        ]

    def clean(self):
        if self.user_id and self.user.tenant_id != self.tenant_id:
            raise ValidationError("Staff profile tenant must match the user's tenant.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
