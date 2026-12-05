from datetime import date

from rest_framework import serializers

from apps.branches.models import Branch

from .models import Vehicle, VehicleBlock, VehicleCategory, VehicleImage


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = VehicleCategory
        fields = ["id", "name", "is_active"]
        read_only_fields = ["id"]

    def validate_name(self, value):
        value = value.strip()
        qs = VehicleCategory.objects.for_tenant(self.context["request"].user.tenant).filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A category with this name already exists.")
        return value


class ImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = VehicleImage
        fields = ["id", "kind", "url", "is_primary", "sort_order"]
        read_only_fields = fields


class VehicleSerializer(serializers.ModelSerializer):
    """Staff view. `tenant`, `status` and (after creation) `branch` are not client-writable here."""

    category_name = serializers.CharField(source="category.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    images = ImageSerializer(many=True, read_only=True)

    class Meta:
        model = Vehicle
        fields = ["id", "name", "manufacturer", "model", "year", "registration_number", "vin", "category", "images",
                  "category_name", "branch", "branch_name", "description", "color", "seats", "doors",
                  "transmission", "fuel_type", "engine_capacity_cc", "has_air_conditioning", "mileage_km", "included_km_per_day",
                  "fuel_tank_litres", "daily_rate", "weekly_rate", "monthly_rate", "security_deposit",
                  "extra_mileage_charge", "late_return_charge", "status", "insurer", "insurance_policy_number",
                  "insurance_expiry", "roadworthiness_expiry", "registration_expiry", "next_service_date",
                  "next_service_mileage", "created_at"]
        read_only_fields = ["id", "status", "created_at"]
        extra_kwargs = {
            "daily_rate": {"min_value": 0.01}, "weekly_rate": {"min_value": 0.01}, "monthly_rate": {"min_value": 0.01},
            "security_deposit": {"min_value": 0}, "extra_mileage_charge": {"min_value": 0},
            "late_return_charge": {"min_value": 0}, "seats": {"min_value": 1, "max_value": 70},
            "doors": {"min_value": 1, "max_value": 8},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            tenant = request.user.tenant
            self.fields["category"].queryset = VehicleCategory.objects.for_tenant(tenant).filter(is_active=True)
            self.fields["branch"].queryset = Branch.objects.for_tenant(tenant).filter(is_active=True)
            if request.user.is_branch_restricted:
                self.fields["branch"].required = False  # pinned to their own branch on create
        if self.instance is not None and not isinstance(self.instance, (list, tuple)) \
                and hasattr(self.instance, "pk"):
            self.fields["branch"].read_only = True  # moves go through the transfer workflow

    def validate_year(self, value):
        if value < 1980 or value > date.today().year + 1:
            raise serializers.ValidationError("Enter a realistic model year.")
        return value

    def validate_registration_number(self, value):
        value = "".join(value.split()).upper()
        qs = Vehicle.objects.for_tenant(self.context["request"].user.tenant).filter(registration_number=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A vehicle with this registration number already exists.")
        return value

    def validate_vin(self, value):
        value = value.strip().upper()
        if value:
            qs = Vehicle.objects.for_tenant(self.context["request"].user.tenant).filter(vin=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("A vehicle with this VIN already exists.")
        return value


class PublicVehicleSerializer(serializers.ModelSerializer):
    """What the public website may show. No VIN, plate, insurance, or internal status."""

    category = serializers.CharField(source="category.name", read_only=True)
    branch = serializers.CharField(source="branch.name", read_only=True)
    branch_city = serializers.CharField(source="branch.city", read_only=True)
    images = ImageSerializer(many=True, read_only=True)

    class Meta:
        model = Vehicle
        fields = ["id", "images", "name", "manufacturer", "model", "year", "category", "branch", "branch_city", "description",
                  "color", "seats", "doors", "transmission", "fuel_type", "has_air_conditioning", "daily_rate",
                  "weekly_rate", "monthly_rate", "security_deposit", "extra_mileage_charge", "late_return_charge"]


class BlockSerializer(serializers.ModelSerializer):
    class Meta:
        model = VehicleBlock
        fields = ["id", "vehicle", "start_at", "end_at", "kind", "note", "reference_id", "released_at", "created_at"]
        read_only_fields = fields


class BlockInputSerializer(serializers.Serializer):
    start_at = serializers.CharField()
    end_at = serializers.CharField()
    kind = serializers.ChoiceField(choices=[VehicleBlock.Kind.MAINTENANCE, VehicleBlock.Kind.OTHER])
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class TransferInputSerializer(serializers.Serializer):
    to_branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.none())
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["to_branch"].queryset = Branch.objects.for_tenant(self.context["request"].user.tenant)
