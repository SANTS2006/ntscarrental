from datetime import date

from rest_framework import serializers

from apps.accounts.models import User
from apps.fleet.serializers import PublicVehicleSerializer

from .models import CustomerDocument, CustomerProfile, SavedVehicle

MIN_AGE_FOR_PROFILE = 16  # the rental minimum age (usually 18+) is enforced at booking time


class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = CustomerProfile
        fields = ["date_of_birth", "licence_number", "licence_expiry", "licence_country", "licence_class",
                  "emergency_contact_name", "emergency_contact_phone"]

    def validate_date_of_birth(self, value):
        if value is None:
            return value
        today = date.today()
        age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
        if value >= today or age < MIN_AGE_FOR_PROFILE or age > 110:
            raise serializers.ValidationError("Enter a valid date of birth.")
        return value

    def validate_licence_country(self, value):
        if value and (len(value) != 2 or not value.isalpha()):
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()

    def validate_licence_number(self, value):
        value = value.strip().upper()
        if value:
            qs = CustomerProfile.objects.filter(tenant=self.context["tenant"], licence_number=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("This licence number is already registered.")
        return value


class DocumentSerializer(serializers.ModelSerializer):
    """Never exposes the storage id; downloads go through the signed-URL endpoint."""

    class Meta:
        model = CustomerDocument
        fields = ["id", "doc_type", "status", "expiry_date", "review_note", "created_at", "reviewed_at"]
        read_only_fields = fields


class SavedVehicleSerializer(serializers.ModelSerializer):
    vehicle = PublicVehicleSerializer(read_only=True)

    class Meta:
        model = SavedVehicle
        fields = ["id", "vehicle", "created_at"]


class CustomerListSerializer(serializers.ModelSerializer):
    licence_number = serializers.CharField(source="customer_profile.licence_number", default="", read_only=True)
    licence_expiry = serializers.DateField(source="customer_profile.licence_expiry", default=None, read_only=True)
    pending_documents = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = User
        fields = ["id", "email", "full_name", "phone", "country", "is_active", "is_email_verified",
                  "licence_number", "licence_expiry", "pending_documents", "created_at"]
        read_only_fields = fields


class StaffCustomerCreateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30)
    address = serializers.CharField(required=False, allow_blank=True, default="")
    country = serializers.CharField(min_length=2, max_length=2)

    def validate_country(self, value):
        if not value.isalpha():
            raise serializers.ValidationError("Use a 2-letter ISO country code.")
        return value.upper()
