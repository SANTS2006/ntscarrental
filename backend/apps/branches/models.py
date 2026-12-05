from django.db import models

from apps.core.models import TenantScopedModel


class Branch(TenantScopedModel):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=20)
    address = models.TextField(blank=True)
    country = models.CharField(max_length=2)
    city = models.CharField(max_length=80)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    manager = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="managed_branches"
    )
    operating_hours = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "branches"
        constraints = [models.UniqueConstraint(fields=["tenant", "code"], name="branch_code_unique_per_tenant")]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"
