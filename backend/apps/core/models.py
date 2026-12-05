"""Abstract base models shared by every domain app."""
import uuid

from django.db import models


class UUIDModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TenantQuerySet(models.QuerySet):
    def for_tenant(self, tenant):
        """Restrict to one tenant. A missing tenant yields NOTHING (fail closed)."""
        if tenant is None:
            return self.none()
        return self.filter(tenant=tenant)


class TenantScopedModel(UUIDModel, TimeStampedModel):
    """Every tenant-owned row inherits from this. Always query via `for_tenant`."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="+", db_index=True)

    objects = TenantQuerySet.as_manager()

    class Meta:
        abstract = True
