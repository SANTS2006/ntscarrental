from django.db import models

from apps.core.models import TenantScopedModel


class CustomerProfile(TenantScopedModel):
    """Driver details collected for rentals. One per customer account."""

    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="customer_profile")
    date_of_birth = models.DateField(null=True, blank=True)
    licence_number = models.CharField(max_length=40, blank=True)
    licence_expiry = models.DateField(null=True, blank=True)
    licence_country = models.CharField(max_length=2, blank=True)
    licence_class = models.CharField(max_length=20, blank=True)
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=30, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tenant", "licence_number"],
                                               condition=~models.Q(licence_number=""),
                                               name="customer_licence_unique_per_tenant")]


class CustomerDocument(TenantScopedModel):
    class Type(models.TextChoices):
        LICENCE_FRONT = "licence_front", "Driving licence (front)"
        LICENCE_BACK = "licence_back", "Driving licence (back)"
        ID_DOCUMENT = "id_document", "National ID"
        PASSPORT = "passport", "Passport"
        PROOF_OF_ADDRESS = "proof_of_address", "Proof of address"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="documents")
    doc_type = models.CharField(max_length=20, choices=Type.choices)
    public_id = models.CharField(max_length=300, unique=True)  # private Cloudinary asset (never public)
    file_format = models.CharField(max_length=8, default="jpg")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    expiry_date = models.DateField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "status"])]


class SavedVehicle(TenantScopedModel):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="saved_vehicles")
    vehicle = models.ForeignKey("fleet.Vehicle", on_delete=models.CASCADE, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "vehicle"], name="saved_vehicle_unique")]
