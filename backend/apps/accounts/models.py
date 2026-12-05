import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Role(models.TextChoices):
    PLATFORM_ADMIN = "platform_admin", "Platform Administrator"
    COMPANY_ADMIN = "company_admin", "Company Administrator"
    BRANCH_MANAGER = "branch_manager", "Branch Manager"
    RENTAL_AGENT = "rental_agent", "Rental Agent"
    CASHIER = "cashier", "Cashier"
    FLEET_OFFICER = "fleet_officer", "Fleet Officer"
    ACCOUNTANT = "accountant", "Accountant"
    MECHANIC = "mechanic", "Mechanic"
    CUSTOMER = "customer", "Customer"


# Roles confined to a single branch. Company admins, accountants etc. are company-wide.
BRANCH_RESTRICTED_ROLES = {
    Role.BRANCH_MANAGER, Role.RENTAL_AGENT, Role.CASHIER, Role.FLEET_OFFICER, Role.MECHANIC,
}


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)  # hashed with the configured Django hasher
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password, **extra):
        extra.setdefault("role", Role.PLATFORM_ADMIN)
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("is_email_verified", True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices, db_index=True)
    tenant = models.ForeignKey(
        "tenants.Tenant", null=True, blank=True, on_delete=models.PROTECT, related_name="users"
    )
    branch = models.ForeignKey(
        "branches.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="staff"
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)  # Django admin site access only
    is_email_verified = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    temp_password_expires_at = models.DateTimeField(null=True, blank=True)
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    google_sub = models.CharField(max_length=64, unique=True, null=True, blank=True)
    address = models.TextField(blank=True)
    country = models.CharField(max_length=2, blank=True)
    profile_picture = models.CharField(max_length=500, blank=True, help_text="R2 object key")
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    can_manage_backups = models.BooleanField(default=False)  # granted only with `manage.py backup_access`

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]
    objects = UserManager()

    class Meta:
        constraints = [
            # Only platform admins may exist without a tenant, and they must not have one.
            models.CheckConstraint(
                condition=models.Q(role="platform_admin") | models.Q(tenant__isnull=False),
                name="user_tenant_required_unless_platform_admin",
            ),
            models.CheckConstraint(
                condition=~models.Q(role="platform_admin") | models.Q(tenant__isnull=True),
                name="platform_admin_has_no_tenant",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "role"]), models.Index(fields=["tenant", "branch"])]

    def __str__(self) -> str:
        return self.email

    @property
    def is_platform_admin(self) -> bool:
        return self.role == Role.PLATFORM_ADMIN

    @property
    def is_branch_restricted(self) -> bool:
        return self.role in BRANCH_RESTRICTED_ROLES

    @property
    def temp_password_expired(self) -> bool:
        return bool(self.temp_password_expires_at and self.temp_password_expires_at < timezone.now())

    def clean(self):
        if self.branch_id and self.branch.tenant_id != self.tenant_id:
            raise ValidationError("Branch must belong to the user's tenant.")
        if self.is_branch_restricted and not self.branch_id:
            raise ValidationError("This role must be assigned to a branch.")

    def save(self, *args, **kwargs):
        self.clean()  # cross-tenant branch assignment is rejected at the model layer too
        super().save(*args, **kwargs)


class EmailCode(models.Model):
    """One-time six-character codes. Only an HMAC of the code is stored."""

    class Purpose(models.TextChoices):
        VERIFY_EMAIL = "verify_email", "Verify email"
        PASSWORD_RESET = "password_reset", "Password reset"
        EMAIL_CHANGE = "email_change", "Email change"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_codes")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    new_email = models.EmailField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "purpose", "-created_at"])]


class ConsentRecord(models.Model):
    """Evidence that a user explicitly accepted a legal document (never implied)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="consents")
    tenant = models.ForeignKey("tenants.Tenant", null=True, on_delete=models.PROTECT, related_name="+")
    document = models.CharField(max_length=40)  # e.g. "terms_and_privacy"
    version = models.CharField(max_length=20)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    accepted_at = models.DateTimeField(auto_now_add=True)
